import CoreGraphics
import Foundation

/// Platform-free pieces of screen capture: which display to watch, how big to encode a frame,
/// and the small grayscale thumbnail the change gate compares.
public enum FrameSampling {
    public static let maxLongEdge: CGFloat = 1280
    public static let thumbnailWidth = 64
    public static let thumbnailHeight = 40

    /// The pixel size to encode a frame at: the long edge at most `maxLongEdge`, never upscaled.
    public static func encodedSize(for size: CGSize, maxLongEdge: CGFloat = maxLongEdge) -> CGSize {
        let longEdge = max(size.width, size.height)
        guard longEdge > maxLongEdge, longEdge > 0 else { return size }
        let scale = maxLongEdge / longEdge
        return CGSize(width: (size.width * scale).rounded(), height: (size.height * scale).rounded())
    }

    /// The pixel size of the video sent to the model. WebRTC's hardware H.264 encoder produces no
    /// frames at all for sizes that are not whole 16 × 16 macroblocks (1280 × 830 failed, 1280 × 720
    /// works), so both sides are rounded to a multiple of 16.
    public static func streamSize(for size: CGSize, maxLongEdge: CGFloat = maxLongEdge) -> (width: Int, height: Int) {
        let encoded = encodedSize(for: size, maxLongEdge: maxLongEdge)
        func macroblocks(_ value: CGFloat) -> Int { max(16, Int((value / 16).rounded()) * 16) }
        return (macroblocks(encoded.width), macroblocks(encoded.height))
    }

    /// A 64 × 40 grayscale thumbnail, one byte per pixel, rows top to bottom.
    public static func thumbnail(of image: CGImage) -> [UInt8] {
        var pixels = [UInt8](repeating: 0, count: thumbnailWidth * thumbnailHeight)
        pixels.withUnsafeMutableBytes { buffer in
            guard let ctx = CGContext(
                data: buffer.baseAddress, width: thumbnailWidth, height: thumbnailHeight,
                bitsPerComponent: 8, bytesPerRow: thumbnailWidth,
                space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue
            ) else { return }
            ctx.interpolationQuality = .low
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: thumbnailWidth, height: thumbnailHeight))
        }
        return pixels
    }

    /// The display containing the pointer, or the nearest one when the pointer is in a gap.
    /// Frames and the pointer are in global CG coordinates.
    public static func display(under pointer: CGPoint, among displays: [(id: UInt32, frame: CGRect)]) -> UInt32? {
        if let hit = displays.first(where: { $0.frame.contains(pointer) }) {
            return hit.id
        }
        return displays.min { distance(pointer, $0.frame) < distance(pointer, $1.frame) }?.id
    }

    private static func distance(_ p: CGPoint, _ rect: CGRect) -> CGFloat {
        let dx = max(rect.minX - p.x, 0, p.x - rect.maxX)
        let dy = max(rect.minY - p.y, 0, p.y - rect.maxY)
        return dx * dx + dy * dy
    }
}
