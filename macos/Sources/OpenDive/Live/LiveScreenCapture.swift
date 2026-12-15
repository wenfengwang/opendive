import CoreGraphics
import CoreMedia
import CoreVideo
import Foundation
import OpenDiveCore
import ScreenCaptureKit

@MainActor
final class LiveScreenCapture {
    static let defaultFPS = 15
    static let contentLifetime: TimeInterval = 5

    var onError: (@Sendable (String) -> Void)?

    /// The frame geometry commands are resolved against: the display currently captured and the
    /// pixel size of the video stream sent to the model.
    var geometry: FrameGeometry? {
        guard let displayID else { return nil }
        return FrameGeometry(
            displayID: displayID,
            screenFrame: CGDisplayBounds(displayID),
            imageSize: CGSize(width: targetWidth, height: targetHeight)
        )
    }

    private let targetWidth: Int
    private let targetHeight: Int
    private let fps: Int
    private let queue = DispatchQueue(label: "ai.opendive.live.screen", qos: .userInitiated)
    private var stream: SCStream?
    private var output: FrameOutput?
    private var streamDelegate: StreamDelegate?
    private var content: SCShareableContent?
    private var contentFetchedAt = Date.distantPast
    private var displayID: CGDirectDisplayID?
    private var onFrame: (@Sendable (CVPixelBuffer, Int64) -> Void)?
    private var monitor: Task<Void, Never>?
    private var running = false
    private var restarting = false

    init(targetWidth: Int, targetHeight: Int, fps: Int = LiveScreenCapture.defaultFPS) {
        self.targetWidth = max(2, targetWidth & ~1)
        self.targetHeight = max(2, targetHeight & ~1)
        self.fps = fps
    }

    /// The intended capture size for the display under the pointer, capped at `maxLongEdge`.
    static func targetSize(maxLongEdge: CGFloat = 1280) async -> (width: Int, height: Int)? {
        do {
            let snapshot = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            let pointer = CGEvent(source: nil)?.location ?? .zero
            guard let display = display(under: pointer, in: snapshot) else { return nil }
            let ownApp = snapshot.applications.filter { $0.processID == getpid() }
            let filter = SCContentFilter(display: display, excludingApplications: ownApp, exceptingWindows: [])
            let scale = CGFloat(filter.pointPixelScale)
            let pixels = CGSize(width: CGFloat(display.width) * scale, height: CGFloat(display.height) * scale)
            let size = FrameSampling.encodedSize(for: pixels, maxLongEdge: maxLongEdge)
            let width = max(2, Int(size.width.rounded()) & ~1)
            let height = max(2, Int(size.height.rounded()) & ~1)
            return (width, height)
        } catch {
            return nil
        }
    }

    func start(onFrame: @escaping @Sendable (CVPixelBuffer, Int64) -> Void) async throws {
        stop()
        self.onFrame = onFrame
        running = true
        try Task.checkCancellation()
        let snapshot = try await shareableContent(forceRefresh: true)
        try Task.checkCancellation()
        let pointer = CGEvent(source: nil)?.location ?? .zero
        guard let display = Self.display(under: pointer, in: snapshot) else {
            running = false
            throw LiveScreenCaptureError.noDisplay
        }
        try await startStream(display: display, content: snapshot)
        monitor = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(750))
                guard let self, self.running else { return }
                await self.updateDisplayIfNeeded()
            }
        }
    }

    func stop() {
        running = false
        monitor?.cancel()
        monitor = nil
        onFrame = nil
        if let stream {
            let oldOutput = output
            Task { @MainActor in
                if let oldOutput { try? stream.removeStreamOutput(oldOutput, type: .screen) }
                try? await stream.stopCapture()
            }
        }
        stream = nil
        output = nil
        streamDelegate = nil
        displayID = nil
        restarting = false
    }

    private func updateDisplayIfNeeded() async {
        guard running, !restarting else { return }
        do {
            let snapshot = try await shareableContent(forceRefresh: false)
            let pointer = CGEvent(source: nil)?.location ?? .zero
            guard let display = Self.display(under: pointer, in: snapshot) else { return }
            guard display.displayID != displayID else { return }
            restarting = true
            defer { restarting = false }
            try await switchStream(to: display, content: snapshot)
        } catch {
            // Keep the existing stream when a background display refresh fails.
        }
    }

    private func startStream(display: SCDisplay, content: SCShareableContent) async throws {
        let ownApp = content.applications.filter { $0.processID == getpid() }
        let filter = SCContentFilter(display: display, excludingApplications: ownApp, exceptingWindows: [])
        let configuration = SCStreamConfiguration()
        configuration.width = targetWidth
        configuration.height = targetHeight
        configuration.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(fps))
        configuration.queueDepth = 4
        configuration.pixelFormat = kCVPixelFormatType_32BGRA
        configuration.showsCursor = true
        configuration.capturesAudio = false

        let frameHandler = onFrame
        let output = FrameOutput { pixelBuffer, timestamp in
            frameHandler?(pixelBuffer, timestamp)
        }
        let delegate = StreamDelegate { [weak self] error in
            Task { @MainActor in
                guard let self, self.running else { return }
                self.onError?("Screen capture stopped: \(error)")
            }
        }
        let stream = SCStream(filter: filter, configuration: configuration, delegate: delegate)
        try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: queue)
        do {
            try await stream.startCapture()
        } catch {
            throw error
        }
        self.stream = stream
        self.output = output
        self.streamDelegate = delegate
        self.displayID = display.displayID
    }

    private func switchStream(to display: SCDisplay, content: SCShareableContent) async throws {
        let oldStream = stream
        try await startStream(display: display, content: content)
        if let oldStream {
            try? await oldStream.stopCapture()
        }
    }

    private func shareableContent(forceRefresh: Bool) async throws -> SCShareableContent {
        if !forceRefresh, let content, Date().timeIntervalSince(contentFetchedAt) < Self.contentLifetime {
            return content
        }
        let fresh = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        content = fresh
        contentFetchedAt = Date()
        return fresh
    }

    private static func display(under pointer: CGPoint, in content: SCShareableContent) -> SCDisplay? {
        let frames = content.displays.map { (id: $0.displayID, frame: CGDisplayBounds($0.displayID)) }
        guard let id = FrameSampling.display(under: pointer, among: frames) else { return nil }
        return content.displays.first { $0.displayID == id }
    }
}

enum LiveScreenCaptureError: Error, LocalizedError {
    case noDisplay

    var errorDescription: String? {
        switch self {
        case .noDisplay:
            "OpenDive could not find a display to capture."
        }
    }
}

private final class FrameOutput: NSObject, SCStreamOutput, @unchecked Sendable {
    private let handler: @Sendable (CVPixelBuffer, Int64) -> Void

    init(handler: @escaping @Sendable (CVPixelBuffer, Int64) -> Void) {
        self.handler = handler
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, CMSampleBufferDataIsReady(sampleBuffer),
              let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        handler(pixelBuffer, Int64(DispatchTime.now().uptimeNanoseconds))
    }
}

private final class StreamDelegate: NSObject, SCStreamDelegate, @unchecked Sendable {
    private let handler: @Sendable (String) -> Void

    init(handler: @escaping @Sendable (String) -> Void) {
        self.handler = handler
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        handler(error.localizedDescription)
    }
}
