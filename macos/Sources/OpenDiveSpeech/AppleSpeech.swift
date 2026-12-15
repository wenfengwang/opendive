import AVFoundation
import Speech

@MainActor
final class AppleSpeech: SpeechSource {
    private var recognizer: SFSpeechRecognizer?
    private var task: SFSpeechRecognitionTask?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var engine: AVAudioEngine?
    private var monitor: Task<Void, Never>?

    func authorize() async throws {
        // A SwiftPM executable without the app's privacy declarations would be
        // terminated by macOS if it attempted to request either permission.
        for key in ["NSMicrophoneUsageDescription", "NSSpeechRecognitionUsageDescription"] {
            guard let value = Bundle.main.object(forInfoDictionaryKey: key) as? String,
                  !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            else { throw SpeechFailure.bundle }
        }

        if SFSpeechRecognizer.authorizationStatus() == .notDetermined {
            await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { @Sendable _ in continuation.resume() }
            }
        }
        try Task.checkCancellation()
        guard SFSpeechRecognizer.authorizationStatus() == .authorized else { throw SpeechFailure.speech }
        if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
            _ = await AVCaptureDevice.requestAccess(for: .audio)
        }
        try Task.checkCancellation()
    }

    var accessFailure: SpeechFailure? {
        guard SFSpeechRecognizer.authorizationStatus() == .authorized else { return .speech }
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else { return .microphone }
        return nil
    }

    func listen(_ language: VoiceInput.Language, receive: @escaping @MainActor @Sendable (SpeechEvent) -> Void) throws {
        if let accessFailure { throw accessFailure }
        let locale = Locale(identifier: language.rawValue)
        guard let recognizer = SFSpeechRecognizer(locale: locale),
              recognizer.locale.language.languageCode == locale.language.languageCode,
              recognizer.supportsOnDeviceRecognition, recognizer.isAvailable
        else { throw SpeechFailure.unavailable }

        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0 else { throw SpeechFailure.noAudio }

        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        self.recognizer = recognizer
        self.request = request
        self.engine = engine
        task = recognizer.recognitionTask(with: request) { @Sendable result, error in
            let event: SpeechEvent
            if let result, error == nil {
                let text = result.bestTranscription.formattedString
                event = result.isFinal ? .final(text) : .partial(text)
            } else {
                event = .failure(.interrupted)
            }
            DispatchQueue.main.async { receive(event) }
        }

        input.installTap(onBus: 0, bufferSize: 1024, format: nil, block: Self.audioTap(request))
        engine.prepare()
        try engine.start()

        monitor = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
                guard let self, let engine = self.engine else { return }
                if let revoked = self.accessFailure {
                    receive(.failure(revoked))
                    return
                }
                if !engine.isRunning {
                    receive(.failure(.interrupted))
                    return
                }
            }
        }
    }

    // The tap runs on an audio thread and must never inherit MainActor isolation.
    private nonisolated static func audioTap(_ request: SFSpeechAudioBufferRecognitionRequest) -> AVAudioNodeTapBlock {
        { buffer, _ in request.append(buffer) }
    }

    func finish() {
        guard let engine else { return }
        monitor?.cancel()
        monitor = nil
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        self.engine = nil
        request?.endAudio()
    }

    func cancel() {
        finish()
        task?.cancel()
        task = nil
        request = nil
        recognizer = nil
    }
}
