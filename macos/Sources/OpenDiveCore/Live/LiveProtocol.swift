import Foundation

public enum LiveJSON: Equatable, Sendable, Codable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([LiveJSON])
    case object([String: LiveJSON])

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([LiveJSON].self) {
            self = .array(value)
        } else if let value = try? container.decode([String: LiveJSON].self) {
            self = .object(value)
        } else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported JSON value")
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .null: try container.encodeNil()
        case .bool(let value): try container.encode(value)
        case .number(let value):
            if value.rounded() == value, abs(value) < 1e15 { try container.encode(Int64(value)) } else { try container.encode(value) }
        case .string(let value): try container.encode(value)
        case .array(let value): try container.encode(value)
        case .object(let value): try container.encode(value)
        }
    }

    public var stringValue: String? {
        if case .string(let value) = self { return value }
        return nil
    }

    public var boolValue: Bool? {
        if case .bool(let value) = self { return value }
        return nil
    }

    public var doubleValue: Double? {
        if case .number(let value) = self { return value }
        return nil
    }

    public var int64Value: Int64? {
        guard let value = doubleValue, value.isFinite, value >= Double(Int64.min), value <= Double(Int64.max) else {
            return nil
        }
        return Int64(value)
    }

    public var arrayValue: [LiveJSON]? {
        if case .array(let value) = self { return value }
        return nil
    }

    public var objectValue: [String: LiveJSON]? {
        if case .object(let value) = self { return value }
        return nil
    }
}

public struct LiveSessionCreated: Equatable, Sendable {
    public let sessionID: String
    public let computer: [String: LiveJSON]
    public let tools: [LiveJSON]
    public let raw: [String: LiveJSON]
}

public struct LiveServiceError: Equatable, Sendable {
    public let message: String
    public let type: String?
    public let code: String?
    public let param: String?
    /// Set when the error is about a message this client sent.
    public let clientEventID: String?

    public init(message: String, type: String? = nil, code: String? = nil, param: String? = nil, clientEventID: String? = nil) {
        self.message = message
        self.type = type
        self.code = code
        self.param = param
        self.clientEventID = clientEventID
    }

    /// Errors about one client message, and the pending-results limit, leave the session usable.
    public var endsSession: Bool {
        clientEventID == nil && code != "limit_exceeded"
    }
}

public struct LiveCommand: Equatable, Sendable {
    public let type: String
    public let fields: [String: LiveJSON]

    public var text: String? { fields["text"]?.stringValue }
    public var body: String? { fields["body"]?.stringValue }
    public var kind: String? { fields["kind"]?.stringValue }
    public var at: [Double]? { fields["at"]?.arrayValue?.compactMap(\.doubleValue) }
    public var from: [Double]? { fields["from"]?.arrayValue?.compactMap(\.doubleValue) }
    public var to: [Double]? { fields["to"]?.arrayValue?.compactMap(\.doubleValue) }
    public var center: [Double]? { fields["center"]?.arrayValue?.compactMap(\.doubleValue) }
}

public struct LiveCommandUpdate: Equatable, Sendable {
    public enum Operation: Equatable, Sendable {
        case begin
        case delta
        case ready
        case cancelled
        case other(String)
    }

    public let operation: Operation
    public let commandID: String?
    public let inputVideoCaptureNTPMilliseconds: Int64?
    public let command: LiveCommand?
    public let beginsTyping: Bool?
    public let append: String?
    public let preview: LiveJSON?
    public let inkPreview: LiveJSON?
    public let points: LiveJSON?
    public let raw: [String: LiveJSON]

    public init(operation: Operation, commandID: String?, command: LiveCommand?) {
        self.operation = operation
        self.commandID = commandID
        self.inputVideoCaptureNTPMilliseconds = nil
        self.command = command
        self.beginsTyping = nil
        self.append = nil
        self.preview = nil
        self.inkPreview = nil
        self.points = nil
        self.raw = [:]
    }
}

/// A `computer.label.updated` event: new text or style for the drawn label with `label_id`.
/// Fields may sit on the event or in a `label` object; absent ones leave the label unchanged.
public struct LiveLabelUpdate: Equatable, Sendable {
    public let labelID: String?
    public let text: String?
    public let at: LivePicturePoint?
    public let color: LiveDrawColor?
    public let textStyle: LiveTextStyle?
    public let raw: [String: LiveJSON]

