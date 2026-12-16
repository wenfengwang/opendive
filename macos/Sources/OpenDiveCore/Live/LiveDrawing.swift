import CoreGraphics
import Foundation

/// A position in the captured video frame, in pixels.
public struct LivePicturePoint: Equatable, Sendable {
    public var x: Double
    public var y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }

    static func parse(_ value: LiveJSON?) -> LivePicturePoint? {
        guard let values = value?.arrayValue?.compactMap(\.doubleValue), values.count >= 2,
              values[0].isFinite, values[1].isFinite else { return nil }
        return LivePicturePoint(x: values[0], y: values[1])
    }
}

public enum LiveDrawColor: Equatable, Sendable {
    case primary
    case secondary
    case named(String)
    case rgba(red: Double, green: Double, blue: Double, alpha: Double)

    public static let names: Set<String> = [
        "red", "orange", "yellow", "green", "mint", "teal", "cyan", "blue",
        "indigo", "purple", "pink", "brown", "gray", "black", "white",
    ]

    public static func parse(_ value: String?) -> LiveDrawColor? {
        guard let raw = value?.trimmingCharacters(in: .whitespaces).lowercased(), !raw.isEmpty else { return nil }
        switch raw {
        case "primary", "label", "default": return .primary
        case "secondary": return .secondary
        case "grey": return .named("gray")
        default: break
        }
        if names.contains(raw) { return .named(raw) }
        guard raw.hasPrefix("#") else { return nil }
        let hex = raw.dropFirst()
        guard hex.count == 6 || hex.count == 8, let value = UInt64(hex, radix: 16) else { return nil }
        let channels = hex.count == 8 ? value : (value << 8) | 0xFF
        func channel(_ shift: UInt64) -> Double { Double((channels >> shift) & 0xFF) / 255 }
        return .rgba(red: channel(24), green: channel(16), blue: channel(8), alpha: channel(0))
    }
}

public enum LiveTextStyle: String, CaseIterable, Sendable {
    case largeTitle, title1, title2, title3, headline, body, callout, subheadline, footnote, caption1, caption2

    public static func parse(_ value: String?) -> LiveTextStyle? {
        guard let raw = value?.lowercased().filter({ $0.isLetter || $0.isNumber }), !raw.isEmpty else { return nil }
        switch raw {
        case "title": return .title1
        case "caption": return .caption1
        default: return allCases.first { $0.rawValue.lowercased() == raw }
        }
    }

    public var pointSize: Double {
        switch self {
        case .largeTitle: 34
        case .title1: 28
        case .title2: 22
        case .title3: 20
        case .headline, .body: 17
        case .callout: 16
        case .subheadline: 15
        case .footnote: 13
        case .caption1: 12
        case .caption2: 11
        }
    }

    public var isBold: Bool { self == .headline }
}

public struct LiveDrawLabel: Equatable, Sendable {
    public var id: String?
    public var text: String
    /// The top-left corner of the text. Without it the label is only spoken and shown in the bar.
    public var at: LivePicturePoint?
    public var color: LiveDrawColor
    public var textStyle: LiveTextStyle
    public var size: Double?

    public init(id: String?, text: String, at: LivePicturePoint?, color: LiveDrawColor, textStyle: LiveTextStyle, size: Double?) {
        self.id = id
        self.text = text
        self.at = at
        self.color = color
        self.textStyle = textStyle
        self.size = size
    }

    public var pointSize: Double { size ?? textStyle.pointSize }
}

public struct LiveDrawShape: Equatable, Sendable {
    public var id: String?
    public var from: LivePicturePoint
    public var to: LivePicturePoint
    public var fill: LiveDrawColor?
    public var stroke: LiveDrawColor?

    public init(id: String?, from: LivePicturePoint, to: LivePicturePoint, fill: LiveDrawColor?, stroke: LiveDrawColor?) {
        self.id = id
        self.from = from
        self.to = to
        self.fill = fill
        self.stroke = stroke
    }
}

public struct LiveDrawLine: Equatable, Sendable {
    public static let defaultWidth: Double = 2

    public var id: String?
    public var from: LivePicturePoint
    public var to: LivePicturePoint
    public var color: LiveDrawColor
    /// Stroke width in screen points.
    public var width: Double

    public init(id: String?, from: LivePicturePoint, to: LivePicturePoint, color: LiveDrawColor, width: Double) {
        self.id = id
        self.from = from
        self.to = to
        self.color = color
        self.width = width
    }
}

/// A drawing command from `computer.commands`, shown to the user on top of the screen.
public enum LiveDrawCommand: Equatable, Sendable {
    case label(LiveDrawLabel)
    case shape(LiveDrawShape)
    case line(LiveDrawLine)
    case clear

