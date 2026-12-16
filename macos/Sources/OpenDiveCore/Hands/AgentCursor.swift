import CoreGraphics
import Foundation

/// What the user sees of the assistant's pointer: where it is over time, click ripples and the
/// path of a drag. Times are seconds on one monotonic clock; points are global screen points.
public struct AgentCursor: Equatable, Sendable {
    public struct Ripple: Equatable, Sendable {
        public let center: CGPoint
        public let button: LiveCommandButton
        /// 0 when the ripple starts, approaching 1 as it ends.
        public let progress: Double
    }

    public struct Frame: Equatable, Sendable {
        public let pointer: CGPoint
        public let opacity: Double
        public let ripples: [Ripple]
        /// The drag path so far, ending at `pointer` while the drag is held.
        public let trail: [CGPoint]
        public let trailOpacity: Double
    }

    public static let appearDuration: TimeInterval = 0.12
    public static let idleDelay: TimeInterval = 3
    public static let fadeDuration: TimeInterval = 0.4
    public static let rippleDuration: TimeInterval = 0.45
    public static let rippleStagger: TimeInterval = 0.1
    public static let trailFadeDuration: TimeInterval = 0.4
    static let shortMoveDuration: TimeInterval = 0.15
    static let longMoveDuration: TimeInterval = 0.3
    static let longMoveDistance = 600.0
    static let maximumTrailPoints = 256

    private struct PendingRipple: Equatable, Sendable {
        let center: CGPoint
        let button: LiveCommandButton
        let startsAt: TimeInterval
    }

    private var shownAt: TimeInterval?
    private var lastActivity: TimeInterval = 0
    private var from = CGPoint.zero
    private var to = CGPoint.zero
    private var moveStart: TimeInterval = 0
    private var moveDuration: TimeInterval = 0
    private var ripples: [PendingRipple] = []
    private var trail: [CGPoint] = []
    private var dragging = false
    private var trailEndedAt: TimeInterval?

    public init() {}

    public static func moveDuration(distance: Double) -> TimeInterval {
        let fraction = min(max(distance, 0), longMoveDistance) / longMoveDistance
        return shortMoveDuration + (longMoveDuration - shortMoveDuration) * fraction
    }

    /// `from` is where the real pointer starts; it is only used when the cursor is not showing.
    public mutating func move(from start: CGPoint, to target: CGPoint, at time: TimeInterval) {
        if isShowing(at: time) {
            from = position(at: time)
        } else {
            appear(at: start, time: time)
        }
        if dragging { addTrailPoint(from) }
        to = target
        moveStart = time
        moveDuration = Self.moveDuration(distance: hypot(target.x - from.x, target.y - from.y))
        touch(time + moveDuration)
    }

    public mutating func click(_ button: LiveCommandButton, count: Int, at point: CGPoint, time: TimeInterval) {
        reach(point, time: time)
        let start = max(time, moveStart + moveDuration)
        for index in 0..<max(1, count) {
            ripples.append(PendingRipple(center: point, button: button, startsAt: start + Double(index) * Self.rippleStagger))
        }
        ripples.removeAll { $0.startsAt + Self.rippleDuration <= time }
        touch(ripples.map { $0.startsAt + Self.rippleDuration }.max() ?? time)
    }

    public mutating func beginDrag(at point: CGPoint, time: TimeInterval) {
        reach(point, time: time)
        dragging = true
        trail = [point]
        trailEndedAt = nil
        touch(time)
    }

    public mutating func endDrag(time: TimeInterval) {
        guard dragging else { return }
        addTrailPoint(position(at: time))
        dragging = false
        trailEndedAt = time
        touch(time)
    }

    public mutating func scroll(at point: CGPoint, time: TimeInterval) {
        if !isShowing(at: time) { appear(at: point, time: time) }
        touch(time)
    }

    public mutating func hide() {
        self = AgentCursor()
    }

    /// Nil when there is nothing to draw. Equal frames mean nothing changed on screen.
    public func frame(at time: TimeInterval) -> Frame? {
        guard isShowing(at: time), let shownAt else { return nil }
        let fadeIn = min(1, max(0, (time - shownAt) / Self.appearDuration))
        let pointer = position(at: time)
        let active = ripples.compactMap { ripple -> Ripple? in
            let elapsed = time - ripple.startsAt
            guard elapsed >= 0, elapsed < Self.rippleDuration else { return nil }
            return Ripple(center: ripple.center, button: ripple.button, progress: elapsed / Self.rippleDuration)
        }
        var path: [CGPoint] = []
        var trailOpacity = 0.0
        if dragging {
            path = trail.last == pointer ? trail : trail + [pointer]
            trailOpacity = 1
        } else if let trailEndedAt, time < trailEndedAt + Self.trailFadeDuration {
            path = trail
            trailOpacity = 1 - (time - trailEndedAt) / Self.trailFadeDuration
        }
        return Frame(pointer: pointer, opacity: min(fadeIn, fadeOut(at: time)), ripples: active, trail: path, trailOpacity: trailOpacity)
    }

    private func isShowing(at time: TimeInterval) -> Bool {
        guard shownAt != nil else { return false }
        return dragging || time < lastActivity + Self.idleDelay + Self.fadeDuration
    }

    private func fadeOut(at time: TimeInterval) -> Double {
        if dragging { return 1 }
        let fadeStart = lastActivity + Self.idleDelay
        if time < fadeStart { return 1 }
        return max(0, 1 - (time - fadeStart) / Self.fadeDuration)
    }

    private func position(at time: TimeInterval) -> CGPoint {
        guard moveDuration > 0 else { return to }
        let t = PointerPath.easeInOut((time - moveStart) / moveDuration)
        return CGPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t)
    }

    private mutating func appear(at point: CGPoint, time: TimeInterval) {
        self = AgentCursor()
        shownAt = time
        from = point
        to = point
        moveStart = time
        lastActivity = time
    }

    private mutating func reach(_ point: CGPoint, time: TimeInterval) {
        if !isShowing(at: time) {
            appear(at: point, time: time)
        } else if to != point {
            move(from: point, to: point, at: time)
        }
    }

    private mutating func touch(_ time: TimeInterval) {
        lastActivity = max(lastActivity, time)
    }

    private mutating func addTrailPoint(_ point: CGPoint) {
        guard trail.last != point else { return }
        trail.append(point)
        if trail.count > Self.maximumTrailPoints { trail.removeFirst(trail.count - Self.maximumTrailPoints) }
    }
}
