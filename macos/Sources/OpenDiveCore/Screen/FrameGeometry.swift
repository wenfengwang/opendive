import CoreGraphics
import Foundation

/// Where a captured frame sits on the desktop. The model sees a 0–1000 grid laid over the frame
/// in both directions; this maps that grid to global screen points and back.
public struct FrameGeometry: Equatable, Sendable {
    /// The size of the model's coordinate grid along each axis.
    public static let gridSize: Double = 1000

    public var displayID: UInt32
    /// Display bounds in global CG coordinates: origin at the top-left of the main display, in points.
    public var screenFrame: CGRect
    /// Pixel size of the encoded frame. The grid does not depend on it; it is kept for diagnostics.
    public var imageSize: CGSize
    /// The part of the encoded frame, in pixels from its top-left corner, that shows this display.
    public var pictureRect: CGRect

    public init(displayID: UInt32, screenFrame: CGRect, imageSize: CGSize, pictureRect: CGRect? = nil) {
        self.displayID = displayID
        self.screenFrame = screenFrame
        self.imageSize = imageSize
        self.pictureRect = pictureRect ?? CGRect(origin: .zero, size: imageSize)
    }

    /// The global CG point under a grid position, clamped so it always lands on this display.
    public func screenPoint(gridX: Double, gridY: Double) -> CGPoint {
        let x = screenFrame.minX + screenFrame.width * Self.clampGrid(gridX) / Self.gridSize
        let y = screenFrame.minY + screenFrame.height * Self.clampGrid(gridY) / Self.gridSize
        // maxX/maxY belong to the next display over, so stay half a point inside.
        return CGPoint(
            x: min(x, screenFrame.maxX - 0.5),
            y: min(y, screenFrame.maxY - 0.5)
        )
    }

    /// The grid position of a global CG point. Points off this display fall outside 0–1000.
    public func gridPoint(screen: CGPoint) -> (x: Double, y: Double) {
        guard screenFrame.width > 0, screenFrame.height > 0 else { return (0, 0) }
        return (
            x: (screen.x - screenFrame.minX) / screenFrame.width * Self.gridSize,
            y: (screen.y - screenFrame.minY) / screenFrame.height * Self.gridSize
        )
    }

    /// A size measured in grid units, in screen points.
    public func screenSize(gridWidth: Double, gridHeight: Double) -> CGSize {
        CGSize(
            width: screenFrame.width * max(0, gridWidth) / Self.gridSize,
            height: screenFrame.height * max(0, gridHeight) / Self.gridSize
        )
    }

    private static func clampGrid(_ value: Double) -> Double {
        guard value.isFinite else { return 0 }
        return min(max(value, 0), gridSize)
    }
}
