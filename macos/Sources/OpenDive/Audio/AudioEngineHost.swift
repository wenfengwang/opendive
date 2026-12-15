import AppKit
import AVFoundation
import OpenDiveCore
import os

/// The one audio engine of a session. The microphone and OpenDive's voice share it so voice
/// processing hears both sides: it cancels OpenDive's own voice out of the microphone.
///
/// Starting and restarting the engine with voice processing takes a few hundred milliseconds, so
/// all of it runs on a private queue, never the main thread. When the audio device changes or the
/// Mac wakes, the engine is rebuilt for the new device; if that fails (no microphone left), the
/// host reports it and tries again on the next device change.
final class AudioEngineHost: @unchecked Sendable {
    /// What the voice player node plays: mono 32-bit float at 24 kHz.
    static let playerFormat = AVAudioFormat(standardFormatWithSampleRate: 24_000, channels: 1)!

    /// Microphone samples (channel 0, device rate) and the host time, in seconds, at which the last
    /// one was heard. Called on the audio I/O thread for every render quantum (~10 ms).
    typealias InputHandler = @Sendable (_ samples: [Float], _ sampleRate: Double, _ endTime: TimeInterval) -> Void

    enum State: Equatable, Sendable {
        case running
        /// The engine was rebuilt for a new device; anything queued on `player` is gone.
        case restarted
        /// No usable audio device; recovery is automatic when one appears.
        case unavailable
    }

    let engine = AVAudioEngine()
    let player = AVAudioPlayerNode()

    /// Called on the host's queue when the engine restarts or becomes unavailable.
    var onStateChange: (@Sendable (State) -> Void)? {
        get { stateHandler.withLock { $0 }?.call }
        set { stateHandler.withLock { $0 = newValue.map(StateHandlerBox.init) } }
    }

    private static let log = Logger(subsystem: "ai.opendive.mac", category: "audio")

    private let queue = DispatchQueue(label: "ai.opendive.audio-engine", qos: .userInitiated)
    /// Closures live in class boxes: `withLock` writes its inout state back, and a bare function
    /// value gains a reabstraction thunk on every read, overflowing the I/O thread's stack.
    private let inputHandler = OSAllocatedUnfairLock<InputHandlerBox?>(initialState: nil)
    private let stateHandler = OSAllocatedUnfairLock<StateHandlerBox?>(initialState: nil)
    private let running = OSAllocatedUnfairLock(initialState: false)
    /// Held while the engine starts or stops, and while the voice starts the player: playing on a
    /// stopped engine raises an exception.
    private let lifecycle = NSLock()
    /// A delayed mute must never silence the next reply after a concurrent device reset.
    /// Separate from lifecycle so it never waits for hardware startup or player.stop().
    private let volume = NSLock()
    // Only touched on `queue`.
    private var wanted = false
    private var configured = false
    private var sink: AVAudioSinkNode?
    private var observers: [NSObjectProtocol] = []

