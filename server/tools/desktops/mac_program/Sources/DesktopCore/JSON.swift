import Foundation

/// One line of the conversation with `desktop.py`.
public enum JSON: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case integer(Int)
    case number(Double)
    case text(String)
    case list([JSON])
    case object([String: JSON])

    public init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        if value.decodeNil() {
            self = .null
        } else if let found = try? value.decode(Bool.self) {
            self = .bool(found)
        } else if let found = try? value.decode(Int.self) {
            self = .integer(found)
        } else if let found = try? value.decode(Double.self) {
            self = .number(found)
        } else if let found = try? value.decode(String.self) {
            self = .text(found)
        } else if let found = try? value.decode([JSON].self) {
            self = .list(found)
        } else {
            self = .object(try value.decode([String: JSON].self))
        }
    }

    public func encode(to encoder: Encoder) throws {
        var value = encoder.singleValueContainer()
        switch self {
        case .null: try value.encodeNil()
        case .bool(let found): try value.encode(found)
        case .integer(let found): try value.encode(found)
        case .number(let found): try value.encode(found)
        case .text(let found): try value.encode(found)
        case .list(let found): try value.encode(found)
        case .object(let found): try value.encode(found)
        }
    }

    public init?(line: Data) {
        guard let found = try? JSONDecoder().decode(JSON.self, from: line) else { return nil }
        self = found
    }

    public var line: Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        // Everything that can be in here can be written.
        return try! encoder.encode(self) + Data([0x0A])
    }

    public subscript(_ key: String) -> JSON? {
        if case .object(let found) = self { return found[key] }
        return nil
    }

    public var number: Double? {
        switch self {
        case .integer(let found): return Double(found)
        case .number(let found): return found
        default: return nil
        }
    }

    public var integer: Int? {
        if case .integer(let found) = self { return found }
        return nil
    }

    public var text: String? {
        if case .text(let found) = self { return found }
        return nil
    }

    public var list: [JSON]? {
        if case .list(let found) = self { return found }
        return nil
    }

    public var isTrue: Bool { self == .bool(true) }
}
