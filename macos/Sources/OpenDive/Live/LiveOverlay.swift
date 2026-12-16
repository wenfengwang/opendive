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
    private var cursor = AgentCursor()
    private var cursorTimer: Timer?

    init(geometry: @escaping () -> FrameGeometry?) {
        self.geometry = geometry
    }

    var windowNumbers: [Int] { windows.map(\.windowNumber) }

    var drawings: [LiveOverlayScene.Item] { scene.items }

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
        hidePointer()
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
        case .label, .shape, .line, .path:
            return shown ? .done("drew") : .blocked(.noFrame)
        }
    }

    func showPointer(_ activity: LiveInputExecutor.PointerActivity) {
        let now = ProcessInfo.processInfo.systemUptime
        switch activity {
        case let .moved(from, to): cursor.move(from: from, to: to, at: now)
        case let .clicked(button, count, point): cursor.click(button, count: count, at: point, time: now)
        case .dragBegan(let point): cursor.beginDrag(at: point, time: now)
        case .dragEnded: cursor.endDrag(time: now)
        case .scrolled(let point): cursor.scroll(at: point, time: now)
        }
        drawPointer()
        guard cursorTimer == nil else { return }
        let timer = Timer(timeInterval: 1.0 / 60, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.drawPointer() }
        }
        RunLoop.main.add(timer, forMode: .common)
        cursorTimer = timer
    }

    func hidePointer() {
        cursor.hide()
        drawPointer()
    }

    private func drawPointer() {
        let frame = cursor.frame(at: ProcessInfo.processInfo.systemUptime)
        for window in windows where window.canvas.cursor != frame {
            window.canvas.cursor = frame
        }
        if frame == nil {
            cursorTimer?.invalidate()
            cursorTimer = nil
        }
    }

    /// Returns whether a drawn label with that id was found.
    func update(_ update: LiveLabelUpdate) -> Bool {
        let found = scene.update(update)
        redraw()
        return found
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
    private static let platterRadius: CGFloat = 12

    /// The display in global CG coordinates: origin at the top-left of the main display.
    private let displayBounds: CGRect

    var items: [LiveOverlayScene.Item] = [] {
        didSet { needsDisplay = true }
    }

    var cursor: AgentCursor.Frame? {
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
            case .path(let path): draw(path, geometry: item.geometry)
            case .label(let label): draw(label, geometry: item.geometry)
            }
        }
        if let cursor { draw(cursor) }
    }

    private func local(_ global: CGPoint) -> CGPoint {
        CGPoint(x: global.x - displayBounds.minX, y: global.y - displayBounds.minY)
    }

    private func draw(_ cursor: AgentCursor.Frame) {
        let accent = Self.accent
        if cursor.trail.count > 1, cursor.trailOpacity > 0 {
            let path = NSBezierPath()
            path.move(to: local(cursor.trail[0]))
            cursor.trail.dropFirst().forEach { path.line(to: local($0)) }
            path.lineWidth = 3
            path.lineCapStyle = .round
            path.lineJoinStyle = .round
            path.setLineDash([6, 5], count: 2, phase: 0)
            accent.withAlphaComponent(0.8 * cursor.trailOpacity).setStroke()
            path.stroke()
        }
        for ripple in cursor.ripples {
            let eased = 1 - pow(1 - ripple.progress, 3)
            let radius = 6 + 22 * eased
            let center = local(ripple.center)
            let ring = NSBezierPath(ovalIn: CGRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2))
            ring.lineWidth = 2.5
            if ripple.button != .left { ring.setLineDash([4, 3], count: 2, phase: 0) }
            accent.withAlphaComponent(0.18 * (1 - ripple.progress)).setFill()
            ring.fill()
            accent.withAlphaComponent(1 - ripple.progress).setStroke()
            ring.stroke()
        }
        guard cursor.opacity > 0 else { return }
        let tip = local(cursor.pointer)
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        accent.withAlphaComponent(0.2 * cursor.opacity).setFill()
        NSBezierPath(ovalIn: CGRect(x: tip.x - 14, y: tip.y - 14, width: 28, height: 28)).fill()
        let shadow = NSShadow()
        shadow.shadowColor = NSColor.black.withAlphaComponent(0.35 * cursor.opacity)
        shadow.shadowBlurRadius = 3
        shadow.shadowOffset = NSSize(width: 0, height: -1)
        shadow.set()
        let outline: [CGPoint] = [(0, 0), (0, 21), (5.2, 16.2), (8.6, 24), (11.9, 22.6), (8.6, 15), (15.4, 15)]
            .map { CGPoint(x: tip.x + $0.0, y: tip.y + $0.1) }
        let arrow = NSBezierPath()
        arrow.move(to: outline[0])
        outline.dropFirst().forEach { arrow.line(to: $0) }
        arrow.close()
        arrow.lineJoinStyle = .round
        arrow.lineWidth = 1.5
        accent.withAlphaComponent(cursor.opacity).setFill()
        arrow.fill()
        NSColor.white.withAlphaComponent(cursor.opacity).setStroke()
        arrow.stroke()
    }

    private static var accent: NSColor {
        let hex = PanelPalette(dark: false, increasedContrast: NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast).accent
        return NSColor(
            srgbRed: CGFloat((hex >> 16) & 0xFF) / 255,
            green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255,
            alpha: 1
        )
    }

    private func local(_ point: LivePicturePoint, _ geometry: FrameGeometry) -> CGPoint {
        local(geometry.screenPoint(picture: point))
    }

    private func draw(_ shape: LiveDrawShape, geometry: FrameGeometry) {
        let from = local(shape.from, geometry)
        let to = local(shape.to, geometry)
        let rect = CGRect(x: min(from.x, to.x), y: min(from.y, to.y), width: abs(to.x - from.x), height: abs(to.y - from.y))
        func outline(_ rect: CGRect) -> NSBezierPath {
            switch shape.kind {
            case .rect: NSBezierPath(rect: rect)
            case .ellipse: NSBezierPath(ovalIn: rect)
            case .platter: NSBezierPath(roundedRect: rect, xRadius: Self.platterRadius, yRadius: Self.platterRadius)
            }
        }
        if let fill = shape.fill {
            Self.color(fill).setFill()
            outline(rect).fill()
        } else if shape.kind == .platter {
            NSColor.textBackgroundColor.withAlphaComponent(0.85).setFill()
            outline(rect).fill()
        }
        if let stroke = shape.stroke {
            Self.color(stroke).setStroke()
            let inset = CGFloat(shape.width) / 2
            let path = outline(rect.insetBy(dx: inset, dy: inset))
            path.lineWidth = CGFloat(shape.width)
            path.stroke()
        }
    }

    private func draw(_ drawing: LiveDrawPath, geometry: FrameGeometry) {
        let path = NSBezierPath()
        for stroke in drawing.strokes {
            guard let first = stroke.first else { continue }
            path.move(to: local(first, geometry))
            for point in stroke.dropFirst() {
                path.line(to: local(point, geometry))
            }
        }
        path.lineWidth = CGFloat(drawing.width)
        path.lineCapStyle = .round
        path.lineJoinStyle = .round
        Self.color(drawing.color).setStroke()
        path.stroke()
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
