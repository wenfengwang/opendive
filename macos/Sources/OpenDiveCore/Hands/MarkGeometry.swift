import CoreGraphics
import Foundation

/// Shapes for the on-screen marks, in view coordinates with the origin at the top-left.
public enum MarkGeometry {
    public static let minimumRadius: CGFloat = 16
    public static let labelGap: CGFloat = 8
    public static let screenMargin: CGFloat = 8
    /// How far past a full turn the pen keeps going, like a quick circle drawn by hand.
    static let overshoot = 30.0 * .pi / 180

    /// Radii of a circle drawn around an area: a little looser than the area itself.
    public static func ellipseRadii(for size: CGSize) -> CGSize {
        CGSize(
            width: max(minimumRadius, size.width / 2 * 1.1 + 8),
            height: max(minimumRadius, size.height / 2 * 1.1 + 8)
        )
    }

    /// A slightly uneven ellipse stroke around an area that starts near the top, goes all the way
    /// round and overshoots a little, drifting inward so the ends do not overlap exactly. The same
    /// seed always gives the same stroke.
    public static func handDrawnEllipse(center: CGPoint, size: CGSize, seed: UInt64, segments: Int = 72) -> [CGPoint] {
        var random = SplitMix64(seed: seed)
        let radii = ellipseRadii(for: size)
        let start = -.pi / 2 - 0.3 + random.unit() * 0.4
        let sweep = 2 * .pi + overshoot
        let wobblePhase = random.unit() * 2 * .pi
        let wobble = 0.02 + random.unit() * 0.015
        let tilt = (random.unit() - 0.5) * 0.08

        return (0...segments).map { i in
            let progress = Double(i) / Double(segments)
            let angle = start + sweep * progress
            let drift = 1 - 0.05 * max(0, progress - 0.85) / 0.15
            let scale = (1 + wobble * sin(2 * angle + wobblePhase)) * drift
            let x = cos(angle) * radii.width * scale
            let y = sin(angle) * radii.height * scale
            return CGPoint(
                x: center.x + x * cos(tilt) - y * sin(tilt),
                y: center.y + x * sin(tilt) + y * cos(tilt)
            )
        }
    }

    /// Where to put a label of `labelSize`: centred under `anchor`, or above it when there is no
    /// room below, and always fully inside `bounds`.
    public static func labelOrigin(labelSize: CGSize, below anchor: CGRect, in bounds: CGRect) -> CGPoint {
        var y = anchor.maxY + labelGap
        if y + labelSize.height > bounds.maxY - screenMargin {
            y = anchor.minY - labelGap - labelSize.height
        }
        y = min(max(y, bounds.minY + screenMargin), bounds.maxY - screenMargin - labelSize.height)
        let x = min(
            max(anchor.midX - labelSize.width / 2, bounds.minX + screenMargin),
            bounds.maxX - screenMargin - labelSize.width
        )
        return CGPoint(x: x, y: y)
    }
}

/// A small deterministic random number generator for stroke shapes.
struct SplitMix64 {
    private var state: UInt64

    init(seed: UInt64) {
        state = seed
    }

    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }

    /// A value in 0..<1.
    mutating func unit() -> Double {
        Double(next() >> 11) / Double(1 << 53)
    }
}
