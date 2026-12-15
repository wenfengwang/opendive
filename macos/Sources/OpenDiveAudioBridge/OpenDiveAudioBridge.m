#import "OpenDiveAudioBridge.h"
#import "Private/RTCAudioDevice.h"

#import <mach/mach_time.h>
#import <os/lock.h>
#import <string.h>

#define kODChannels 2
#define kODFramesPerCallback 480
static const double kODSampleRate = 48000.0;
static const NSTimeInterval kODIOBufferDuration = 0.01;
static const NSUInteger kODRingCapacityFrames = 48000; // one second

@interface ODAudioDevice () <RTCAudioDevice>
@end

@implementation ODAudioDevice {
    id<RTCAudioDeviceDelegate> _delegate;
    dispatch_queue_t _recordQueue;
    dispatch_queue_t _playoutQueue;
    dispatch_source_t _recordTimer;
    dispatch_source_t _playoutTimer;
    os_unfair_lock _stateLock;
    BOOL _initialized;
    BOOL _playoutInitialized;
    BOOL _recordingInitialized;
    BOOL _playing;
    BOOL _recording;
    void (^_playoutHandler)(const int16_t *, NSUInteger);

    os_unfair_lock _ringLock;
    int16_t *_ring;
    NSUInteger _ringRead;
    NSUInteger _ringWrite;
    NSUInteger _ringCount;
    NSUInteger _deliveredFrames;
    NSUInteger _underrunFrames;
    NSUInteger _droppedFrames;
}

- (instancetype)init {
    self = [super init];
    if (self) {
        _recordQueue = dispatch_queue_create("ai.opendive.live.audio.record", DISPATCH_QUEUE_SERIAL);
        dispatch_set_target_queue(_recordQueue, dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0));
        _playoutQueue = dispatch_queue_create("ai.opendive.live.audio.playout", DISPATCH_QUEUE_SERIAL);
        dispatch_set_target_queue(_playoutQueue, dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0));
        _stateLock = OS_UNFAIR_LOCK_INIT;
        _ringLock = OS_UNFAIR_LOCK_INIT;
        _ring = calloc(kODRingCapacityFrames * kODChannels, sizeof(int16_t));
    }
    return self;
}

- (void)dealloc {
    [self stopTimers];
    free(_ring);
}

#pragma mark - Public

- (NSUInteger)queuedFrames {
    os_unfair_lock_lock(&_ringLock);
    NSUInteger count = _ringCount;
    os_unfair_lock_unlock(&_ringLock);
    return count;
}

- (NSUInteger)deliveredFrames {
    os_unfair_lock_lock(&_ringLock);
    NSUInteger count = _deliveredFrames;
    os_unfair_lock_unlock(&_ringLock);
    return count;
}

- (NSUInteger)underrunFrames {
    os_unfair_lock_lock(&_ringLock);
    NSUInteger count = _underrunFrames;
    os_unfair_lock_unlock(&_ringLock);
    return count;
}

- (NSUInteger)droppedFrames {
    os_unfair_lock_lock(&_ringLock);
    NSUInteger count = _droppedFrames;
    os_unfair_lock_unlock(&_ringLock);
    return count;
}

- (void)setPlayoutHandler:(void (^)(const int16_t *, NSUInteger))playoutHandler {
    os_unfair_lock_lock(&_stateLock);
    _playoutHandler = [playoutHandler copy];
    os_unfair_lock_unlock(&_stateLock);
}

- (void (^)(const int16_t *, NSUInteger))playoutHandler {
    os_unfair_lock_lock(&_stateLock);
    void (^handler)(const int16_t *, NSUInteger) = _playoutHandler;
    os_unfair_lock_unlock(&_stateLock);
    return handler;
}

- (void)enqueueRecordedPCM:(const int16_t *)samples frames:(NSUInteger)frames {
    if (samples == NULL || frames == 0) { return; }
    os_unfair_lock_lock(&_stateLock);
    BOOL active = _initialized && _recording;
    os_unfair_lock_unlock(&_stateLock);
    if (!active) { return; }

    os_unfair_lock_lock(&_ringLock);
    NSUInteger incoming = frames;
    if (incoming > kODRingCapacityFrames) {
        NSUInteger skip = incoming - kODRingCapacityFrames;
        samples += skip * kODChannels;
        incoming = kODRingCapacityFrames;
        _droppedFrames += skip;
    }
    if (_ringCount + incoming > kODRingCapacityFrames) {
        NSUInteger drop = _ringCount + incoming - kODRingCapacityFrames;
        _ringRead = (_ringRead + drop) % kODRingCapacityFrames;
        _ringCount -= drop;
        _droppedFrames += drop;
    }
    for (NSUInteger i = 0; i < incoming; i++) {
        NSUInteger dst = (_ringWrite + i) % kODRingCapacityFrames;
        memcpy(_ring + dst * kODChannels, samples + i * kODChannels, kODChannels * sizeof(int16_t));
    }
    _ringWrite = (_ringWrite + incoming) % kODRingCapacityFrames;
    _ringCount += incoming;
    os_unfair_lock_unlock(&_ringLock);
}