    public init(raw: [String: LiveJSON]) {
        let label = raw["label"]?.objectValue ?? [:]
        func field(_ names: String...) -> LiveJSON? {
            names.lazy.compactMap { raw[$0] ?? label[$0] }.first
        }
        labelID = field("label_id", "labelID", "labelId")?.stringValue ?? label["id"]?.stringValue
        let text = (field("text", "body")?.stringValue ?? raw["label"]?.stringValue)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.text = text?.isEmpty == false ? text : nil
        at = LivePicturePoint.parse(field("at"))
        let style = field("style")?.objectValue ?? [:]
        color = LiveDrawColor.parse(style["color"]?.stringValue)
        textStyle = LiveTextStyle.parse(style["text_style"]?.stringValue)
        self.raw = raw
    }
}

public enum LiveServerEvent: Equatable, Sendable {
    case sessionCreated(LiveSessionCreated)
    case commands([LiveCommandUpdate])
    case labelUpdated(LiveLabelUpdate)
    case safetyStarted(checkID: String?, raw: [String: LiveJSON])
    case safetyFinished(checkID: String?, outcome: String?, explanation: String?, raw: [String: LiveJSON])
    case accepted([String: LiveJSON])
    case serviceError(LiveServiceError)
    case closed(reason: String?, raw: [String: LiveJSON])
    case unknown(type: String, raw: [String: LiveJSON])

    public static func decode(_ data: Data) throws -> LiveServerEvent {
        let value = try JSONDecoder().decode(LiveJSON.self, from: data)
        guard case .object(let raw) = value, let type = raw["type"]?.stringValue else {
            throw DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "Missing event type"))
        }
        switch type {
        case "session.created":
            guard let session = raw["session"]?.objectValue, let sessionID = session["id"]?.stringValue else {
                throw DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "Missing session"))
            }
            let computer = session["computer"]?.objectValue ?? [:]
            let tools = session["tools"]?.arrayValue ?? []
            return .sessionCreated(LiveSessionCreated(sessionID: sessionID, computer: computer, tools: tools, raw: raw))

        case "computer.commands":
            let updates = parseCommandUpdates(raw)
            return .commands(updates)

        case "computer.label.updated":
            return .labelUpdated(LiveLabelUpdate(raw: raw))

        case "computer.safety.started":
            return .safetyStarted(checkID: raw["check_id"]?.stringValue ?? raw["checkID"]?.stringValue, raw: raw)

        case "computer.safety.finished":
            return .safetyFinished(
                checkID: raw["check_id"]?.stringValue ?? raw["checkID"]?.stringValue,
                outcome: raw["outcome"]?.stringValue,
                explanation: raw["explanation"]?.stringValue,
                raw: raw
            )

        case "accepted", "input.accepted":
            return .accepted(raw)

        case "error":
            return .serviceError(parseError(raw))

        case "closed":
            return .closed(reason: raw["reason"]?.stringValue, raw: raw)

        default:
            return .unknown(type: type, raw: raw)
        }
    }

    private static func parseCommandUpdates(_ raw: [String: LiveJSON]) -> [LiveCommandUpdate] {
        let updates = raw["updates"]?.arrayValue ?? []
        return updates.compactMap { value in
            guard case .object(let update) = value else { return nil }
            let opString = update["op"]?.stringValue ?? "ready"
            let operation: LiveCommandUpdate.Operation
            switch opString {
            case "begin": operation = .begin
            case "delta": operation = .delta
            case "ready": operation = .ready
            case "cancelled": operation = .cancelled
            default: operation = .other(opString)
            }
            let commandID = update["command_id"]?.stringValue ?? update["commandID"]?.stringValue ?? update["id"]?.stringValue
            var command: LiveCommand?
            if case .object(let fields)? = update["command"] {
                if let type = fields["type"]?.stringValue {
                    command = LiveCommand(type: type, fields: fields)
                }
            }
            let ntp = update["input_video_capture_ntp_ms"]?.int64Value
            return LiveCommandUpdate(
                operation: operation,
                commandID: commandID,
                inputVideoCaptureNTPMilliseconds: ntp,
                command: command,
                beginsTyping: update["begins_typing"]?.boolValue ?? update["beginsTyping"]?.boolValue,
                append: update["append"]?.stringValue,
                preview: update["preview"],
                inkPreview: update["ink_preview"] ?? update["inkPreview"],
                points: update["points"],
                raw: update
            )
        }
    }

    private static func parseError(_ raw: [String: LiveJSON]) -> LiveServiceError {
        let error = raw["error"]?.objectValue ?? [:]
        let message = error["message"]?.stringValue
            ?? raw["message"]?.stringValue
            ?? "The live session reported an error."
        return LiveServiceError(
            message: message,
            type: error["type"]?.stringValue ?? raw["type"]?.stringValue,
            code: error["code"]?.stringValue ?? raw["code"]?.stringValue,
            param: error["param"]?.stringValue ?? raw["param"]?.stringValue,
            clientEventID: error["client_event_id"]?.stringValue ?? raw["client_event_id"]?.stringValue
        )
    }
}

