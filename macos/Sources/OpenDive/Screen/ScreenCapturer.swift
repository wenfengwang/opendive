import CoreGraphics
import Foundation
import ImageIO
import OpenDiveCore
import ScreenCaptureKit
import UniformTypeIdentifiers

/// Samples the display under the pointer about twice a second, without OpenDive's own windows.
/// Each sample comes with a 64 × 40 grayscale thumbnail for the change gate; deciding what to
/// send is the engine's job. Display choice and sizing live in `FrameSampling` (Core).
@MainActor
final class ScreenCapturer {
    static let interval: Duration = .milliseconds(500)
    nonisolated static let jpegQuality = 0.6
    /// Shareable content is cached; refetch it now and then so new displays and apps show up.
    static let contentLifetime: TimeInterval = 5

    private var loop: Task<Void, Never>?
    private var content: SCShareableContent?
    private var contentFetchedAt = Date.distantPast

    init() {}

    /// Starts sampling. Throws when Screen Recording permission is missing.
    func start(onFrame: @escaping @Sendable (ScreenFrame, _ thumbnail: [UInt8]) -> Void) async throws {
        try Task.checkCancellation()
        stop()
        _ = try await shareableContent(forceRefresh: true)
        // A new Task does not inherit cancellation from a stopped startup task.
        try Task.checkCancellation()
        loop = Task { [weak self] in
            while !Task.isCancelled {
                let started = ContinuousClock.now
                guard let capturer = self else { return }
                if let (frame, thumbnail) = await capturer.captureNow(), !Task.isCancelled {
                    onFrame(frame, thumbnail)
                }
                try? await Task.sleep(until: started + Self.interval, clock: .continuous)
            }
        }
    }

    func stop() {
        loop?.cancel()
        loop = nil
    }

    /// Captures the display under the pointer right now. Nil when capture fails.
    func captureNow() async -> (ScreenFrame, [UInt8])? {
        do {
            try Task.checkCancellation()
            let pointer = CGEvent(source: nil)?.location ?? .zero
            var content = try await shareableContent(forceRefresh: false)
            var display = Self.display(under: pointer, in: content)
            if display == nil {
                // A display was just connected; the cache does not know it yet.
                content = try await shareableContent(forceRefresh: true)
                display = Self.display(under: pointer, in: content)
            }
            guard let display else { return nil }

            let ownApp = content.applications.filter { $0.processID == getpid() }
            let filter = SCContentFilter(display: display, excludingApplications: ownApp, exceptingWindows: [])
            let bounds = CGDisplayBounds(display.displayID)
            let scale = CGFloat(filter.pointPixelScale)
            let size = FrameSampling.encodedSize(for: CGSize(width: bounds.width * scale, height: bounds.height * scale))

            let config = SCStreamConfiguration()
            config.width = Int(size.width)
            config.height = Int(size.height)
            config.showsCursor = true
            config.capturesAudio = false

            try Task.checkCancellation()
            let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
            try Task.checkCancellation()
            let capturedAt = Date().timeIntervalSince1970
            let encoded = await Task.detached(priority: .userInitiated) {
                (Self.jpeg(image), FrameSampling.thumbnail(of: image))
            }.value
            guard !Task.isCancelled, let jpeg = encoded.0 else { return nil }

            let geometry = FrameGeometry(
                displayID: display.displayID,
                screenFrame: bounds,
                imageSize: CGSize(width: image.width, height: image.height)
            )
            return (ScreenFrame(jpeg: jpeg, geometry: geometry, capturedAt: capturedAt), encoded.1)
        } catch {
            return nil
        }
    }

    // MARK: Helpers

    private func shareableContent(forceRefresh: Bool) async throws -> SCShareableContent {
        if !forceRefresh, let content, Date().timeIntervalSince(contentFetchedAt) < Self.contentLifetime {
            return content
        }
        // Off-screen windows too, so OpenDive's app is listed (and excluded) even before its panel shows.
        let fresh = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        try Task.checkCancellation()
        content = fresh
        contentFetchedAt = Date()
        return fresh
    }

    private static func display(under pointer: CGPoint, in content: SCShareableContent) -> SCDisplay? {
        let frames = content.displays.map { (id: $0.displayID, frame: CGDisplayBounds($0.displayID)) }
        guard let id = FrameSampling.display(under: pointer, among: frames) else { return nil }
        return content.displays.first { $0.displayID == id }
    }

    nonisolated private static func jpeg(_ image: CGImage) -> Data? {
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil) else {
            return nil
        }
        let options = [kCGImageDestinationLossyCompressionQuality: jpegQuality] as CFDictionary
        CGImageDestinationAddImage(destination, image, options)
        guard CGImageDestinationFinalize(destination) else { return nil }
        return data as Data
    }
}
