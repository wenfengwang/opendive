import AVFoundation
import OpenDiveCore
import os

/// OpenDive's voice: speaks the reply sentence by sentence with the Mac's on-device synthesizer.
///
/// Speech is synthesized to buffers (`AVSpeechSynthesizer.write`) and played on the session's
/// audio engine, the same engine as the microphone. Voice processing only cancels echo of audio it
/// plays itself, so this is what keeps OpenDive from hearing, and interrupting, its own voice.
///
/// Sentences are synthesized one at a time (a new `write` cancels the one in progress), each as
/// soon as the previous one is synthesized, which is much faster than it plays, so there is no
/// gap between sentences. `stopSpeaking()` mutes the player at once and returns in microseconds;
/// the next render cycle is silent, so OpenDive stops within about 10 ms plus the device latency.
final class Voice: SpeechVoice, @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "voice")
    /// A sentence whose synthesis shows no sign of finishing by then is skipped.
    static let synthesisTimeout: TimeInterval = 8

    /// The reply became audible; the time is on the host clock (`ProcessInfo.systemUptime`).
    /// Called on the voice's queue.
    var onStartedSpeaking: (@Sendable (TimeInterval) -> Void)? {
        get { handlers.withLock { $0.started } }
        set { handlers.withLock { $0.started = newValue } }
    }

    /// Everything has been spoken, or speech was stopped. Called on the voice's queue.
    var onFinishedSpeaking: (@Sendable () -> Void)? {
        get { handlers.withLock { $0.finished } }
        set { handlers.withLock { $0.finished = newValue } }
    }

    /// Speaking rate, as for `AVSpeechUtterance.rate`.
    var rate: Float {
        get { state.withLock { $0.rate } }
        set { state.withLock { $0.rate = min(max(newValue, AVSpeechUtteranceMinimumSpeechRate), AVSpeechUtteranceMaximumSpeechRate) } }
    }

    private struct Handlers {
        var started: (@Sendable (TimeInterval) -> Void)?
        var finished: (@Sendable () -> Void)?
    }

    private enum Item {
        case sentence(String)
        /// Loads a voice so the first real sentence in its language starts without delay.
        case warmUp(locale: String)
    }

    private struct State {
        var gate = PlaybackGate()
        var generation: Int { gate.generation }
        var pending: [Item] = []
        var synthesizing = false
        var speaking = false
        var audible = false
        var lastSentencePlayed = false
        var playbackEnded: TimeInterval?
        var replyLocale: String?
        var rate = AVSpeechUtteranceDefaultSpeechRate
        /// When the audio queued on the player will have been heard (host clock).
        var queueEnd: TimeInterval = 0
    }

    private let host: AudioEngineHost
    private let playback: PlaybackReference
    private let state = OSAllocatedUnfairLock(initialState: State())
    private let handlers = OSAllocatedUnfairLock(initialState: Handlers())
    /// The synthesizer and voice selection live here.
    private let queue = DispatchQueue(label: "ai.opendive.voice", qos: .userInteractive)
    private let synthesizer = AVSpeechSynthesizer()
    private let selector = VoiceSelector()
    private var voicesObserver: NSObjectProtocol?

    /// Everything played is recorded in `playback`, so the listener can recognize its echo.
    init(host: AudioEngineHost, playback: PlaybackReference) {
        self.host = host
        self.playback = playback
        voicesObserver = NotificationCenter.default.addObserver(
            forName: AVSpeechSynthesizer.availableVoicesDidChangeNotification, object: nil, queue: nil
        ) { [weak self] _ in
            guard let self else { return }
            self.queue.async { self.selector.reloadVoices() }
        }
    }

    deinit {
        if let voicesObserver { NotificationCenter.default.removeObserver(voicesObserver) }
    }

    var isSpeaking: Bool { state.withLock { $0.speaking } }
    var lastPlaybackEnd: TimeInterval? { state.withLock { $0.playbackEnded } }

    /// Loads the voices OpenDive is likely to use. The first sentence in a cold voice can take a
    /// second to start; warmed up, it starts in tens of milliseconds.
    func warmUp() {
        queue.async {
            let items = self.selector.likelyLocales.map { Item.warmUp(locale: $0) }
            self.enqueue(items, speaking: false)
        }
    }

    func speak(_ sentence: String) {
        let text = sentence.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        enqueue([.sentence(text)], speaking: true)
    }

    /// On the microphone queue, before recognition or a hop to the main actor. Keep speaking
    /// and approval state intact until the session cancels the interrupted response.
    func speechStarted(at onset: TimeInterval) -> TimeInterval? {
        guard state.withLock({ $0.gate.hold(at: onset) }) else { return nil }
        let mutedAt = host.mutePlayer(while: { self.state.withLock { $0.gate.scheduled > 0 } })
        if let mutedAt { playback.cancel(after: mutedAt) }
        return mutedAt
    }

    func acknowledgeSpeechStart(at onset: TimeInterval) {
        state.withLock { $0.gate.acknowledge(at: onset) }
    }

    func listenerStopped() {
        state.withLock { $0.gate.endSession() }
    }

    func stopSpeaking() {
        let wasSpeaking = state.withLock { s -> Bool in
            s.gate.stop()
            s.pending.removeAll()
            s.synthesizing = false
            s.audible = false
            s.playbackEnded = nil
            s.lastSentencePlayed = false
            s.replyLocale = nil
            s.queueEnd = 0
            defer { s.speaking = false }
            return s.speaking
        }
        // Muting is instant; stopping the player waits for the render thread, so it runs on the
        // voice queue, ahead of anything a later `speak` schedules there.
        host.mutePlayer()
        playback.cancel(after: ProcessInfo.processInfo.systemUptime)
        queue.async {
            self.synthesizer.stopSpeaking(at: .immediate)
            self.host.stopPlayer()
        }
        if wasSpeaking {
            Self.log.debug("Stopped speaking")
            queue.async { self.onFinishedSpeaking?() }
        }
    }

    /// The audio engine was rebuilt or lost its device: whatever was queued on the player is gone.
    func engineStateChanged(_ state: AudioEngineHost.State) {
        guard state != .running else { return }
        stopSpeaking()
    }

    // MARK: - Synthesis

    private func enqueue(_ items: [Item], speaking: Bool) {
        let start: Int? = state.withLock { s in
            guard !speaking || !s.gate.isHeld else { return nil }
            s.pending += items
            if speaking {
                s.speaking = true
                s.playbackEnded = nil
            }
            guard !s.synthesizing else { return nil }
            s.synthesizing = true
            return s.generation
        }
        if let start { queue.async { self.synthesizeNext(generation: start) } }
    }

    /// On `queue`: starts synthesizing the next item, or settles when there is none.
    private func synthesizeNext(generation: Int) {
        let next: (item: Item, replyLocale: String?, rate: Float)? = state.withLock { s in
            guard s.generation == generation else { return nil }
            guard !s.pending.isEmpty else {
                s.synthesizing = false
                return nil
            }
            let item = s.pending.removeFirst()
            if case .sentence = item { s.lastSentencePlayed = false }
            return (item, s.replyLocale, s.rate)
        }
        guard let next else {
            finishIfIdle(generation: generation)
            return
        }

        let utterance: AVSpeechUtterance
        switch next.item {
        case .sentence(let text):
            let locale = selector.locale(for: text, replyLocale: next.replyLocale)
            state.withLock { if $0.generation == generation { $0.replyLocale = locale } }
            utterance = AVSpeechUtterance(string: text)
            utterance.voice = selector.voice(for: locale)
        case .warmUp(let locale):
            utterance = AVSpeechUtterance(string: locale.hasPrefix("zh") || locale.hasPrefix("ja") ? "好" : "OK")
            utterance.voice = selector.voice(for: locale)
            utterance.volume = 0
        }
        utterance.rate = next.rate

        let job = SynthesisJob(generation: generation, plays: { if case .sentence = next.item { true } else { false } }())
        synthesizer.write(utterance) { [weak self] buffer in
            guard let self, let pcm = buffer as? AVAudioPCMBuffer else { return }
            self.received(pcm, job: job)
        }
        queue.asyncAfter(deadline: .now() + Self.synthesisTimeout) { [weak self] in
            guard let self, job.markFinished() else { return }
            self.state.withLock { if $0.generation == generation { $0.lastSentencePlayed = false } }
            Self.log.error("Speech synthesis did not finish; skipping a sentence")
            self.synthesizeNext(generation: generation)
        }
    }

    /// On the synthesizer's thread: one buffer of speech, or the empty buffer that ends it.
    private func received(_ buffer: AVAudioPCMBuffer, job: SynthesisJob) {
        guard state.withLock({ $0.generation == job.generation }) else { return }
        if buffer.frameLength == 0 {
            if job.plays, let tail = job.flush() { play(tail, generation: job.generation) }
            guard job.markFinished() else { return }
            queue.async { self.synthesizeNext(generation: job.generation) }
            return
        }
        guard job.plays, let converted = job.convert(buffer) else { return }
        play(converted, generation: job.generation)
    }

    private func play(_ buffer: AVAudioPCMBuffer, generation: Int) {
        guard buffer.frameLength > 0 else { return }
        let now = ProcessInfo.processInfo.systemUptime
        let latency = host.outputLatency
        let duration = Double(buffer.frameLength) / buffer.format.sampleRate
        let timing: (first: Bool, heardAt: TimeInterval)? = state.withLock { s in
            guard s.generation == generation, !s.gate.isHeld else { return nil }
            s.lastSentencePlayed = true
            let heardAt = max(now + latency, s.queueEnd)
            s.queueEnd = heardAt + duration
            defer { s.audible = true }
            return (!s.audible, heardAt)
        }
        guard let (first, heardAt) = timing else { return }
        // Never call into the engine while holding `state`: stopping the player calls back into it.
        let scheduled = host.schedule(buffer, reserve: { [state] in state.withLock { $0.gate.schedule(generation) } }) {
            [weak self] in self?.played(generation: generation)
        }
        guard scheduled else {
            Self.log.error("Audio engine is not running; dropping speech")
            stopSpeaking()
            return
        }
        // A concurrent interruption may have removed the reference while we scheduled.
        let current = { @Sendable [state] in state.withLock { $0.generation == generation && !$0.gate.isHeld } }
        playback.record(buffer, startingAt: heardAt, isCurrent: current)
        if first {
            queue.async { if current() { self.onStartedSpeaking?(heardAt) } }
        }
    }

    private func played(generation: Int) {
        state.withLock { $0.gate.played(generation) }
        finishIfIdle(generation: generation)
    }

    private func finishIfIdle(generation: Int) {
        let finished = state.withLock { s -> Bool in
            guard s.generation == generation, s.speaking, !s.synthesizing,
                  !s.gate.isHeld, s.gate.scheduled == 0, s.pending.isEmpty
            else { return false }
            s.speaking = false
            if s.lastSentencePlayed { s.playbackEnded = ProcessInfo.processInfo.systemUptime }
            s.audible = false
            s.replyLocale = nil
            return true
        }
        if finished { queue.async { self.onFinishedSpeaking?() } }
    }
}

