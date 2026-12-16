import Foundation
import Testing
@testable import OpenDiveCore

private final class RequestLog: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: [ChatGPTHTTPRequest] = []

    var requests: [ChatGPTHTTPRequest] { lock.withLock { stored } }

    func append(_ request: ChatGPTHTTPRequest) {
        lock.withLock { stored.append(request) }
    }
}

private struct FakeTransport: ChatGPTHTTPTransport {
    let response: ChatGPTHTTPResponse
    let log: RequestLog

    func send(_ request: ChatGPTHTTPRequest) async throws -> ChatGPTHTTPResponse {
        log.append(request)
        return response
    }
}

@Suite("Speech transcriber")
struct SpeechTranscriberTests {
    private func transcriber(status: Int, body: String, log: RequestLog = RequestLog()) -> SpeechTranscriber {
        SpeechTranscriber(
            transport: FakeTransport(response: ChatGPTHTTPResponse(status: status, body: Data(body.utf8)), log: log),
            token: { "token-1" }
        )
    }

    @Test func sendsTheAudioToTheTranscriptionModel() async throws {
        let log = RequestLog()
        let text = try await transcriber(status: 200, body: #"{"text":" 打开 2048 "}"#, log: log)
            .transcribe(wav: Data("RIFF-audio".utf8))
        #expect(text == "打开 2048")

        let request = try #require(log.requests.first)
        #expect(request.method == "POST")
        #expect(request.url.absoluteString == "https://api.openai.com/v1/audio/transcriptions")
        #expect(request.headers["Authorization"] == "Bearer token-1")
        let contentType = try #require(request.headers["Content-Type"])
        let prefix = "multipart/form-data; boundary="
        #expect(contentType.hasPrefix(prefix))
        let boundary = String(contentType.dropFirst(prefix.count))
        #expect(!boundary.isEmpty)
        let body = String(decoding: try #require(request.body), as: UTF8.self)
        #expect(body.hasPrefix("--\(boundary)\r\n"))
        #expect(body.contains("Content-Disposition: form-data; name=\"model\"\r\n\r\ngpt-4o-transcribe\r\n"))
        #expect(body.contains("Content-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\nRIFF-audio\r\n"))
        #expect(body.hasSuffix("--\(boundary)--\r\n"))
    }

    @Test func reportsWhatTheServiceSaid() async {
        let failing = transcriber(status: 401, body: #"{"error":{"message":"Invalid token.","type":"invalid_request_error"}}"#)
        await #expect(throws: SpeechTranscriptionError(status: 401, message: "Invalid token.")) {
            try await failing.transcribe(wav: Data([1, 2, 3]))
        }
        let error = SpeechTranscriptionError(status: 401, message: "Invalid token.")
        #expect(error.localizedDescription == "Transcription failed (401): Invalid token.")
    }

    @Test func unreadableResponsesAreErrors() async {
        let garbled = transcriber(status: 200, body: "<html>")
        await #expect(throws: SpeechTranscriptionError.self) {
            try await garbled.transcribe(wav: Data([1, 2, 3]))
        }
    }
}

@Suite("Session speech")
struct SessionSpeechTests {
    private func makeRecorder(recordsContent: Bool = true) throws -> SessionRecorder {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("opendive-speech-\(UUID().uuidString)")
        let metadata = SessionMetadata(appVersion: "test", osVersion: "27", startedAt: Date(), recordsContent: recordsContent)
        return try SessionRecorder(root: root, metadata: metadata)
    }

    private func transcripts(_ recorder: SessionRecorder) throws -> [SessionEvent] {
        try SessionArchive(directory: recorder.directory).events.filter { $0.kind == SessionEventKind.userTranscript }
    }

    private let oneSecond = Utterance(pcm16: Data(repeating: 1, count: 32_000))

    @Test func savesEachUtteranceAndItsTranscript() async throws {
        let recorder = try makeRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.directory.deletingLastPathComponent()) }
        let expected = oneSecond.wav
        let speech = SessionSpeechRecorder(recorder: recorder) { wav in
            #expect(wav == expected)
            return "打开 2048"
        }
        speech.add(oneSecond, number: 3)
        await speech.drain(timeout: .seconds(5))

        let events = try transcripts(recorder)
        #expect(events.count == 1)
        #expect(events.first?.meta["utterance"] == .number(3))
        #expect(events.first?.meta["audio"] == .string("audio/u3.wav"))
        #expect(events.first?.meta["duration_ms"] == .number(1000))
        #expect(events.first?.meta["transcribe_ms"]?.doubleValue != nil)
        #expect(events.first?.content?["text"] == .string("打开 2048"))
        let saved = try Data(contentsOf: recorder.directory.appendingPathComponent("audio/u3.wav"))
        #expect(saved == expected)
    }

    @Test func recordsWhyATranscriptIsMissing() async throws {
        let recorder = try makeRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.directory.deletingLastPathComponent()) }
        let speech = SessionSpeechRecorder(recorder: recorder) { _ in
            throw SpeechTranscriptionError(status: 401, message: "Invalid token.")
        }
        speech.add(oneSecond, number: 1)
        await speech.drain(timeout: .seconds(5))

        let events = try transcripts(recorder)
        #expect(events.first?.meta["error"] == .string("Transcription failed (401): Invalid token."))
        #expect(events.first?.meta["audio"] == .string("audio/u1.wav"))
        #expect(events.first?.content == nil)
    }

    @Test func savesAndSendsNothingWhenContentIsOff() async throws {
        let recorder = try makeRecorder(recordsContent: false)
        defer { try? FileManager.default.removeItem(at: recorder.directory.deletingLastPathComponent()) }
        let log = RequestLog()
        let speech = SessionSpeechRecorder(recorder: recorder) { _ in
            log.append(ChatGPTHTTPRequest(method: "POST", url: URL(string: "https://example.com")!))
            return "secret"
        }
        speech.add(oneSecond, number: 1)
        await speech.drain(timeout: .seconds(5))

        #expect(log.requests.isEmpty)
        #expect(try transcripts(recorder).isEmpty)
        #expect(!FileManager.default.fileExists(atPath: recorder.directory.appendingPathComponent("audio").path))
    }

    @Test func drainingStopsWaitingAtTheTimeout() async throws {
        let recorder = try makeRecorder()
        defer { try? FileManager.default.removeItem(at: recorder.directory.deletingLastPathComponent()) }
        let speech = SessionSpeechRecorder(recorder: recorder) { _ in
            try await Task.sleep(for: .seconds(30))
            return "late"
        }
        speech.add(oneSecond, number: 1)
        let started = ContinuousClock.now
        await speech.drain(timeout: .milliseconds(100))
        #expect(started.duration(to: .now) < .seconds(5))
        #expect(try transcripts(recorder).first?.meta["error"] == .string("cancelled"))
    }
}
