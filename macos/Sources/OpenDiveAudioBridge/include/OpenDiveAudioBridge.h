#import <Foundation/Foundation.h>
#import <WebRTC/WebRTC.h>

NS_ASSUME_NONNULL_BEGIN

/// A 48 kHz stereo 16-bit PCM audio endpoint for WebRTC.
///
/// The app pushes processed microphone audio into this device, and WebRTC's
/// audio device module pulls 10 ms frames for Opus encoding. Decoded remote
/// audio is delivered to `playoutHandler` when one is installed.
@interface ODAudioDevice : NSObject

@property (nonatomic, copy, nullable) void (^playoutHandler)(const int16_t *samples, NSUInteger frames);

/// Queues interleaved stereo 48 kHz Int16 samples. Frames are usually 480 (10 ms).
- (void)enqueueRecordedPCM:(const int16_t *)samples frames:(NSUInteger)frames;

/// Drops queued recording audio and counters. Safe to call between sessions.
- (void)reset;

@property (nonatomic, readonly) NSUInteger queuedFrames;
@property (nonatomic, readonly) NSUInteger deliveredFrames;
@property (nonatomic, readonly) NSUInteger underrunFrames;
@property (nonatomic, readonly) NSUInteger droppedFrames;

@end

/// Creates a peer connection factory that uses `audioDevice` instead of the
/// platform's default audio device.
FOUNDATION_EXPORT RTCPeerConnectionFactory *ODCreatePeerConnectionFactory(
    ODAudioDevice *audioDevice,
    id<RTCVideoEncoderFactory> _Nullable encoderFactory,
    id<RTCVideoDecoderFactory> _Nullable decoderFactory);

NS_ASSUME_NONNULL_END
