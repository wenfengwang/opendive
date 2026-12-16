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
        let values: [Double]
        if let object = value?.objectValue {
            guard let x = object["x"]?.doubleValue, let y = object["y"]?.doubleValue else { return nil }
            values = [x, y]
        } else {
            guard let array = value?.arrayValue?.compactMap(\.doubleValue), array.count >= 2 else { return nil }
            values = array
        }
        guard values[0].isFinite, values[1].isFinite else { return nil }
        return LivePicturePoint(x: values[0], y: values[1])
    }

    static func parseList(_ value: LiveJSON?) -> [LivePicturePoint] {
        value?.arrayValue?.compactMap(parse) ?? []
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

/// A rectangle, ellipse or platter inside the box from `from` to `to`.
public struct LiveDrawShape: Equatable, Sendable {
    public enum Kind: Equatable, Sendable {
        case rect
        case ellipse
        /// A rounded background panel; without a fill it uses the overlay's label background.
        case platter
    }

    public var id: String?
    public var from: LivePicturePoint
    public var to: LivePicturePoint
    public var fill: LiveDrawColor?
    public var stroke: LiveDrawColor?
    public var kind: Kind
    /// Stroke width in screen points.
    public var width: Double

    public init(
        id: String?, from: LivePicturePoint, to: LivePicturePoint, fill: LiveDrawColor?, stroke: LiveDrawColor?,
        kind: Kind = .rect, width: Double = LiveDrawLine.defaultWidth
    ) {
        self.id = id
        self.from = from
        self.to = to
        self.fill = fill
        self.stroke = stroke
        self.kind = kind
        self.width = width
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

/// Open strokes through picture points: polylines, ink and arcs.
public struct LiveDrawPath: Equatable, Sendable {
    public var id: String?
    /// Each stroke has at least two points.
    public var strokes: [[LivePicturePoint]]
    public var color: LiveDrawColor
    /// Stroke width in screen points.
    public var width: Double

    public init(id: String?, strokes: [[LivePicturePoint]], color: LiveDrawColor, width: Double) {
        self.id = id
        self.strokes = strokes
        self.color = color
        self.width = width
    }
}

/// A drawing command from `computer.commands`, shown to the user on top of the screen.
public enum LiveDrawCommand: Equatable, Sendable {
    case label(LiveDrawLabel)
    case shape(LiveDrawShape)
    case line(LiveDrawLine)
    case path(LiveDrawPath)
    case clear

    private static let types: Set<String> = [
        "computer.label", "label", "computer.rect", "computer.fill", "computer.line", "computer.clear",
        "computer.circle", "computer.ellipse", "computer.arc", "computer.polyline", "computer.ink", "computer.platter",
    ]

    public static func handles(_ type: String) -> Bool {
        types.contains(type)
    }

    /// Nil when the command is not a drawing or is missing what it needs. `updatePoints` is the
    /// `points` of the command's update, used when the command carries none itself.
    public init?(_ command: LiveCommand, updatePoints: LiveJSON? = nil) {
        let fields = command.fields
        let style = fields["style"]?.objectValue ?? [:]
        let id = fields["id"]?.stringValue
        let fill = LiveDrawColor.parse(style["fill"]?.stringValue)
        let stroke = LiveDrawColor.parse(style["stroke"]?.stringValue)
        let color = LiveDrawColor.parse(style["color"]?.stringValue)
        let width = Self.positive(style["width"]) ?? LiveDrawLine.defaultWidth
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
            if command.type == "computer.fill" {
                self = .shape(LiveDrawShape(id: id, from: from, to: to, fill: fill ?? color ?? .primary, stroke: stroke, width: width))
            } else {
                self = .shape(LiveDrawShape(id: id, from: from, to: to, fill: fill, stroke: stroke ?? color ?? (fill == nil ? .primary : nil), width: width))
            }
        case "computer.circle", "computer.ellipse":
            let from: LivePicturePoint, to: LivePicturePoint
            if let center = Self.center(fields) {
                guard let radius = Self.positive(fields["radius"] ?? fields["r"]) else { return nil }
                from = LivePicturePoint(x: center.x - radius, y: center.y - radius)
                to = LivePicturePoint(x: center.x + radius, y: center.y + radius)
            } else {
                guard let start = LivePicturePoint.parse(fields["from"]), let end = LivePicturePoint.parse(fields["to"]) else { return nil }
                from = start
                to = end
            }
            self = .shape(LiveDrawShape(
                id: id, from: from, to: to, fill: fill, stroke: stroke ?? color ?? (fill == nil ? .primary : nil), kind: .ellipse, width: width
            ))
        case "computer.platter":
            guard let from = LivePicturePoint.parse(fields["from"]), let to = LivePicturePoint.parse(fields["to"]) else { return nil }
            self = .shape(LiveDrawShape(id: id, from: from, to: to, fill: fill ?? color, stroke: stroke, kind: .platter, width: width))
        case "computer.line":
            guard let from = LivePicturePoint.parse(fields["from"]), let to = LivePicturePoint.parse(fields["to"]) else { return nil }
            self = .line(LiveDrawLine(id: id, from: from, to: to, color: stroke ?? color ?? .primary, width: width))
        case "computer.polyline", "computer.ink":
            let strokes = Self.strokes(fields["strokes"] ?? fields["points"] ?? updatePoints)
            guard !strokes.isEmpty else { return nil }
            self = .path(LiveDrawPath(id: id, strokes: strokes, color: stroke ?? color ?? .primary, width: width))
        case "computer.arc":
            guard let center = Self.center(fields), let radius = Self.positive(fields["radius"] ?? fields["r"]) else { return nil }
            let start = Self.angle(fields, ["start_angle", "startAngle", "start"]) ?? 0
            let end = Self.angle(fields, ["end_angle", "endAngle", "end"]) ?? start + 360
            guard let points = Self.arc(center: center, radius: radius, startDegrees: start, endDegrees: end) else { return nil }
            self = .path(LiveDrawPath(id: id, strokes: [points], color: stroke ?? color ?? .primary, width: width))
        case "computer.clear":
            self = .clear
        default:
            return nil
        }
    }

    private static func positive(_ value: LiveJSON?) -> Double? {
        value?.doubleValue.flatMap { $0.isFinite && $0 > 0 ? $0 : nil }
    }

    private static func center(_ fields: [String: LiveJSON]) -> LivePicturePoint? {
        LivePicturePoint.parse(fields["center"]) ?? LivePicturePoint.parse(fields["at"])
    }

    private static func angle(_ fields: [String: LiveJSON], _ names: [String]) -> Double? {
        names.lazy.compactMap { fields[$0]?.doubleValue }.first { $0.isFinite }
    }

    /// Accepts one stroke (`[[x,y],...]`) or several (`[[[x,y],...],...]`); strokes with fewer
    /// than two points are dropped.
    private static func strokes(_ value: LiveJSON?) -> [[LivePicturePoint]] {
        guard let items = value?.arrayValue, let first = items.first else { return [] }
        let nested = first.arrayValue?.first.map { $0.arrayValue != nil || $0.objectValue != nil } ?? false
        let strokes = nested ? items.map(LivePicturePoint.parseList) : [LivePicturePoint.parseList(value)]
        return strokes.filter { $0.count >= 2 }
    }

    /// Angles are in degrees from the +x axis, growing toward +y (clockwise on screen, where y
    /// points down). The arc runs from `start` to `end` and is capped at one full turn.
    static func arc(center: LivePicturePoint, radius: Double, startDegrees: Double, endDegrees: Double) -> [LivePicturePoint]? {
        let sweep = min(max(endDegrees - startDegrees, -360), 360)
        guard sweep != 0 else { return nil }
        let segments = max(8, Int((abs(sweep) / 5).rounded(.up)))
        return (0...segments).map { index in
            let radians = (startDegrees + sweep * Double(index) / Double(segments)) * .pi / 180
            return LivePicturePoint(x: center.x + radius * cos(radians), y: center.y + radius * sin(radians))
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
            case path(LiveDrawPath)
        }

        public var drawing: Drawing
        public var geometry: FrameGeometry

        var id: String? {
            switch drawing {
            case .label(let label): label.id
            case .shape(let shape): shape.id
            case .line(let line): line.id
            case .path(let path): path.id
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
        case .path(let path):
            drawing = .path(path)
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

    /// Returns whether a drawn label with the update's id was found.
    @discardableResult
    public mutating func update(_ update: LiveLabelUpdate) -> Bool {
        guard let id = update.labelID,
              let index = items.firstIndex(where: { $0.id == id }),
              case .label(var label) = items[index].drawing else { return false }
        if let text = update.text { label.text = text }
        if let at = update.at { label.at = at }
        if let color = update.color { label.color = color }
        if let textStyle = update.textStyle { label.textStyle = textStyle }
        items[index].drawing = .label(label)
        return true
    }
}

extension FrameGeometry {
    /// The global screen point under a pixel of the captured frame.
    public func screenPoint(picture point: LivePicturePoint) -> CGPoint {
        let size = (Double(pictureRect.width), Double(pictureRect.height))
        let grid = LivePointerResolver.gridPoint(imageX: point.x - pictureRect.minX, imageY: point.y - pictureRect.minY, imageSize: size)
        return screenPoint(gridX: grid.x, gridY: grid.y)
    }

    /// The pixel of the captured frame showing a global screen point. Points off this display fall
    /// outside `pictureRect`.
    public func picturePoint(screen point: CGPoint) -> LivePicturePoint {
        let grid = gridPoint(screen: point)
        let size = (Double(pictureRect.width), Double(pictureRect.height))
        let image = LivePointerResolver.imagePoint(gridX: grid.x, gridY: grid.y, imageSize: size)
        return LivePicturePoint(x: pictureRect.minX + image.x, y: pictureRect.minY + image.y)
    }
}
