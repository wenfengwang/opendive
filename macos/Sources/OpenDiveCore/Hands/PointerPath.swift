import CoreGraphics
import Foundation

/// Pointer moves that are fast but easy to follow with the eye: eased in and out, about 120 ms
/// for a long move and quicker for short ones.
public enum PointerPath {
    public static let stepInterval: TimeInterval = 1.0 / 120
    static let longMoveDuration: TimeInterval = 0.12
    static let shortMoveDuration: TimeInterval = 0.05
    /// Moves at least this long (in points) take the full duration.
    static let longMoveDistance = 400.0

    public static func duration(distance: Double) -> TimeInterval {
        guard distance >= 1 else { return 0 }
        let fraction = min(distance, longMoveDistance) / longMoveDistance
        return shortMoveDuration + (longMoveDuration - shortMoveDuration) * fraction
    }

    /// The points to post, one every `stepInterval`, excluding `from` and ending exactly at `to`.
    public static func points(from: CGPoint, to: CGPoint) -> [CGPoint] {
        let distance = hypot(to.x - from.x, to.y - from.y)
        let steps = Int((duration(distance: distance) / stepInterval).rounded(.up))
        guard steps > 1 else { return [to] }
        return (1...steps).map { step in
            if step == steps { return to }
            let t = easeInOut(Double(step) / Double(steps))
            return CGPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t)
        }
    }

    /// Cubic ease-in-out on 0...1.
    public static func easeInOut(_ t: Double) -> Double {
        let t = min(max(t, 0), 1)
        return t < 0.5 ? 4 * t * t * t : 1 - pow(-2 * t + 2, 3) / 2
    }
}

/// Scroll wheel events for a `ComputerAction.scroll`, one line per event so the content glides.
public enum ScrollPlan {
    public static let stepInterval: TimeInterval = 0.012

    /// Wheel deltas as `CGEvent` expects them: positive scrolls up/left, so they are the
    /// opposite sign of the action's `dy`/`dx`.
    public struct Step: Equatable, Sendable {
        public let vertical: Int32
        public let horizontal: Int32
    }

    public static func steps(dx: Double, dy: Double) -> [Step] {
        let lines = { (amount: Double) -> Int in
            guard amount.isFinite, amount != 0 else { return 0 }
            return max(1, Int(abs(amount).rounded()))
        }
        let v = lines(dy), h = lines(dx)
        let count = max(v, h)
        let vSign: Int32 = dy > 0 ? -1 : 1, hSign: Int32 = dx > 0 ? -1 : 1
        // Spread the shorter axis evenly over the longer one.
        return (0..<count).map { i in
            let vStep = (i + 1) * v / count - i * v / count
            let hStep = (i + 1) * h / count - i * h / count
            return Step(vertical: Int32(vStep) * vSign, horizontal: Int32(hStep) * hSign)
        }
    }
}
