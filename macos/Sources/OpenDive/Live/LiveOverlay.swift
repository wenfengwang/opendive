import AppKit
import OpenDiveCore
import os

/// Shows a live session's labels and shapes on top of the screen. The windows never take clicks
/// or focus, and the capture shows them so the model sees what it drew.
@MainActor
final class LiveOverlay {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live-overlay")

    var onWindowsChanged: (() -> Void)?

    private let geometry: () -> FrameGeometry?
    private var scene = LiveOverlayScene()
    private var windows: [OverlayWindow] = []
    private var screenObserver: NSObjectProtocol?

    init(geometry: @escaping () -> FrameGeometry?) {
        self.geometry = geometry
    }

    var windowNumbers: [Int] { windows.map(\.windowNumber) }

    func open() {
        guard screenObserver == nil else { return }
        rebuildWindows()
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.rebuildWindows() }
        }
    }

    func close() {
        if let screenObserver { NotificationCenter.default.removeObserver(screenObserver) }
        screenObserver = nil
        scene = LiveOverlayScene()
        windows.forEach { $0.orderOut(nil) }
        windows.removeAll()
    }

    func apply(_ command: LiveDrawCommand) -> LiveInputResult {
        let shown = scene.apply(command, geometry: geometry())
        redraw()
        switch command {
        case .clear:
            return .done("cleared drawings")
        case .label(let label) where label.at == nil:
            return .done("showed the label in the session bar")
        case .label, .shape, .line:
            return shown ? .done("drew") : .blocked(.noFrame)
        }
    }

    private func rebuildWindows() {
        windows.forEach { $0.orderOut(nil) }
        windows = NSScreen.screens.compactMap { screen in
            guard let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else { return nil }
            let window = OverlayWindow(screen: screen, displayID: number.uint32Value)
            window.orderFrontRegardless()
            return window
        }
        Self.log.info("Overlay covers \(self.windows.count) displays")
        redraw()
        onWindowsChanged?()
    }

    private func redraw() {
        for window in windows {
            window.canvas.items = scene.items.filter { $0.geometry.displayID == window.displayID }
        }
    }
}

private final class OverlayWindow: NSPanel {
    let canvas: OverlayCanvas
    let displayID: CGDirectDisplayID

    init(screen: NSScreen, displayID: CGDirectDisplayID) {
        self.displayID = displayID
        canvas = OverlayCanvas(frame: NSRect(origin: .zero, size: screen.frame.size), displayBounds: CGDisplayBounds(displayID))
        super.init(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        ignoresMouseEvents = true
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        level = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue - 1)
        collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        contentView = canvas
        setFrame(screen.frame, display: false)
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

private final class OverlayCanvas: NSView {
    private static let labelPadding: CGFloat = 6
    private static let maximumLabelWidth: CGFloat = 520

    /// The display in global CG coordinates: origin at the top-left of the main display.
    private let displayBounds: CGRect

    var items: [LiveOverlayScene.Item] = [] {
        didSet { needsDisplay = true }
    }

    init(frame: NSRect, displayBounds: CGRect) {
        self.displayBounds = displayBounds
        super.init(frame: frame)
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        for item in items {
            switch item.drawing {
            case .shape(let shape): draw(shape, geometry: item.geometry)
            case .line(let line): draw(line, geometry: item.geometry)
            case .label(let label): draw(label, geometry: item.geometry)
            }
        }
    }

    private func local(_ point: LivePicturePoint, _ geometry: FrameGeometry) -> CGPoint {
        let global = geometry.screenPoint(picture: point)
        return CGPoint(x: global.x - displayBounds.minX, y: global.y - displayBounds.minY)
    }

    private func draw(_ shape: LiveDrawShape, geometry: FrameGeometry) {
        let from = local(shape.from, geometry)
        let to = local(shape.to, geometry)
        let rect = CGRect(x: min(from.x, to.x), y: min(from.y, to.y), width: abs(to.x - from.x), height: abs(to.y - from.y))
        if let fill = shape.fill {
            Self.color(fill).setFill()
            NSBezierPath(rect: rect).fill()
        }
        if let stroke = shape.stroke {
            Self.color(stroke).setStroke()
            let path = NSBezierPath(rect: rect.insetBy(dx: 1, dy: 1))
            path.lineWidth = 2
            path.stroke()
        }
    }

    private func draw(_ line: LiveDrawLine, geometry: FrameGeometry) {
        let path = NSBezierPath()
        path.move(to: local(line.from, geometry))
        path.line(to: local(line.to, geometry))
        path.lineWidth = CGFloat(line.width)
        path.lineCapStyle = .round
        Self.color(line.color).setStroke()
        path.stroke()
    }

    private func draw(_ label: LiveDrawLabel, geometry: FrameGeometry) {
        guard let at = label.at else { return }
        let origin = local(at, geometry)
        let size = CGFloat(label.pointSize)
        let font = label.textStyle.isBold ? NSFont.systemFont(ofSize: size, weight: .semibold) : NSFont.systemFont(ofSize: size)
        let text = NSAttributedString(string: label.text, attributes: [.font: font, .foregroundColor: Self.color(label.color)])
        let width = max(40, min(Self.maximumLabelWidth, bounds.width - origin.x - Self.labelPadding))
        let measured = text.boundingRect(with: NSSize(width: width, height: .greatestFiniteMagnitude), options: [.usesLineFragmentOrigin, .usesFontLeading])
        let textRect = NSRect(x: origin.x, y: origin.y, width: ceil(measured.width), height: ceil(measured.height))
        NSColor.textBackgroundColor.withAlphaComponent(0.85).setFill()
        NSBezierPath(roundedRect: textRect.insetBy(dx: -Self.labelPadding, dy: -Self.labelPadding), xRadius: 6, yRadius: 6).fill()
        text.draw(with: textRect, options: [.usesLineFragmentOrigin, .usesFontLeading])
    }

    private static func color(_ color: LiveDrawColor) -> NSColor {
        switch color {
        case .primary: .labelColor
        case .secondary: .secondaryLabelColor
        case .named(let name): namedColors[name] ?? .labelColor
        case let .rgba(red, green, blue, alpha): NSColor(srgbRed: red, green: green, blue: blue, alpha: alpha)
        }
    }

    private static let namedColors: [String: NSColor] = [
        "red": .systemRed, "orange": .systemOrange, "yellow": .systemYellow, "green": .systemGreen,
        "mint": .systemMint, "teal": .systemTeal, "cyan": .systemCyan, "blue": .systemBlue,
        "indigo": .systemIndigo, "purple": .systemPurple, "pink": .systemPink, "brown": .systemBrown,
        "gray": .systemGray, "black": .black, "white": .white,
    ]
}