- (void)reset {
    os_unfair_lock_lock(&_ringLock);
    _ringRead = 0;
    _ringWrite = 0;
    _ringCount = 0;
    _deliveredFrames = 0;
    _underrunFrames = 0;
    _droppedFrames = 0;
    os_unfair_lock_unlock(&_ringLock);
}

#pragma mark - Timers

- (void)stopTimers {
    if (_recordTimer) {
        dispatch_source_cancel(_recordTimer);
        _recordTimer = nil;
    }
    if (_playoutTimer) {
        dispatch_source_cancel(_playoutTimer);
        _playoutTimer = nil;
    }
}

- (void)deliverRecordedOnce {
    id<RTCAudioDeviceDelegate> delegate;
    os_unfair_lock_lock(&_stateLock);
    delegate = _recording ? _delegate : nil;
    os_unfair_lock_unlock(&_stateLock);
    if (delegate == nil) { return; }

    AudioUnitRenderActionFlags flags = 0;
    AudioTimeStamp timestamp;
    memset(&timestamp, 0, sizeof(timestamp));
    timestamp.mHostTime = mach_absolute_time();
    timestamp.mFlags = kAudioTimeStampHostTimeValid;
    __weak ODAudioDevice *weakSelf = self;
    OSStatus status = delegate.deliverRecordedData(
        &flags, &timestamp, 0, kODFramesPerCallback, NULL, NULL,
        ^OSStatus(AudioUnitRenderActionFlags *actionFlags,
                  const AudioTimeStamp *time,
                  NSInteger bus,
                  UInt32 frameCount,
                  AudioBufferList *inputData,
                  void *context) {
            ODAudioDevice *strongSelf = weakSelf;
            if (strongSelf == nil || inputData == NULL || inputData->mNumberBuffers == 0) { return noErr; }
            int16_t *destination = (int16_t *)inputData->mBuffers[0].mData;
            if (destination == NULL) { return noErr; }
            [strongSelf copyRecordedFrames:frameCount into:destination];
            return noErr;
        });
    if (status != noErr) { return; }
}

- (void)copyRecordedFrames:(UInt32)frames into:(int16_t *)destination {
    NSUInteger requested = frames;
    NSUInteger copied = 0;
    NSUInteger underrun = 0;
    os_unfair_lock_lock(&_ringLock);
    if (_ringCount >= requested) {
        for (NSUInteger i = 0; i < requested; i++) {
            NSUInteger src = (_ringRead + i) % kODRingCapacityFrames;
            memcpy(destination + i * kODChannels, _ring + src * kODChannels, kODChannels * sizeof(int16_t));
        }
        _ringRead = (_ringRead + requested) % kODRingCapacityFrames;
        _ringCount -= requested;
        copied = requested;
    } else {
        for (NSUInteger i = 0; i < _ringCount; i++) {
            NSUInteger src = (_ringRead + i) % kODRingCapacityFrames;
            memcpy(destination + i * kODChannels, _ring + src * kODChannels, kODChannels * sizeof(int16_t));
        }
        copied = _ringCount;
        underrun = requested - copied;
        _ringRead = 0;
        _ringWrite = 0;
        _ringCount = 0;
        memset(destination + copied * kODChannels, 0, underrun * kODChannels * sizeof(int16_t));
    }
    _deliveredFrames += copied;
    _underrunFrames += underrun;
    os_unfair_lock_unlock(&_ringLock);
}

- (void)pullPlayoutOnce {
    id<RTCAudioDeviceDelegate> delegate;
    os_unfair_lock_lock(&_stateLock);
    delegate = _playing ? _delegate : nil;
    os_unfair_lock_unlock(&_stateLock);
    if (delegate == nil) { return; }

    int16_t samples[kODFramesPerCallback * kODChannels];
    memset(samples, 0, sizeof(samples));
    AudioBufferList list;
    memset(&list, 0, sizeof(list));
    list.mNumberBuffers = 1;
    list.mBuffers[0].mNumberChannels = kODChannels;
    list.mBuffers[0].mDataByteSize = sizeof(samples);
    list.mBuffers[0].mData = samples;

    AudioUnitRenderActionFlags flags = 0;
    AudioTimeStamp timestamp;
    memset(&timestamp, 0, sizeof(timestamp));
    timestamp.mHostTime = mach_absolute_time();
    timestamp.mFlags = kAudioTimeStampHostTimeValid;
    OSStatus status = delegate.getPlayoutData(&flags, &timestamp, 0, kODFramesPerCallback, &list);
    if (status != noErr) { return; }
    void (^handler)(const int16_t *, NSUInteger) = self.playoutHandler;
    if (handler != nil) { handler(samples, kODFramesPerCallback); }
}

- (dispatch_source_t)makeTimerOnQueue:(dispatch_queue_t)queue handler:(dispatch_block_t)handler {
    dispatch_source_t timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, queue);
    uint64_t interval = (uint64_t)(kODIOBufferDuration * NSEC_PER_SEC);
    dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 0), interval, 500000);
    dispatch_source_set_event_handler(timer, handler);
    dispatch_resume(timer);
    return timer;
}

