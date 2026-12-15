import AVFoundation
import Foundation
import OpenDiveCore
import os

final class OpenAIVoiceCredentials: @unchecked Sendable {
    private let auth: ChatGPTAuth

    init(auth: ChatGPTAuth) {
        self.auth = auth
    }

    func token(preferences: OpenAIVoicePreferences) async throws -> String {
        let key = preferences.apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        if !key.isEmpty { return key }
        return try await auth.accessToken()
    }
}

/// Speaks assistant text with OpenAI Realtime voice, playing through the same audio engine as
/// the microphone so voice processing cancels the assistant's own speech and barge-in stays fast.
final class OpenAIVoice: SpeechVoice, @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "openai-voice")
    private static let sampleRate = 24_000.0

    var onStartedSpeaking: (@Sendable (TimeInterval) -> Void)? {
        get { handlers.withLock { $0.started } }
        set { handlers.withLock { $0.started = newValue } }
    }

    var onFinishedSpeaking: (@Sendable () -> Void)? {
        get { handlers.withLock { $0.finished } }
        set { handlers.withLock { $0.finished = newValue } }
    }

    var isSpeaking: Bool { state.withLock { $0.speaking } }
    var lastPlaybackEnd: TimeInterval? { state.withLock { $0.playbackEnded } }

    private struct Handlers {
        var started: (@Sendable (TimeInterval) -> Void)?
        var finished: (@Sendable () -> Void)?
    }

    private struct State {
        var gate = PlaybackGate()
        var generation: Int { gate.generation }
        var pending: [String] = []
        var synthesizing = false
        var speaking = false
        var audible = false
        var playbackEnded: TimeInterval?
        var queueEnd: TimeInterval = 0
    }

    private struct NetworkState {
        var task: Task<Void, Never>?
        var connection: Connection?
        var connecting: Task<Connection, Error>?
        var connectingID = 0
        var closed = true
    }

    /// A Realtime socket that already finished `session.created` and `session.updated`.
    private final class Connection: @unchecked Sendable {
        let socket: URLSessionWebSocketTask
        let session: URLSession
        let preferences: OpenAIVoicePreferences
        var uses = 0

        init(socket: URLSessionWebSocketTask, session: URLSession, preferences: OpenAIVoicePreferences) {
            self.socket = socket
            self.session = session
            self.preferences = preferences
        }

        func close() {
            socket.cancel(with: .goingAway, reason: nil)
            session.invalidateAndCancel()
        }
    }

    private let host: AudioEngineHost
    private let playback: PlaybackReference
    private let credentials: OpenAIVoiceCredentials
    private let state = OSAllocatedUnfairLock(initialState: State())
    private let handlers = OSAllocatedUnfairLock(initialState: Handlers())
    private let queue = DispatchQueue(label: "ai.opendive.openai-voice", qos: .userInteractive)
    private let networkLock = NSLock()
    private var network = NetworkState()

    init(host: AudioEngineHost, playback: PlaybackReference, credentials: OpenAIVoiceCredentials) {
        self.host = host
        self.playback = playback
        self.credentials = credentials
    }

    // MARK: - SpeechVoice

    func warmUp() {
        networkLock.withLock { network.closed = false }
        prewarm(reason: "session start")
    }

    func speak(_ sentence: String) {
        let text = sentence.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let start: Int? = state.withLock { s in
            guard !s.speaking || !s.gate.isHeld else { return nil }
            s.pending.append(text)
            if !s.speaking {
                s.speaking = true
                s.audible = false
                s.playbackEnded = nil
                s.queueEnd = 0
            }
            guard !s.synthesizing else { return nil }
            s.synthesizing = true
            return s.generation
        }
        if let start { queue.async { self.synthesizeNext(generation: start) } }
    }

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
        closeConnection()
    }

    func stopSpeaking() {
        let wasSpeaking = state.withLock { s -> Bool in
            s.gate.stop()
            s.pending.removeAll()
            s.synthesizing = false
            s.audible = false
            s.playbackEnded = nil
            s.queueEnd = 0
            defer { s.speaking = false }
            return s.speaking
        }
        host.mutePlayer()
        playback.cancel(after: ProcessInfo.processInfo.systemUptime)
        if cancelNetwork() { prewarm(reason: "after interruption") }
        queue.async { self.host.stopPlayer() }
        if wasSpeaking {
            Self.log.debug("Stopped speaking")
            queue.async { self.onFinishedSpeaking?() }
        }
    }

    func engineStateChanged(_ state: AudioEngineHost.State) {
        guard state != .running else { return }
        stopSpeaking()
    }

    // MARK: - Synthesis

    private func synthesizeNext(generation: Int) {
        let next: String? = state.withLock { s in
            guard s.generation == generation else { return nil }
            guard !s.pending.isEmpty else {
                s.synthesizing = false
                return nil
            }
            return s.pending.removeFirst()
        }
        guard let text = next else {
            finishIfIdle(generation: generation)
            return
        }
        let task = Task { [weak self] in
            guard let self else { return }
            await self.runTTS(text: text, generation: generation)
        }
        setNetworkTask(task)
    }

    private func runTTS(text: String, generation: Int) async {
        let startedAt = ProcessInfo.processInfo.systemUptime
        let preferences = OpenAIVoicePreferences.load()
        var failed = false
        var attempt = 0
        while true {
            attempt += 1
            var connection: Connection?
            var receivedAudio = false
            do {
                try Task.checkCancellation()
                guard state.withLock({ $0.generation == generation }) else { break }
                let ready = try await self.connection(preferences: preferences)
                connection = ready
                ready.uses += 1
                let requestAt = ProcessInfo.processInfo.systemUptime
                Self.log.info("OpenAI TTS request: \(ready.uses == 1 ? "fresh" : "reused", privacy: .public) connection (use \(ready.uses)), waited \(Self.ms(requestAt - startedAt)) ms for it, \(text.count) chars")

                let prompt = """
                    Read the following text aloud exactly as written. Do not answer, comment, or add anything.

                    <speak>
                    \(text)
                    </speak>
                    """
                let create: [String: Any] = [
                    "type": "response.create",
                    "response": [
                        "conversation": "none",
                        "output_modalities": ["audio"],
                        "instructions": prompt,
                        "input": [],
                    ],
                ]
                try await send(create, on: ready.socket)

                var residual: UInt8 = 0
                var hasResidual = false
                var bytesReceived = 0
                var finished = false
                while !finished {
                    try Task.checkCancellation()
                    guard state.withLock({ $0.generation == generation }) else { break }
                    let event = try await receiveEvent(from: ready.socket)
                    switch event["type"] as? String {
                    case "response.output_audio.delta":
                        guard let delta = event["delta"] as? String,
                              let data = Data(base64Encoded: delta), !data.isEmpty else { continue }
                        var bytes = data
                        if hasResidual {
                            bytes.insert(residual, at: 0)
                            hasResidual = false
                        }
                        if bytes.count % 2 == 1 {
                            residual = bytes.removeLast()
                            hasResidual = true
                        }
                        bytesReceived += bytes.count
                        guard !bytes.isEmpty, let buffer = Self.pcmBuffer(from: bytes) else { continue }
                        if !receivedAudio {
                            receivedAudio = true
                            let now = ProcessInfo.processInfo.systemUptime
                            Self.log.info("OpenAI TTS first audio: \(Self.ms(now - requestAt)) ms after request, \(Self.ms(now - startedAt)) ms after speak")
                        }
                        play(buffer, generation: generation)
                    case "response.done":
                        finished = true
                    case "error":
                        throw Self.error(from: event)
                    default:
                        break
                    }
                }
                if !finished {
                    // Cut off mid-response: the socket may still carry its events.
                    dropConnection(ready)
                }
                Self.log.info("OpenAI TTS finished: \(bytesReceived) bytes in \(Self.ms(ProcessInfo.processInfo.systemUptime - startedAt)) ms")
                break
            } catch is CancellationError {
                if let connection { dropConnection(connection) }
                break
            } catch {
                if let connection { dropConnection(connection) }
                let current = state.withLock { $0.generation == generation }
                if current, attempt == 1, !receivedAudio, connection.map({ $0.uses > 1 }) == true {
                    Self.log.info("OpenAI TTS reused connection failed (\(error.localizedDescription, privacy: .public)); retrying on a fresh one")
                    continue
                }
                failed = true
                if current {
                    Self.log.error("OpenAI TTS failed: \(error.localizedDescription, privacy: .public)")
                }
                break
            }
        }
        networkLock.withLock { network.task = nil }
        let didFail = failed
        queue.async { [weak self] in
            self?.itemFinished(generation: generation, failed: didFail)
        }
    }

    private func play(_ buffer: AVAudioPCMBuffer, generation: Int) {
        guard buffer.frameLength > 0 else { return }
        let now = ProcessInfo.processInfo.systemUptime
        let latency = host.outputLatency
        let duration = Double(buffer.frameLength) / buffer.format.sampleRate
        let timing: (first: Bool, heardAt: TimeInterval)? = state.withLock { s in
            guard s.generation == generation, !s.gate.isHeld else { return nil }
            let heardAt = max(now + latency, s.queueEnd)
            s.queueEnd = heardAt + duration
            defer { s.audible = true }
            return (!s.audible, heardAt)
        }
        guard let (first, heardAt) = timing else { return }
        let scheduled = host.schedule(buffer, reserve: { [state] in state.withLock { $0.gate.schedule(generation) } }) { [weak self] in
            self?.played(generation: generation)
        }
        guard scheduled else {
            Self.log.error("Audio engine is not running; dropping OpenAI speech")
            stopSpeaking()
            return
        }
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

    private func itemFinished(generation: Int, failed: Bool) {
        let shouldContinue: Bool = state.withLock { s in
            guard s.generation == generation else { return false }
            if failed { s.pending.removeAll() }
            if s.pending.isEmpty {
                s.synthesizing = false
                return false
            }
            return true
        }
        if shouldContinue {
            queue.async { self.synthesizeNext(generation: generation) }
        } else {
            finishIfIdle(generation: generation)
        }
    }

    private func finishIfIdle(generation: Int) {
        let finished = state.withLock { s -> Bool in
            guard s.generation == generation, s.speaking, !s.synthesizing,
                  !s.gate.isHeld, s.gate.scheduled == 0, s.pending.isEmpty else { return false }
            s.speaking = false
            s.audible = false
            s.playbackEnded = ProcessInfo.processInfo.systemUptime
            return true
        }
        if finished {
            queue.async { self.onFinishedSpeaking?() }
        }
    }

    // MARK: - Network

    private func setNetworkTask(_ task: Task<Void, Never>) {
        networkLock.withLock { network.task = task }
    }

    /// Returns the warm connection, waiting for one being opened, or opens a new one.
    private func connection(preferences: OpenAIVoicePreferences) async throws -> Connection {
        let pending: (Task<Connection, Error>, Int) = networkLock.withLock {
            if let existing = network.connection, existing.preferences == preferences,
               existing.socket.state == .running {
                return (Task { existing }, -1)
            }
            if let existing = network.connection {
                network.connection = nil
                existing.close()
            }
            if let connecting = network.connecting { return (connecting, network.connectingID) }
            network.connectingID += 1
            let id = network.connectingID
            let task = Task { [weak self] () throws -> Connection in
                guard let self else { throw CancellationError() }
                return try await self.open(preferences: preferences)
            }
            network.connecting = task
            return (task, id)
        }
        let (task, id) = pending
        do {
            let opened = try await task.value
            guard id >= 0 else { return opened }
            let kept: Bool = networkLock.withLock {
                guard network.connectingID == id else { return false }
                network.connecting = nil
                guard !network.closed, opened.preferences == preferences else { return false }
                network.connection = opened
                return true
            }
            if !kept {
                opened.close()
                throw CancellationError()
            }
            return opened
        } catch {
            if id >= 0 {
                networkLock.withLock { if network.connectingID == id { network.connecting = nil } }
            }
            throw error
        }
    }

    private func open(preferences: OpenAIVoicePreferences) async throws -> Connection {
        let startedAt = ProcessInfo.processInfo.systemUptime
        let token = try await credentials.token(preferences: preferences)
        let tokenAt = ProcessInfo.processInfo.systemUptime
        guard let url = Self.realtimeURL(model: preferences.model) else {
            throw OpenAIVoiceError.invalidConfiguration
        }
        var request = URLRequest(url: url)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("OpenDive/0.1.1 (macOS)", forHTTPHeaderField: "User-Agent")
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 45
        configuration.timeoutIntervalForResource = 24 * 60 * 60
        configuration.httpCookieStorage = nil
        configuration.urlCache = nil
        let session = URLSession(configuration: configuration)
        let socket = session.webSocketTask(with: request)
        let connection = Connection(socket: socket, session: session, preferences: preferences)
        socket.resume()
        do {
            try await waitFor("session.created", on: socket)
            let createdAt = ProcessInfo.processInfo.systemUptime
            let update: [String: Any] = [
                "type": "session.update",
                "session": [
                    "type": "realtime",
                    "output_modalities": ["audio"],
                    "audio": [
                        "output": [
                            "format": ["type": "audio/pcm", "rate": 24_000],
                            "voice": preferences.voice,
                        ],
                    ],
                    "instructions": "You are a text-to-speech voice. Read the text supplied by the user verbatim and naturally. Never answer, add, omit, or paraphrase words.",
                ],
            ]
            try await send(update, on: socket)
            try await waitFor("session.updated", on: socket)
            let readyAt = ProcessInfo.processInfo.systemUptime
            Self.log.info("OpenAI TTS connection ready in \(Self.ms(readyAt - startedAt)) ms (token \(Self.ms(tokenAt - startedAt)), connect+created \(Self.ms(createdAt - tokenAt)), updated \(Self.ms(readyAt - createdAt)))")
            return connection
        } catch {
            connection.close()
            throw error
        }
    }

    private func waitFor(_ type: String, on socket: URLSessionWebSocketTask) async throws {
        while true {
            let event = try await receiveEvent(from: socket)
            switch event["type"] as? String {
            case type: return
            case "error": throw Self.error(from: event)
            default: continue
            }
        }
    }

    private func prewarm(reason: String) {
        let preferences = OpenAIVoicePreferences.load()
        Task.detached { [weak self] in
            guard let self, !self.networkLock.withLock({ self.network.closed }) else { return }
            do {
                _ = try await self.connection(preferences: preferences)
            } catch is CancellationError {
            } catch {
                Self.log.error("OpenAI TTS prewarm (\(reason, privacy: .public)) failed: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func dropConnection(_ connection: Connection) {
        networkLock.withLock {
            if network.connection === connection { network.connection = nil }
        }
        connection.close()
    }

    /// Cancels the reply in flight. Its socket may still carry that reply's audio, so it is
    /// closed too. Returns whether a reply was cancelled.
    @discardableResult
    private func cancelNetwork() -> Bool {
        let (task, connection): (Task<Void, Never>?, Connection?) = networkLock.withLock {
            let task = network.task
            network.task = nil
            guard task != nil else { return (nil, nil) }
            let connection = network.connection
            network.connection = nil
            return (task, connection)
        }
        task?.cancel()
        connection?.close()
        return task != nil
    }

    private func closeConnection() {
        let (connection, connecting): (Connection?, Task<Connection, Error>?) = networkLock.withLock {
            network.closed = true
            network.connectingID += 1
            defer {
                network.connection = nil
                network.connecting = nil
            }
            return (network.connection, network.connecting)
        }
        connecting?.cancel()
        connection?.close()
    }

    private func send(_ object: [String: Any], on socket: URLSessionWebSocketTask) async throws {
        let data = try JSONSerialization.data(withJSONObject: object)
        guard let text = String(data: data, encoding: .utf8) else { throw OpenAIVoiceError.invalidConfiguration }
        try await socket.send(.string(text))
    }

    private func receiveEvent(from socket: URLSessionWebSocketTask) async throws -> [String: Any] {
        let message = try await socket.receive()
        let data: Data
        switch message {
        case .string(let text): data = Data(text.utf8)
        case .data(let value): data = value
        @unknown default: throw OpenAIVoiceError.invalidResponse
        }
        guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw OpenAIVoiceError.invalidResponse
        }
        return object
    }

    private static func realtimeURL(model: String) -> URL? {
        var components = URLComponents()
        components.scheme = "wss"
        components.host = "api.openai.com"
        components.path = "/v1/realtime"
        components.queryItems = [URLQueryItem(name: "model", value: model)]
        return components.url
    }

    private static func ms(_ seconds: TimeInterval) -> Int { Int((seconds * 1000).rounded()) }

    private static func error(from event: [String: Any]) -> OpenAIVoiceError {
        if let error = event["error"] as? [String: Any], let message = error["message"] as? String {
            return .server(message)
        }
        return .server("The voice service reported an error.")
    }

    private static func pcmBuffer(from data: Data) -> AVAudioPCMBuffer? {
        let frames = data.count / 2
        guard frames > 0,
              let format = AVAudioFormat(standardFormatWithSampleRate: sampleRate, channels: 1),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)) else {
            return nil
        }
        buffer.frameLength = AVAudioFrameCount(frames)
        guard let channel = buffer.floatChannelData?[0] else { return nil }
        data.withUnsafeBytes { raw in
            let samples = raw.bindMemory(to: Int16.self)
            for index in 0..<frames {
                channel[index] = Float(Int16(littleEndian: samples[index])) / 32_768
            }
        }
        return buffer
    }
}

enum OpenAIVoiceError: LocalizedError, Sendable {
    case invalidConfiguration
    case invalidResponse
    case server(String)

    var errorDescription: String? {
        switch self {
        case .invalidConfiguration: "OpenAI voice is not configured correctly."
        case .invalidResponse: "OpenAI voice returned an unreadable response."
        case .server(let message): "OpenAI voice: \(message)"
        }
    }
}
