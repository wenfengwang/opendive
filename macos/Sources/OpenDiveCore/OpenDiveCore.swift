import CoreGraphics
import Foundation

// MARK: - Session

/// Where OpenDive is in its journey. The window and the bar are two forms of one panel.
public enum Phase: Equatable, Sendable {
    case window      // no session; the start window is showing
    case toBar       // session started; morphing into the bar
    case bar         // in a session: listening and watching
    case toWindow    // session ended; morphing back into the window
    case hidden      // window closed; OpenDive lives in the menu bar
}

public struct SessionMachine: Sendable {
    public private(set) var phase: Phase = .window

    public init() {}

    /// Listening and watching starts the moment a session starts, so the morph already counts.
    public var isInSession: Bool { phase == .toBar || phase == .bar }

    @discardableResult
    public mutating func start() -> Bool {
        guard phase == .window || phase == .toWindow else { return false }
        phase = .toBar
        return true
    }

    @discardableResult
    public mutating func stop() -> Bool {
        guard phase == .bar || phase == .toBar else { return false }
        phase = .toWindow
        return true
    }

    public mutating func finishMorph() {
        switch phase {
        case .toBar: phase = .bar
        case .toWindow: phase = .window
        default: break
        }
    }

    @discardableResult
    public mutating func close() -> Bool {
        guard phase == .window else { return false }
        phase = .hidden
        return true
    }

    @discardableResult
    public mutating func reopen() -> Bool {
        guard phase == .hidden else { return false }
        phase = .window
        return true
    }
}

// MARK: - Layout

/// Sizes are taken from the Figma design (exported at 3×). Coordinates are AppKit's: origin at bottom-left.
public enum Layout {
    public static let windowSize = CGSize(width: 488, height: 250)
    public static let windowCornerRadius: CGFloat = 18
    public static let titleBarHeight: CGFloat = 63
    /// The bar is a quarter of the window's width.
    public static let barSize = CGSize(width: windowSize.width / 4, height: 34)
    public static let barTopMargin: CGFloat = 8

    public static func cornerRadius(for size: CGSize) -> CGFloat {
        min(windowCornerRadius, size.height / 2)
    }

    public static func windowFrame(in visible: CGRect) -> CGRect {
        let x = visible.midX - windowSize.width / 2
        // Slightly above centre, where macOS places a new window.
        let y = visible.minY + (visible.height - windowSize.height) / 2 + visible.height * 0.08
        return CGRect(origin: CGPoint(x: x, y: min(y, visible.maxY - windowSize.height)), size: windowSize)
    }

    public static func barFrame(in visible: CGRect, savedOrigin: CGPoint?) -> CGRect {
        let fallback = CGPoint(x: visible.midX - barSize.width / 2, y: visible.maxY - barTopMargin - barSize.height)
        let origin = savedOrigin ?? fallback
        let x = min(max(origin.x, visible.minX), visible.maxX - barSize.width)
        let y = min(max(origin.y, visible.minY), visible.maxY - barSize.height)
        return CGRect(origin: CGPoint(x: x, y: y), size: barSize)
    }
}

// MARK: - Morph

/// Everything that changes while the panel morphs, at one instant.
public struct MorphState: Equatable, Sendable {
    public var frame: CGRect
    public var cornerRadius: CGFloat
    /// Opacity of the window's contents (title bar, text, Start session).
    public var windowContent: Double
    /// Opacity of the bar's contents (Listening / Stop).
    public var barContent: Double

    public init(frame: CGRect, cornerRadius: CGFloat, windowContent: Double, barContent: Double) {
        self.frame = frame
        self.cornerRadius = cornerRadius
        self.windowContent = windowContent
        self.barContent = barContent
    }

    public static func window(_ frame: CGRect) -> MorphState {
        MorphState(frame: frame, cornerRadius: Layout.cornerRadius(for: frame.size), windowContent: 1, barContent: 0)
    }

    public static func bar(_ frame: CGRect) -> MorphState {
        MorphState(frame: frame, cornerRadius: Layout.cornerRadius(for: frame.size), windowContent: 0, barContent: 1)
    }
}

