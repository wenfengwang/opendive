import Foundation

/// Names of the events in a session record.
public enum SessionEventKind {
    public static let sessionStarted = "session.started"
    public static let sessionReady = "session.ready"
    public static let sessionEnded = "session.ended"
    public static let serverEvent = "server.event"
    public static let clientMessage = "client.message"
    public static let userSpeechStarted = "user.speech.started"
    public static let userSpeechEnded = "user.speech.ended"
    public static let userTranscript = "user.transcript"
    public static let assistantReply = "assistant.reply"
    public static let actionFinished = "action.finished"
    public static let takeoverBegan = "takeover.began"
    public static let takeoverEnded = "takeover.ended"
    public static let voiceAudible = "voice.audible"
    public static let mediaStats = "media.stats"
    public static let healthNoResponse = "health.no_response"
    public static let healthNoVideo = "health.no_video"
    public static let sessionReconnecting = "session.reconnecting"
    public static let sessionReconnected = "session.reconnected"
    public static let serviceError = "service.error"
    public static let notice = "notice"
}

/// One line of a session's event timeline. `meta` holds timings, states and codes and is always
/// recorded; `content` holds what was said, shown or sent and is left out when recording is off.
public struct SessionEvent: Equatable, Sendable {
    public let seq: Int
    public let ms: Int
    public let time: String
    public let kind: String
    public let meta: [String: LiveJSON]
    public let content: [String: LiveJSON]?

    private static let reserved: Set<String> = ["seq", "ms", "time", "kind", "content"]

    public init(seq: Int, ms: Int, time: String, kind: String, meta: [String: LiveJSON] = [:], content: [String: LiveJSON]? = nil) {
        self.seq = seq
        self.ms = ms
        self.time = time
        self.kind = kind
        self.meta = meta.filter { !Self.reserved.contains($0.key) }
        self.content = content.flatMap { $0.isEmpty ? nil : $0 }
    }

    public func jsonLine() throws -> Data {
        var object = meta
        object["seq"] = .number(Double(seq))
        object["ms"] = .number(Double(ms))
        object["time"] = .string(time)
        object["kind"] = .string(kind)
        if let content { object["content"] = .object(content) }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return try encoder.encode(LiveJSON.object(object))
    }

    public init(jsonLine data: Data) throws {
        guard case .object(var object) = try JSONDecoder().decode(LiveJSON.self, from: data),
              let kind = object["kind"]?.stringValue else {
            throw CocoaError(.fileReadCorruptFile)
        }
        let seq = object["seq"]?.doubleValue.map(Int.init) ?? 0
        let ms = object["ms"]?.doubleValue.map(Int.init) ?? 0
        let time = object["time"]?.stringValue ?? ""
        let content = object["content"]?.objectValue
        for key in Self.reserved { object[key] = nil }
        self.init(seq: seq, ms: ms, time: time, kind: kind, meta: object, content: content)
    }
}