/// One sentence being synthesized: converts the synthesizer's buffers to the player's format.
/// Its buffers arrive in order on one thread; the lock covers the timeout racing the last one.
private final class SynthesisJob: @unchecked Sendable {
    let generation: Int
    /// False for warm-ups, whose audio is discarded.
    let plays: Bool
    private let lock = NSLock()
    private var finished = false
    private var converter: AVAudioConverter?

    init(generation: Int, plays: Bool) {
        self.generation = generation
        self.plays = plays
    }

    /// True for the first caller only: either the end of synthesis or the timeout.
    func markFinished() -> Bool {
        lock.withLock {
            defer { finished = true }
            return !finished
        }
    }

    func convert(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        let format = AudioEngineHost.playerFormat
        if converter == nil || converter?.inputFormat != buffer.format {
            converter = AVAudioConverter(from: buffer.format, to: format)
            converter?.primeMethod = .none
        }
        return run(input: buffer, frames: buffer.frameLength)
    }

    /// The samples the converter still holds at the end of the sentence.
    func flush() -> AVAudioPCMBuffer? {
        guard converter != nil else { return nil }
        defer { converter = nil }
        return run(input: nil, frames: 64)
    }

    private func run(input: AVAudioPCMBuffer?, frames: AVAudioFrameCount) -> AVAudioPCMBuffer? {
        guard let converter else { return nil }
        let ratio = AudioEngineHost.playerFormat.sampleRate / converter.inputFormat.sampleRate
        let capacity = AVAudioFrameCount((Double(frames) * ratio).rounded(.up)) + 64
        guard let output = AVAudioPCMBuffer(pcmFormat: AudioEngineHost.playerFormat, frameCapacity: capacity)
        else { return nil }
        nonisolated(unsafe) var pending = input
        var error: NSError?
        let status = converter.convert(to: output, error: &error) { _, outStatus in
            guard let buffer = pending else {
                outStatus.pointee = input == nil ? .endOfStream : .noDataNow
                return nil
            }
            pending = nil
            outStatus.pointee = .haveData
            return buffer
        }
        guard status != .error else { return nil }
        return output
    }
}
