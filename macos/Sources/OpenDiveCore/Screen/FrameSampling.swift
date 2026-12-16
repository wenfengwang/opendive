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

    /// H.264 level 3.1, which WebRTC negotiates, allows 3600 macroblocks a frame (1280 × 720).
    /// Larger frames, like 1280 × 832 from a MacBook display, are never encoded and the model
    /// receives no video.
    public static let maximumMacroblocks = 3600

    /// The pixel size of the video sent to the model: whole 16 × 16 macroblocks, at most
    /// `maximumMacroblocks` of them, keeping the display's shape.
    public static func streamSize(for size: CGSize, maxLongEdge: CGFloat = maxLongEdge) -> (width: Int, height: Int) {
        let encoded = encodedSize(for: size, maxLongEdge: maxLongEdge)
        guard encoded.width > 0, encoded.height > 0 else { return (16, 16) }
        let landscape = encoded.width >= encoded.height
        let aspect = landscape ? encoded.width / encoded.height : encoded.height / encoded.width
        func blocks(_ value: CGFloat) -> Int { max(1, Int((value / 16).rounded())) }
        var long = blocks(max(encoded.width, encoded.height))
        var short = blocks(CGFloat(long * 16) / aspect)
        while long * short > maximumMacroblocks, long > 1 {
            long -= 1
            short = blocks(CGFloat(long * 16) / aspect)
        }
        return landscape ? (long * 16, short * 16) : (short * 16, long * 16)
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
