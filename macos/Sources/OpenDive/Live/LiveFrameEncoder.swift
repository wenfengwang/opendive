import CoreImage
import CoreVideo
import Foundation
import ImageIO

/// Turns captured frames into small JPEG pictures for session records.
final class LiveFrameEncoder: @unchecked Sendable {
    private let context = CIContext(options: [.cacheIntermediates: false])
    private let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
    private let width: CGFloat

    init(width: CGFloat = 640) {
        self.width = width
    }

    func jpeg(from buffer: CVPixelBuffer) -> Data? {
        let image = CIImage(cvPixelBuffer: buffer)
        guard image.extent.width > 0 else { return nil }
        let scale = min(1, width / image.extent.width)
        let scaled = image.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        let quality = CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String)
        return context.jpegRepresentation(of: scaled, colorSpace: colorSpace, options: [quality: 0.6])
    }
}