#pragma mark - RTCAudioDevice properties

- (double)deviceInputSampleRate { return kODSampleRate; }
- (NSTimeInterval)inputIOBufferDuration { return kODIOBufferDuration; }
- (NSInteger)inputNumberOfChannels { return kODChannels; }
- (NSTimeInterval)inputLatency { return kODIOBufferDuration; }
- (double)deviceOutputSampleRate { return kODSampleRate; }
- (NSTimeInterval)outputIOBufferDuration { return kODIOBufferDuration; }
- (NSInteger)outputNumberOfChannels { return kODChannels; }
- (NSTimeInterval)outputLatency { return kODIOBufferDuration; }
- (BOOL)isInitialized { os_unfair_lock_lock(&_stateLock); BOOL v = _initialized; os_unfair_lock_unlock(&_stateLock); return v; }
- (BOOL)isPlayoutInitialized { os_unfair_lock_lock(&_stateLock); BOOL v = _playoutInitialized; os_unfair_lock_unlock(&_stateLock); return v; }
- (BOOL)isPlaying { os_unfair_lock_lock(&_stateLock); BOOL v = _playing; os_unfair_lock_unlock(&_stateLock); return v; }
- (BOOL)isRecordingInitialized { os_unfair_lock_lock(&_stateLock); BOOL v = _recordingInitialized; os_unfair_lock_unlock(&_stateLock); return v; }
- (BOOL)isRecording { os_unfair_lock_lock(&_stateLock); BOOL v = _recording; os_unfair_lock_unlock(&_stateLock); return v; }

#pragma mark - RTCAudioDevice lifecycle

- (BOOL)initializeWithDelegate:(id<RTCAudioDeviceDelegate>)delegate {
    os_unfair_lock_lock(&_stateLock);
    _delegate = delegate;
    _initialized = delegate != nil;
    BOOL initialized = _initialized;
    os_unfair_lock_unlock(&_stateLock);
    return initialized;
}

- (BOOL)terminateDevice {
    os_unfair_lock_lock(&_stateLock);
    _recording = NO;
    _playing = NO;
    _recordingInitialized = NO;
    _playoutInitialized = NO;
    _initialized = NO;
    _delegate = nil;
    os_unfair_lock_unlock(&_stateLock);
    [self stopTimers];
    [self reset];
    return YES;
}

- (BOOL)initializePlayout {
    os_unfair_lock_lock(&_stateLock);
    _playoutInitialized = YES;
    os_unfair_lock_unlock(&_stateLock);
    return YES;
}

- (BOOL)startPlayout {
    os_unfair_lock_lock(&_stateLock);
    if (!_playoutInitialized) { os_unfair_lock_unlock(&_stateLock); return NO; }
    if (_playing) { os_unfair_lock_unlock(&_stateLock); return YES; }
    _playing = YES;
    os_unfair_lock_unlock(&_stateLock);
    __weak ODAudioDevice *weakSelf = self;
    _playoutTimer = [self makeTimerOnQueue:_playoutQueue handler:^{ [weakSelf pullPlayoutOnce]; }];
    return YES;
}

- (BOOL)stopPlayout {
    os_unfair_lock_lock(&_stateLock);
    _playing = NO;
    os_unfair_lock_unlock(&_stateLock);
    if (_playoutTimer) {
        dispatch_source_cancel(_playoutTimer);
        _playoutTimer = nil;
    }
    return YES;
}

- (BOOL)initializeRecording {
    os_unfair_lock_lock(&_stateLock);
    _recordingInitialized = YES;
    os_unfair_lock_unlock(&_stateLock);
    return YES;
}

- (BOOL)startRecording {
    os_unfair_lock_lock(&_stateLock);
    if (!_recordingInitialized) { os_unfair_lock_unlock(&_stateLock); return NO; }
    if (_recording) { os_unfair_lock_unlock(&_stateLock); return YES; }
    _recording = YES;
    os_unfair_lock_unlock(&_stateLock);
    __weak ODAudioDevice *weakSelf = self;
    _recordTimer = [self makeTimerOnQueue:_recordQueue handler:^{ [weakSelf deliverRecordedOnce]; }];
    return YES;
}

- (BOOL)stopRecording {
    os_unfair_lock_lock(&_stateLock);
    _recording = NO;
    os_unfair_lock_unlock(&_stateLock);
    if (_recordTimer) {
        dispatch_source_cancel(_recordTimer);
        _recordTimer = nil;
    }
    return YES;
}

@end

RTCPeerConnectionFactory *ODCreatePeerConnectionFactory(
    ODAudioDevice *audioDevice,
    id<RTCVideoEncoderFactory> _Nullable encoderFactory,
    id<RTCVideoDecoderFactory> _Nullable decoderFactory) {
    return [[RTCPeerConnectionFactory alloc] initWithEncoderFactory:encoderFactory
                                                    decoderFactory:decoderFactory
                                                       audioDevice:audioDevice];
}
