import Foundation

/// Saves what the user said in a session record: each utterance as `audio/u<number>.wav` and, once
/// it comes back, its transcript as a `user.transcript` event. Nothing is saved or sent when the
/// record keeps no content.
public final class SessionSpeechRecorder: @unchecked Sendable {
    public typealias Transcribe = @Sendable (Data) async throws -> String

    private let recorder: SessionRecorder
    private let transcribe: Transcribe
    private let lock = NSLock()
    private var tasks: [Task<Void, Never>] = []

    public init(recorder: SessionRecorder, transcribe: @escaping Transcribe) {
        self.recorder = recorder
        self.transcribe = transcribe
    }

    public func add(_ utterance: Utterance, number: Int) {
        let wav = utterance.wav
        guard let audio = recorder.writeMedia(wav, folder: "audio", name: "u\(number).wav") else { return }
        let meta: [String: LiveJSON] = [
            "utterance": .number(Double(number)),
            "audio": .string(audio),
            "duration_ms": .number((utterance.duration * 1000).rounded()),
        ]
        let recorder = recorder
        let transcribe = transcribe
        let task = Task.detached(priority: .utility) {
            let started = ContinuousClock.now
            var meta = meta
            do {
                let text = try await transcribe(wav)
                let elapsed = started.duration(to: .now).components
                meta["transcribe_ms"] = .number((Double(elapsed.seconds) * 1000 + Double(elapsed.attoseconds) / 1e15).rounded())
                recorder.record(SessionEventKind.userTranscript, meta, content: ["text": .string(text)])
            } catch {
                meta["error"] = .string(Self.describe(error))
                recorder.record(SessionEventKind.userTranscript, meta)
            }
        }
        lock.withLock { tasks.append(task) }
    }

    /// Waits for transcripts still on their way, cancelling any that take longer than `timeout`.
    public func drain(timeout: Duration) async {
        let pending = lock.withLock { tasks }
        guard !pending.isEmpty else { return }
        await withTaskGroup(of: Bool.self) { group in
            group.addTask {
                for task in pending { await task.value }
                return true
            }
            group.addTask {
                try? await Task.sleep(for: timeout)
                return false
            }
            if await group.next() == false {
                pending.forEach { $0.cancel() }
            }
            group.cancelAll()
        }
    }

    private static func describe(_ error: Error) -> String {
        if error is CancellationError || (error as? URLError)?.code == .cancelled { return "cancelled" }
        return error.localizedDescription
    }
}
