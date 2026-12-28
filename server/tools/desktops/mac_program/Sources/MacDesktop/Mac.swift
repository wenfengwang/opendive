#if os(macOS)
import AppKit
import CoreMedia
import CoreVideo
import DesktopCore
import ScreenCaptureKit

/// The first screen of the Mac, in points. Pictures have as many pixels as that, also on a Retina screen.
final class Mac: NSObject, Desk, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    /// A change is in the pictures at most this long after it can be seen.
    private static let late = 0.05
    private static let framesPerSecond: Int32 = 60

    let size: Spot
    let device: Device = Inputs()
    private let lock = NSLock()
    private var pixels: [UInt8] = []
    private var change: (@Sendable (Double) -> Void)?
    private var stream: SCStream?

    private init(_ display: SCDisplay) {
        size = Spot(display.width, display.height)
    }

    static func open() async throws -> Mac {
        guard let display = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false).displays.first else { throw Missing.screen }
        let mac = Mac(display), settings = SCStreamConfiguration()
        settings.width = mac.size.x
        settings.height = mac.size.y
        settings.pixelFormat = kCVPixelFormatType_32BGRA
        settings.colorSpaceName = CGColorSpace.sRGB
        settings.minimumFrameInterval = CMTime(value: 1, timescale: framesPerSecond)
        settings.queueDepth = 4
        settings.showsCursor = false
        let stream = SCStream(filter: SCContentFilter(display: display, excludingWindows: []), configuration: settings, delegate: mac)
        try stream.addStreamOutput(mac, type: .screen, sampleHandlerQueue: DispatchQueue(label: "screen", qos: .userInteractive))
        try await stream.startCapture()
        mac.stream = stream
        while mac.lock.withLock({ mac.pixels.isEmpty }) { try await Task.sleep(for: .milliseconds(10)) }
        return mac
    }

    var windows: [String] {
        let listed = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return listed.filter { $0[kCGWindowLayer as String] as? Int == 0 }
            .sorted { ($0[kCGWindowNumber as String] as? Int ?? 0) < ($1[kCGWindowNumber as String] as? Int ?? 0) }
            .map { "\($0[kCGWindowName as String] as? String ?? "") - \($0[kCGWindowOwnerName as String] as? String ?? "")" }
    }

    var picture: Shot {
        Shot(size: size, t: now() - Mac.late, err: Mac.late, pixels: lock.withLock { pixels })
    }

    func watch(_ change: @escaping @Sendable (Double) -> Void) {
        lock.withLock { self.change = change }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard let about = (CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first,
              let status = about[.status] as? Int, status == SCFrameStatus.complete.rawValue,
              let shown = about[.displayTime] as? UInt64, let image = sample.imageBuffer else { return }
        let new = copied(image)
        let tell = lock.withLock { () -> (@Sendable (Double) -> Void)? in
            if new.count == pixels.count && memcmp(new, pixels, new.count) == 0 { return nil }
            pixels = new
            return change
        }
        tell?(CMClockMakeHostTimeFromSystemUnits(shown).seconds)
    }

    /// launchd starts the program again.
    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail("the pictures have stopped: \(error)")
    }

    private func copied(_ image: CVPixelBuffer) -> [UInt8] {
        CVPixelBufferLockBaseAddress(image, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        let from = CVPixelBufferGetBaseAddress(image)!, apart = CVPixelBufferGetBytesPerRow(image), width = 4 * size.x
        return [UInt8](unsafeUninitializedCapacity: width * size.y) { to, count in
            for row in 0..<size.y { memcpy(to.baseAddress! + row * width, from + row * apart, width) }
            count = width * size.y
        }
    }
}

enum Missing: Error {
    case screen
}

func fail(_ why: String) -> Never {
    FileHandle.standardError.write(Data("\(why)\n".utf8))
    exit(1)
}
#endif
