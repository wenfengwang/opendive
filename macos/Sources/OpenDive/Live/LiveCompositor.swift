import CoreGraphics
import CoreImage
import CoreText
import CoreVideo
import Foundation
import OpenDiveCore

/// Builds the frames sent to the model from the latest frame of every captured display. With one
/// display its frames pass through unchanged; with more, each frame is the large view plus labelled
/// thumbnails of the other displays, drawn into a buffer of the stream's size.
final class LiveCompositor: @unchecked Sendable {
    private let lock = NSLock()
    private let queue: DispatchQueue
    private let onFrame: @Sendable (CVPixelBuffer, Int64) -> Void
    private let onShown: @Sendable (Int, Date) -> Void
    private let context = CIContext(options: [.cacheIntermediates: false])
    private let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
    private var geometry: CompositeGeometry?
    private var generation = 0
    private var shownGeneration = 0
    private var lastFrameAt: Date?
    private var latest: [UInt32: CVPixelBuffer] = [:]
    private var pool: CVPixelBufferPool?
    private var poolSize: CGSize = .zero
    private var labels: [Int: CIImage] = [:]

    /// `onShown` reports the capture time from which frames show a layout generation.
    init(
        queue: DispatchQueue,
        onFrame: @escaping @Sendable (CVPixelBuffer, Int64) -> Void,
        onShown: @escaping @Sendable (Int, Date) -> Void
    ) {
        self.queue = queue
        self.onFrame = onFrame
        self.onShown = onShown
    }

    func setLayout(_ geometry: CompositeGeometry, generation: Int) {
        lock.lock()
        self.geometry = geometry
        self.generation = generation
        lock.unlock()
        queue.async { [weak self] in self?.emit(trigger: nil) }
    }

    func forget(displaysOtherThan ids: Set<UInt32>) {
        lock.lock()
        latest = latest.filter { ids.contains($0.key) }
        lock.unlock()
    }

    /// Called on the capture queue with each new frame of a display.
    func receive(_ buffer: CVPixelBuffer, from display: UInt32) {
        lock.lock()
        latest[display] = buffer
        lock.unlock()
        emit(trigger: display)
    }

    private func emit(trigger: UInt32?) {
        lock.lock()
        guard let geometry else {
            lock.unlock()
            return
        }
        let generation = generation
        let buffers = latest
        lock.unlock()

        let frame: CVPixelBuffer?
        if geometry.isComposite {
            frame = render(geometry, buffers: buffers)
        } else {
            guard trigger == nil || trigger == geometry.main.displayID else { return }
            frame = buffers[geometry.main.displayID]
        }
        guard let frame else { return }
        let now = Date()
        noteShown(generation, at: now)
        onFrame(frame, Int64(DispatchTime.now().uptimeNanoseconds))
    }

    private func noteShown(_ generation: Int, at now: Date) {
        lock.lock()
        let previous = lastFrameAt
        lastFrameAt = now
        let isNew = generation > shownGeneration
        if isNew { shownGeneration = generation }
        lock.unlock()
        guard isNew, generation > 0 else { return }
        // Capture times reach commands rounded and converted through the video clock, so the fence
        // sits halfway between the last frame of the old layout and the first of the new one.
        let since = previous.map { Date(timeIntervalSince1970: ($0.timeIntervalSince1970 + now.timeIntervalSince1970) / 2) } ?? now
        onShown(generation, since)
    }

    private func render(_ geometry: CompositeGeometry, buffers: [UInt32: CVPixelBuffer]) -> CVPixelBuffer? {
        let size = geometry.imageSize
        let bounds = CGRect(origin: .zero, size: size)
        var image = CIImage(color: CIColor(red: 0.1, green: 0.1, blue: 0.1)).cropped(to: bounds)

        func place(_ source: CIImage, in rect: CGRect) {
            let extent = source.extent
            guard extent.width > 0, extent.height > 0 else { return }
            let flipped = CGRect(x: rect.minX, y: size.height - rect.maxY, width: rect.width, height: rect.height)
            let transform = CGAffineTransform(translationX: -extent.minX, y: -extent.minY)
                .concatenating(CGAffineTransform(scaleX: rect.width / extent.width, y: rect.height / extent.height))
                .concatenating(CGAffineTransform(translationX: flipped.minX, y: flipped.minY))
            image = source.transformed(by: transform).cropped(to: flipped).composited(over: image)
        }

        if let buffer = buffers[geometry.main.displayID] {
            place(CIImage(cvPixelBuffer: buffer), in: geometry.main.pictureRect)
        }
        for thumbnail in geometry.thumbnails {
            if let buffer = buffers[thumbnail.display.id] {
                place(CIImage(cvPixelBuffer: buffer), in: thumbnail.rect)
            }
            if let label = label(thumbnail.display.number) {
                let rect = CGRect(
                    x: thumbnail.rect.minX + 3, y: thumbnail.rect.minY + 3,
                    width: label.extent.width, height: label.extent.height
                )
                place(label, in: rect)
            }
        }

        guard let output = makeBuffer(size: size) else { return nil }
        context.render(image, to: output, bounds: bounds, colorSpace: colorSpace)
        return output
    }

    private func makeBuffer(size: CGSize) -> CVPixelBuffer? {
        if pool == nil || poolSize != size {
            let attributes: [String: Any] = [
                kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
                kCVPixelBufferWidthKey as String: Int(size.width),
                kCVPixelBufferHeightKey as String: Int(size.height),
                kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any](),
            ]
            var created: CVPixelBufferPool?
            CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &created)
            pool = created
            poolSize = size
        }
        guard let pool else { return nil }
        var buffer: CVPixelBuffer?
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &buffer)
        return buffer
    }

    private func label(_ number: Int) -> CIImage? {
        if let cached = labels[number] { return cached }
        let font = CTFontCreateWithName("Helvetica-Bold" as CFString, 13, nil)
        let text = NSAttributedString(string: "Display \(number)", attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): CGColor(gray: 1, alpha: 1),
        ])
        let line = CTLineCreateWithAttributedString(text)
        var ascent: CGFloat = 0
        var descent: CGFloat = 0
        let width = CGFloat(CTLineGetTypographicBounds(line, &ascent, &descent, nil))
        let padding: CGFloat = 4
        let pixelWidth = Int((width + 2 * padding).rounded(.up))
        let pixelHeight = Int((ascent + descent + padding).rounded(.up))
        guard let ctx = CGContext(
            data: nil, width: pixelWidth, height: pixelHeight, bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        ) else { return nil }
        let box = CGRect(x: 0, y: 0, width: pixelWidth, height: pixelHeight)
        ctx.setFillColor(CGColor(gray: 0, alpha: 0.75))
        ctx.addPath(CGPath(roundedRect: box, cornerWidth: 3, cornerHeight: 3, transform: nil))
        ctx.fillPath()
        ctx.textPosition = CGPoint(x: padding, y: descent + padding / 2)
        CTLineDraw(line, ctx)
        guard let cgImage = ctx.makeImage() else { return nil }
        let image = CIImage(cgImage: cgImage)
        labels[number] = image
        return image
    }
}