/// The window ⇄ bar transition: one timeline for size, position, radius and contents.
public struct Morph: Sendable {
    public enum Direction: Sendable { case open, close }

    public let from: MorphState
    public let to: MorphState
    public let direction: Direction
    public let duration: TimeInterval

    /// Window → bar. Holds still for 90 ms to acknowledge the click, then travels.
    public static func open(from: MorphState, to bar: CGRect) -> Morph {
        Morph(from: from, to: .bar(bar), direction: .open, duration: 0.52)
    }

    /// Bar → window.
    public static func close(from: MorphState, to window: CGRect) -> Morph {
        Morph(from: from, to: .window(window), direction: .close, duration: 0.48)
    }

    public func state(at t: TimeInterval) -> MorphState {
        if t >= duration { return to }
        if t <= 0 { return from }

        let hold: TimeInterval = (direction == .open && from.windowContent > 0.99) ? 0.09 : 0
        let travel = Self.spring((t - hold) / (duration - hold))
        let m = t < hold ? 0 : travel
        let u = Self.clamp(m)

        // Position follows a gentle arc; size and position may overshoot a little and settle.
        let p0 = CGPoint(x: from.frame.midX, y: from.frame.midY)
        let p1 = CGPoint(x: to.frame.midX, y: to.frame.midY)
        let dx = p1.x - p0.x, dy = p1.y - p0.y
        let ctrl = CGPoint(x: (p0.x + p1.x) / 2 + dy * 0.14, y: (p0.y + p1.y) / 2 - dx * 0.14)
        var cx = (1 - u) * (1 - u) * p0.x + 2 * (1 - u) * u * ctrl.x + u * u * p1.x
        var cy = (1 - u) * (1 - u) * p0.y + 2 * (1 - u) * u * ctrl.y + u * u * p1.y
        if m > 1 {
            cx += dx * (m - 1) * 0.12
            cy += dy * (m - 1) * 0.12
        }

        let sizeT = Self.clamp(m, 0, 1.03)
        let w = max(Layout.barSize.width * 0.92, Self.lerp(from.frame.width, to.frame.width, sizeT))
        let h = max(Layout.barSize.height * 0.92, Self.lerp(from.frame.height, to.frame.height, sizeT))
        let frame = CGRect(x: cx - w / 2, y: cy - h / 2, width: w, height: h)
        let radius = min(Self.lerp(from.cornerRadius, to.cornerRadius, u), h / 2)

        // Contents never overlap: the outgoing set is gone before the incoming one appears.
        let outgoing: Double, incoming: Double
        switch direction {
        case .open:
            outgoing = Self.clamp((t - hold) / 0.12)
            incoming = Self.clamp((t - 0.30) / 0.18)
        case .close:
            outgoing = Self.clamp(t / 0.12)
            incoming = Self.clamp((t - 0.30) / 0.16)
        }
        // The form being left fades out first; the arriving form fades in after it has gone.
        let leavingFrom = direction == .open ? from.windowContent : from.barContent
        let arrivingFrom = direction == .open ? from.barContent : from.windowContent
        let leaving = leavingFrom * (1 - outgoing)
        let arriving = max(arrivingFrom * (1 - outgoing), incoming)
        let windowContent = direction == .open ? leaving : arriving
        let barContent = direction == .open ? arriving : leaving

        return MorphState(
            frame: frame,
            cornerRadius: radius,
            windowContent: Self.clamp(windowContent),
            barContent: Self.clamp(barContent)
        )
    }

    // MARK: Curves

    static func spring(_ x: Double) -> Double {
        x >= 1 ? 1 : 1 - exp(-6.5 * x) * cos(7.5 * x)
    }

    static func clamp(_ v: Double, _ lo: Double = 0, _ hi: Double = 1) -> Double { min(hi, max(lo, v)) }

    static func lerp(_ a: Double, _ b: Double, _ t: Double) -> Double { a + (b - a) * t }
}
