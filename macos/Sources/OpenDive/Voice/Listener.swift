import Foundation
import OpenDiveCore
import os

/// What the listener heard, in order.
enum ListenerEvent: Sendable {
    /// Speech started, a newer partial transcript, or speech ended.
    case speech(SpeechSignal)
    /// A piece of the utterance in progress, to stage while the user is still talking.
    case fragment(AudioFragment)
    /// The whole utterance, right after `.speech(.ended)`.
    case utterance(Utterance)
    /// The microphone stopped delivering audio; listening resumes on its own when it can.
    case microphoneLost(VoiceIOError)
    /// The microphone is back after `microphoneLost`.
    case microphoneRestored
}

/// Listens to the user the way a person does: notices at once when they start talking, waits for
/// them to finish, and keeps what they said.
///
/// Speech start comes from the local voice activity detector, about 120 ms after the user starts,
/// so OpenDive can stop talking without waiting for speech recognition. Times in `SpeechSignal` are
/// on the host clock (`ProcessInfo.systemUptime`): `started(at:)` is when the voice began and
/// `ended(at:)` when it stopped, both before the detector's confirmation delay.
final class Listener: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "voice")
    /// Audio after the last voiced frame that stays in the utterance, so the last word isn't clipped.
    static let keptTail: TimeInterval = 0.15
    /// Frames of lead-in handed to the recognizer (300 ms), matching the recorder's pre-roll.
    static let leadFrames = 15

    private let microphone: Microphone
    private let playback: PlaybackReference
    private let transcripts = OSAllocatedUnfairLock(initialState: false)

    // Only touched on `microphone.queue`.
    private var onEvent: (@Sendable (ListenerEvent) -> Void)?
    private var detector = VoiceActivityDetector()
    private var recorder = UtteranceRecorder()
    private var transcriber: UtteranceTranscriber?
    private var lead: [AudioFrame] = []
    private var lost = false
    private var lastFrameTime: TimeInterval = 0

    /// `playback` tells the listener what OpenDive is saying, so its echo is not taken for the user.
    init(microphone: Microphone, playback: PlaybackReference) {
        self.microphone = microphone
        self.playback = playback
    }

    /// Whether on-device transcripts are being produced.
    var transcriptsAvailable: Bool { transcripts.withLock { $0 } }

    /// Starts listening. Throws `VoiceIOError` when the microphone can't be used.
    func start(onEvent: @escaping @Sendable (ListenerEvent) -> Void) async throws {
        guard await Microphone.requestPermission() else { throw VoiceIOError.microphoneDenied }
        let recognitionAllowed = await UtteranceTranscriber.requestAuthorization()
        let queue = microphone.queue
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            queue.async { [weak self] in
                defer { continuation.resume() }
                guard let self else { return }
                self.reset()
                self.onEvent = onEvent
                self.transcriber = recognitionAllowed ? UtteranceTranscriber(queue: queue) : nil
                self.transcriber?.onPartial = { [weak self] text in self?.emit(.speech(.partial(text))) }
                self.transcripts.withLock { $0 = self.transcriber != nil }
            }
        }
        do {
            try await microphone.start { [weak self] frame in self?.process(frame) }
        } catch let error as VoiceIOError {
            await shutDown()
            throw error
        } catch {
            Self.log.error("Microphone failed to start: \(error.localizedDescription, privacy: .public)")
            await shutDown()
            throw VoiceIOError.audioUnavailable
        }
        Self.log.info("Listening")
    }

    /// Stops listening and drops any utterance in progress. Returns once nothing more will be emitted.
    func stop() async {
        microphone.stop()
        await shutDown()
        Self.log.info("Stopped listening")
    }

    /// The audio engine was rebuilt or lost its device. Called by the owner of the engine.
    func engineStateChanged(_ state: AudioEngineHost.State) {
        microphone.queue.async {
            guard self.onEvent != nil else { return }
            // Audio before and after a device change doesn't belong to one utterance.
            if self.detector.isSpeaking { self.finishUtterance(lastVoice: self.lastFrameTime, now: self.lastFrameTime) }
            // A new device has its own noise floor and echo path: learn both again.
            self.detector = VoiceActivityDetector()
            self.lead.removeAll()
            switch state {
            case .running, .restarted:
                if self.lost {
                    self.lost = false
                    self.emit(.microphoneRestored)
                }
            case .unavailable:
                if !self.lost {
                    self.lost = true
                    self.emit(.microphoneLost(Microphone.isAuthorized ? .noMicrophone : .microphoneDenied))
                }
            }
        }
    }

    // MARK: - On the microphone queue

    private func process(_ frame: AudioFrame) {
        guard onEvent != nil else { return }
        lastFrameTime = frame.endTime
        lead.append(frame)
        if lead.count > Self.leadFrames { lead.removeFirst(lead.count - Self.leadFrames) }

        let event = detector.process(
            frame.samples, endingAt: frame.endTime, playbackLevel: playback.level(near: frame.endTime))
        // Appended before a start is handled, so the frame that confirmed speech is in the pre-roll.
        if let fragment = recorder.append(frame.samples) { emit(.fragment(fragment)) }

        switch event {
        case .speechStarted(let onset):
            recorder.begin()
            transcriber?.begin(with: lead)
            Self.log.debug("Speech started; detected \(Int((frame.endTime - onset) * 1000)) ms after onset")
            emit(.speech(.started(at: onset)))
        case .speechEnded(let lastVoice):
            transcriber?.append(frame)
            finishUtterance(lastVoice: lastVoice, now: frame.endTime)
        case nil:
            if recorder.isRecording { transcriber?.append(frame) }
            if recorder.hasReachedLimit, detector.isSpeaking {
                Self.log.notice("Utterance reached the length limit; ending it")
                detector.reset()
                finishUtterance(lastVoice: frame.endTime, now: frame.endTime)
            }
        }
    }

    private func finishUtterance(lastVoice: TimeInterval, now: TimeInterval) {
        let transcript = transcriber?.end() ?? ""
        emit(.speech(.ended(at: lastVoice, transcript: transcript)))
        let trailing = max(0, now - lastVoice - Self.keptTail)
        if let utterance = recorder.end(trimmingTrailing: trailing) {
            Self.log.debug("Utterance of \(utterance.duration, format: .fixed(precision: 2)) s; transcript \(transcript, privacy: .private)")
            emit(.utterance(utterance))
        }
    }

    private func emit(_ event: ListenerEvent) {
        onEvent?(event)
    }

    private func reset() {
        detector = VoiceActivityDetector()     // a new session may use other devices: relearn echo
        recorder = UtteranceRecorder()
        lead.removeAll()
        lost = false
    }

    private func shutDown() async {
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            microphone.queue.async {
                self.onEvent = nil
                self.transcriber?.cancelAll()
                self.transcriber = nil
                self.transcripts.withLock { $0 = false }
                self.reset()
                continuation.resume()
            }
        }
    }
}