    public static func handles(_ type: String) -> Bool {
        ["computer.label", "label", "computer.rect", "computer.fill", "computer.line", "computer.clear"].contains(type)
    }

    /// Nil when the command is not a drawing or is missing what it needs.
    public init?(_ command: LiveCommand) {
        let fields = command.fields
        let style = fields["style"]?.objectValue ?? [:]
        let id = fields["id"]?.stringValue
        switch command.type {
        case "computer.label", "label":
            let text = (command.text ?? command.body ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { return nil }
            let size = style["size"]?.doubleValue.flatMap { $0.isFinite && $0 > 0 ? $0 : nil }
            self = .label(LiveDrawLabel(
                id: id,
                text: text,
                at: LivePicturePoint.parse(fields["at"]),
                color: LiveDrawColor.parse(style["color"]?.stringValue) ?? .primary,
                textStyle: LiveTextStyle.parse(style["text_style"]?.stringValue) ?? .body,
                size: size
            ))
        case "computer.rect", "computer.fill":
            guard let from = LivePicturePoint.parse(fields["from"]), let to = LivePicturePoint.parse(fields["to"]) else { return nil }
            let fill = LiveDrawColor.parse(style["fill"]?.stringValue)
            let stroke = LiveDrawColor.parse(style["stroke"]?.stringValue)
            let color = LiveDrawColor.parse(style["color"]?.stringValue)
            if command.type == "computer.fill" {
                self = .shape(LiveDrawShape(id: id, from: from, to: to, fill: fill ?? color ?? .primary, stroke: stroke))
            } else {
                self = .shape(LiveDrawShape(id: id, from: from, to: to, fill: fill, stroke: stroke ?? color ?? (fill == nil ? .primary : nil)))
            }
        case "computer.line":
            guard let from = LivePicturePoint.parse(fields["from"]), let to = LivePicturePoint.parse(fields["to"]) else { return nil }
            let color = LiveDrawColor.parse(style["stroke"]?.stringValue) ?? LiveDrawColor.parse(style["color"]?.stringValue) ?? .primary
            let width = style["width"]?.doubleValue.flatMap { $0.isFinite && $0 > 0 ? $0 : nil } ?? LiveDrawLine.defaultWidth
            self = .line(LiveDrawLine(id: id, from: from, to: to, color: color, width: width))
        case "computer.clear":
            self = .clear
        default:
            return nil
        }
    }
}

/// What the overlay currently shows. Each drawing keeps the frame geometry it was placed against,
/// so it stays on its display when capture moves to another one. Drawings stay until cleared; one
/// with the id of an existing drawing replaces it.
public struct LiveOverlayScene: Equatable, Sendable {
    public struct Item: Equatable, Sendable {
        public enum Drawing: Equatable, Sendable {
            case label(LiveDrawLabel)
            case shape(LiveDrawShape)
            case line(LiveDrawLine)
        }

        public var drawing: Drawing
        public var geometry: FrameGeometry

        var id: String? {
            switch drawing {
            case .label(let label): label.id
            case .shape(let shape): shape.id
            case .line(let line): line.id
            }
        }
    }

    public static let maximumItems = 64

    public private(set) var items: [Item] = []

    public init() {}

    /// Returns whether the command is now reflected on screen.
    @discardableResult
    public mutating func apply(_ command: LiveDrawCommand, geometry: FrameGeometry?) -> Bool {
        let drawing: Item.Drawing
        switch command {
        case .clear:
            items.removeAll()
            return true
        case .label(let label):
            guard label.at != nil else { return false }
            drawing = .label(label)
        case .shape(let shape):
            drawing = .shape(shape)
        case .line(let line):
            drawing = .line(line)
        }
        guard let geometry else { return false }
        let item = Item(drawing: drawing, geometry: geometry)
        if let id = item.id, let index = items.firstIndex(where: { $0.id == id }) {
            items[index] = item
        } else {
            items.append(item)
        }
        if items.count > Self.maximumItems {
            items.removeFirst(items.count - Self.maximumItems)
        }
        return true
    }
}

extension FrameGeometry {
    /// The global screen point under a pixel of the captured frame.
    public func screenPoint(picture point: LivePicturePoint) -> CGPoint {
        let size = (Double(imageSize.width), Double(imageSize.height))
        let grid = LivePointerResolver.gridPoint(imageX: point.x, imageY: point.y, imageSize: size)
        return screenPoint(gridX: grid.x, gridY: grid.y)
    }
}
