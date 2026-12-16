import CoreGraphics
import Foundation

/// A display taking part in the composite picture, numbered left to right as the model sees it.
public struct CompositeDisplay: Equatable, Sendable {
    public var id: UInt32
    public var number: Int
    /// Display bounds in global CG coordinates.
    public var screenFrame: CGRect

    public init(id: UInt32, number: Int, screenFrame: CGRect) {
        self.id = id
        self.number = number
        self.screenFrame = screenFrame
    }

    /// Numbers displays from 1, left to right and then top to bottom.
    public static func numbered(_ displays: [(id: UInt32, frame: CGRect)]) -> [CompositeDisplay] {
        displays
            .sorted { ($0.frame.minX, $0.frame.minY, $0.id) < ($1.frame.minX, $1.frame.minY, $1.id) }
            .enumerated()
            .map { CompositeDisplay(id: $1.id, number: $0 + 1, screenFrame: $1.frame) }
    }
}

/// The layout of the picture sent to the model. One display fills the picture. With more, the
/// large view shows one display above a strip of thumbnails of the others, so the model always
/// sees every display. A point on a thumbnail asks to peek at that display instead of acting on it.
public struct CompositeGeometry: Equatable, Sendable {
    public struct Thumbnail: Equatable, Sendable {
        public var display: CompositeDisplay
        /// In picture pixels from the top-left corner.
        public var rect: CGRect
    }

    public enum Target: Equatable, Sendable {
        case screen(CGPoint)
        case peek(CompositeDisplay)
    }

    public static let stripFraction: CGFloat = 0.2
    public static let gap: CGFloat = 4

    public let imageSize: CGSize
    public let main: FrameGeometry
    public let thumbnails: [Thumbnail]

    public var isComposite: Bool { !thumbnails.isEmpty }

    public init?(imageSize: CGSize, displays: [CompositeDisplay], large: UInt32) {
        guard let largeDisplay = displays.first(where: { $0.id == large }) else { return nil }
        self.imageSize = imageSize
        let others = displays.filter { $0.id != large }.sorted { $0.number < $1.number }
        guard !others.isEmpty else {
            main = FrameGeometry(displayID: large, screenFrame: largeDisplay.screenFrame, imageSize: imageSize)
            thumbnails = []
            return
        }
        let strip = Self.stripHeight(for: imageSize)
        let area = CGRect(x: 0, y: 0, width: imageSize.width, height: imageSize.height - strip)
        var mainRect = Self.fit(largeDisplay.screenFrame.size, in: area)
        mainRect.origin.y = 0
        main = FrameGeometry(displayID: large, screenFrame: largeDisplay.screenFrame, imageSize: imageSize, pictureRect: mainRect)

        let gap = Self.gap
        let cellHeight = max(1, strip - 2 * gap)
        let count = CGFloat(others.count)
        let cellWidth = max(1, min((imageSize.width - gap * (count + 1)) / count, cellHeight * 2))
        var x = gap
        thumbnails = others.map { display in
            let cell = CGRect(x: x, y: imageSize.height - strip + gap, width: cellWidth, height: cellHeight)
            var rect = Self.fit(display.screenFrame.size, in: cell)
            rect.origin.x = x
            x = rect.maxX + gap
            return Thumbnail(display: display, rect: rect)
        }
    }

    public static func stripHeight(for imageSize: CGSize) -> CGFloat {
        (imageSize.height * stripFraction).rounded()
    }

    /// Where a picture point leads: a screen point on the large display, clamped onto it, or a
    /// peek at the display whose thumbnail is under it.
    public func target(picture point: LivePicturePoint) -> Target {
        let p = CGPoint(x: point.x, y: point.y)
        if let thumbnail = thumbnails.first(where: { $0.rect.contains(p) }) {
            return .peek(thumbnail.display)
        }
        return .screen(main.screenPoint(picture: point))
    }

    private static func fit(_ size: CGSize, in area: CGRect) -> CGRect {
        guard size.width > 0, size.height > 0 else { return CGRect(origin: area.origin, size: .zero) }
        let scale = min(area.width / size.width, area.height / size.height)
        let width = (size.width * scale).rounded(.down)
        let height = (size.height * scale).rounded(.down)
        return CGRect(
            x: (area.minX + (area.width - width) / 2).rounded(.down),
            y: (area.minY + (area.height - height) / 2).rounded(.down),
            width: width,
            height: height
        )
    }
}

/// Which display the large view shows. It follows the pointer from display to display; a peek
/// shows another display until the pointer next changes display.
public struct CompositeFocus: Equatable, Sendable {
    public private(set) var large: UInt32?
    private var pointerDisplay: UInt32?
    private var displays: Set<UInt32> = []

    public init() {}

    /// Returns whether the large view changed.
    @discardableResult
    public mutating func update(pointer: UInt32, displays: Set<UInt32>) -> Bool {
        let before = large
        self.displays = displays
        if pointer != pointerDisplay || !(large.map(displays.contains) ?? false) {
            large = pointer
        }
        pointerDisplay = pointer
        return large != before
    }

    /// Returns whether the large view changed.
    @discardableResult
    public mutating func peek(_ id: UInt32) -> Bool {
        guard displays.contains(id), id != large else { return false }
        large = id
        return true
    }
}