    init() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil
        ) { [weak self] _ in
            guard let self else { return }
            self.queue.async { self.rebuild(reason: "device change") }
        })
        // Audio devices can come back different after sleep.
        observers.append(NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: nil
        ) { [weak self] _ in
            guard let self else { return }
            self.queue.async { self.rebuild(reason: "wake") }
        })
    }

    deinit {
        for observer in observers {
            NotificationCenter.default.removeObserver(observer)
            NSWorkspace.shared.notificationCenter.removeObserver(observer)
        }
        engine.stop()
    }

    var isRunning: Bool { running.withLock { $0 } }

    /// The time from handing audio to the device until it is heard.
    var outputLatency: TimeInterval { engine.outputNode.presentationLatency }

    func setInputHandler(_ handler: InputHandler?) {
        inputHandler.withLock { $0 = handler.map(InputHandlerBox.init) }
    }

    /// Queues a buffer in `playerFormat` on the voice player and makes sure it is playing.
    /// `reserve` is checked under the same lock as `stopPlayer()`, so a buffer whose speech was
    /// stopped meanwhile is dropped instead of playing after the stop; it returns true then.
    /// Returns false, without scheduling, when the engine isn't running.
    func schedule(_ buffer: AVAudioPCMBuffer, reserve: () -> Bool, completion: @escaping @Sendable () -> Void) -> Bool {
        lifecycle.withLock {
            guard running.withLock({ $0 }) else { return false }
            guard reserve() else { return true }
            player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { _ in completion() }
            if !player.isPlaying { player.play() }
            return true
        }
    }

    /// Time of the software mute, before the next render cycle and device output latency.
    @discardableResult
    func mutePlayer(while needed: () -> Bool = { true }) -> TimeInterval? {
        volume.withLock {
            guard needed() else { return nil }
            player.volume = 0
            return ProcessInfo.processInfo.systemUptime
        }
    }

    /// Drops everything queued on the player and unmutes it. Waits for the render thread, which
    /// can take tens of milliseconds, so call it off the main thread, after `mutePlayer()`.
    func stopPlayer() {
        lifecycle.withLock {
            player.stop()
            volume.withLock { player.volume = 1 }
        }
    }

    /// Starts the engine if it isn't running. Safe to call from the microphone and the voice.
    func start() async throws {
        try await SessionStartup.onDeviceQueue(queue) { checkCancellation in
            try self.startOnQueue(checkCancellation: checkCancellation)
        }
    }

    /// Stops the engine and releases the microphone. Returns once it has stopped.
    func stop() async {
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            queue.async {
                self.wanted = false
                self.stopEngine()
                continuation.resume()
            }
        }
    }

    // MARK: - On the queue

    private func startOnQueue(checkCancellation: () throws -> Void = {}) throws {
        lifecycle.lock()
        defer { lifecycle.unlock() }
        try checkCancellation()
        wanted = true
        guard !running.withLock({ $0 }) else { return }
        do {
            if !configured {
                try configure()
                configured = true
            }
            try checkCancellation()
            try connectGraph()
            engine.prepare()
            try checkCancellation()
            try engine.start()
            try checkCancellation()
            running.withLock { $0 = true }
            Self.log.info("Audio engine started")
        } catch {
            // A queued configuration change must not restart a failed launch. Only
            // rebuild() opts an already active session back into device recovery.
            wanted = false
            if !(error is CancellationError) {
                Self.log.error("Audio engine failed to start: \(error.localizedDescription, privacy: .public)")
            }
            stopEngineLocked()
            throw error
        }
    }

    private func stopEngine() {
        lifecycle.withLock { stopEngineLocked() }
    }

    private func stopEngineLocked() {
        player.stop()
        engine.stop()
        if let sink {
            engine.disconnectNodeInput(sink)
            engine.detach(sink)
            self.sink = nil
        }
        if running.withLock({ $0 }) { Self.log.info("Audio engine stopped") }
        running.withLock { $0 = false }
    }

    private func rebuild(reason: String) {
        guard wanted else { return }
        Self.log.info("Rebuilding audio engine after \(reason, privacy: .public)")
        stopEngine()
        do {
            try startOnQueue()
            onStateChange?(.restarted)
        } catch {
            wanted = true       // keep trying on the next device change
            onStateChange?(.unavailable)
        }
    }

    private func configure() throws {
        // Voice processing must be switched on before the graph is built and the engine starts.
        // On the input node it covers the output too, giving echo cancellation between them.
        let input = engine.inputNode
        try input.setVoiceProcessingEnabled(true)
        // By default voice processing ducks every other app hard; keep the user's audio audible.
        input.voiceProcessingOtherAudioDuckingConfiguration =
            AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: true, duckingLevel: .min)
        engine.attach(player)
    }

    /// (Re)connects voice and microphone using the current device formats.
    private func connectGraph() throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { throw VoiceIOError.noMicrophone }

        engine.disconnectNodeOutput(player)
        engine.connect(player, to: engine.mainMixerNode, format: Self.playerFormat)
        // Voice processing refuses to initialize unless what we render runs at the same rate as
        // what it captures ("client-side input and output formats do not match"), and the output
        // device's own rate often differs (44.1 kHz speakers, 48 kHz microphone).
        engine.disconnectNodeOutput(engine.mainMixerNode)
        engine.connect(engine.mainMixerNode, to: engine.outputNode,
                       format: AVAudioFormat(standardFormatWithSampleRate: format.sampleRate, channels: 2))
        if let sink {
            engine.disconnectNodeInput(sink)
            engine.detach(sink)
        }
        let newSink = makeSink(format: format)
        engine.attach(newSink)
        engine.connect(input, to: newSink, format: format)
        sink = newSink
    }

    /// A sink node receives each render quantum (~10 ms) directly, unlike a tap which batches
    /// ~100 ms. Low microphone latency is what makes barge-in fast.
    private func makeSink(format: AVAudioFormat) -> AVAudioSinkNode {
        let sampleRate = format.sampleRate
        let stride = format.isInterleaved ? max(Int(format.channelCount), 1) : 1
        let handlerBox = inputHandler
        return AVAudioSinkNode { timestamp, frameCount, bufferList -> OSStatus in
            guard let handler = handlerBox.withLock({ $0 })?.call else { return noErr }
            let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: bufferList))
            guard let first = buffers.first, let data = first.mData else { return noErr }
            let floats = data.assumingMemoryBound(to: Float.self)
            let count = Int(frameCount)
            var samples = [Float](repeating: 0, count: count)
            for i in 0..<count { samples[i] = floats[i * stride] }   // channel 0: the processed voice
            let stamp = timestamp.pointee
            let start = stamp.mFlags.contains(.hostTimeValid)
                ? AVAudioTime.seconds(forHostTime: stamp.mHostTime)
                : ProcessInfo.processInfo.systemUptime - Double(count) / sampleRate
            handler(samples, sampleRate, start + Double(count) / sampleRate)
            return noErr
        }
    }
}

private final class InputHandlerBox: Sendable {
    let call: AudioEngineHost.InputHandler
    init(_ call: @escaping AudioEngineHost.InputHandler) { self.call = call }
}

private final class StateHandlerBox: Sendable {
    let call: @Sendable (AudioEngineHost.State) -> Void
    init(_ call: @escaping @Sendable (AudioEngineHost.State) -> Void) { self.call = call }
}