extension LiveCommandUpdate {
    init(
        operation: Operation,
        commandID: String?,
        inputVideoCaptureNTPMilliseconds: Int64?,
        command: LiveCommand?,
        beginsTyping: Bool?,
        append: String?,
        preview: LiveJSON?,
        inkPreview: LiveJSON?,
        points: LiveJSON?,
        raw: [String: LiveJSON]
    ) {
        self.operation = operation
        self.commandID = commandID
        self.inputVideoCaptureNTPMilliseconds = inputVideoCaptureNTPMilliseconds
        self.command = command
        self.beginsTyping = beginsTyping
        self.append = append
        self.preview = preview
        self.inkPreview = inkPreview
        self.points = points
        self.raw = raw
    }
}

public enum LiveClientMessage: Equatable, Sendable {
    case audioClear
    case textAppend(String)
    case commandResults([LiveCommandResult])

    /// The service rejects any client message without a unique `event_id`.
    public func encoded(eventID: String) throws -> Data {
        var object: [String: Any] = ["event_id": eventID]
        switch self {
        case .audioClear:
            object["type"] = "audio_clear"
        case .textAppend(let text):
            object["type"] = "input.text.append"
            object["text"] = text
        case .commandResults(let results):
            object["type"] = "computer.command.results"
            object["results"] = results.map(\.jsonObject)
        }
        return try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys, .withoutEscapingSlashes])
    }

    public static func makeEventID() -> String {
        "evt_" + UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "")
    }
}

public enum LiveProtocolError: Error, LocalizedError, Equatable, Sendable {
    case contextTooLarge(Int)
    case offerTooLarge(Int)

    public var errorDescription: String? {
        switch self {
        case .contextTooLarge(let bytes):
            "Session instructions are too large (\(bytes) bytes)."
        case .offerTooLarge(let bytes):
            "The WebRTC offer is too large (\(bytes) bytes)."
        }
    }
}

public struct LiveSessionRequest: Equatable, Sendable {
    public static let maximumContextBytes = 32_768
    public static let maximumOfferBytes = 10 * 1024 * 1024
    public static let dataChannelID: UInt16 = 0

    public var offerSDP: String
    public var context: String?

    public init(offerSDP: String, context: String? = nil) {
        self.offerSDP = offerSDP
        self.context = context
    }

    public func encoded() throws -> Data {
        let offerBytes = offerSDP.utf8.count
        guard offerBytes <= Self.maximumOfferBytes else { throw LiveProtocolError.offerTooLarge(offerBytes) }
        let contextBytes = context?.utf8.count ?? 0
        guard contextBytes <= Self.maximumContextBytes else { throw LiveProtocolError.contextTooLarge(contextBytes) }
        var session: [String: Any] = [
            "type": "skydive",
            "computer": [
                "platform": "macos",
                "timing": ["client_action_freshness": true],
            ],
        ]
        if let context, !context.isEmpty { session["context"] = context }
        let body: [String: Any] = [
            "transport": [
                "type": "webrtc",
                "sdp": offerSDP,
                "dcid": Int(Self.dataChannelID),
            ],
            "session": session,
        ]
        return try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys, .withoutEscapingSlashes])
    }
}
