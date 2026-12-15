import AVFoundation
import OpenDiveCore
import os
import Speech

/// On-device transcripts help determine whether speech was meant for OpenDive. The model
/// also receives audio, so OpenDive can keep working when recognition is unavailable.
///
/// Audio never leaves the Mac for recognition (`requiresOnDeviceRecognition`). Each utterance
/// gets its own request, which keeps requests short and their results unambiguous.
/// All methods must be called on `queue`; results are delivered there too.
final class UtteranceTranscriber: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "voice")
    private static let format = AVAudioFormat(standardFormatWithSampleRate: PCM16.sampleRate, channels: 1)!

    /// A newer partial transcript of the current utterance. Called on `queue`.
    var onPartial: ((String) -> Void)?

    let locale: Locale
    private let recognizer: SFSpeechRecognizer
    private let queue: DispatchQueue
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var utterance = 0
    private var latest = UtteranceTranscript()
    private var lastAudioTime: TimeInterval?
    /// Requests whose audio has ended, kept until their final result so they can be cancelled.
    private var finishing: [Int: SFSpeechRecognitionTask] = [:]

    /// Nil when no language the user speaks can be recognized on this Mac.
    init?(queue: DispatchQueue, preferredLanguages: [String] = Locale.preferredLanguages) {
        for identifier in SpeechLocales.recognitionCandidates(preferredLanguages: preferredLanguages) {
            let locale = Locale(identifier: identifier)
            guard let recognizer = SFSpeechRecognizer(locale: locale), recognizer.supportsOnDeviceRecognition
            else { continue }
            let operations = OperationQueue()
            operations.underlyingQueue = queue
            recognizer.queue = operations
            self.recognizer = recognizer
            self.locale = locale
            self.queue = queue
            Self.log.info("On-device speech recognition in \(identifier, privacy: .public)")
            return
        }
        Self.log.notice("No on-device speech recognizer for the user's languages; continuing without transcripts")
        return nil
    }

    /// Whether the user allowed speech recognition, asking the first time. False when the app
    /// bundle lacks a usage description, since asking would then terminate the app.
    static func requestAuthorization() async -> Bool {
        switch SFSpeechRecognizer.authorizationStatus() {
        case .authorized:
            return true
        case .notDetermined:
            guard Bundle.main.object(forInfoDictionaryKey: "NSSpeechRecognitionUsageDescription") != nil else {
                log.fault("NSSpeechRecognitionUsageDescription is missing from Info.plist; transcripts are off")
                return false
            }
            return await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0 == .authorized) }
            }
        default:
            return false
        }
    }

    /// Starts a transcript for a new utterance, beginning with the audio heard before detection.
    func begin(with lead: [AudioFrame]) {
        cancelCurrent()
        utterance += 1
        guard recognizer.isAvailable else { return }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        request.addsPunctuation = true
        request.taskHint = .dictation
        let id = utterance
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            self?.handle(id: id, text: result?.bestTranscription.formattedString,
                         isFinal: result?.isFinal ?? false, failed: error != nil)
        }
        self.request = request
        for frame in lead { append(frame) }
    }

    func append(_ frame: AudioFrame) {
        guard let request,
              let buffer = AVAudioPCMBuffer(pcmFormat: Self.format, frameCapacity: AVAudioFrameCount(frame.samples.count)),
              let channel = buffer.floatChannelData?[0]
        else { return }
        buffer.frameLength = AVAudioFrameCount(frame.samples.count)
        frame.samples.withUnsafeBufferPointer { channel.update(from: $0.baseAddress!, count: $0.count) }
        request.append(buffer)
        lastAudioTime = frame.endTime
    }

    /// The utterance ended: returns the newest transcript at once, without waiting for the
    /// recognizer to finish, so the turn is never delayed by recognition.
    func end() -> UtteranceTranscript {
        if let request, let task {
            request.endAudio()
            finishing[utterance] = task
        }
        request = nil
        task = nil
        defer { latest = UtteranceTranscript() }
        return latest
    }

    /// Stops everything, including requests still finishing.
    func cancelAll() {
        cancelCurrent()
        for task in finishing.values { task.cancel() }
        finishing.removeAll()
    }

    private func cancelCurrent() {
        task?.cancel()
        task = nil
        request = nil
        latest = UtteranceTranscript()
        lastAudioTime = nil
    }

    private func handle(id: Int, text: String?, isFinal: Bool, failed: Bool) {
        if isFinal || failed { finishing[id] = nil }
        guard id == utterance, request != nil else { return }
        let prior = latest.text
        latest.update(text, isFinal: isFinal, failed: failed, through: lastAudioTime)
        if latest.text != prior { onPartial?(latest.text) }
        if isFinal || failed {
            task = nil
            request = nil
        }
    }
}
