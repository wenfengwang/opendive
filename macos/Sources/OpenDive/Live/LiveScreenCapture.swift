import CoreGraphics
import CoreMedia
import CoreVideo
import Foundation
import OpenDiveCore
import os
import ScreenCaptureKit

@MainActor
final class LiveScreenCapture {
    static let defaultFPS = 15
    static let thumbnailFPS = 2
    static let contentLifetime: TimeInterval = 5
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live-capture")

    private struct DisplayStream {
        let stream: SCStream
        let output: FrameOutput
        let delegate: StreamDelegate
        var display: SCDisplay
        var size: (width: Int, height: Int)
        var fps: Int
    }

    var onError: (@Sendable (String) -> Void)?
    /// Called when the large view starts switching to another display, with the new generation.
    var onLayoutChange: ((Int) -> Void)?
    /// Called on the capture queue with the capture time from which frames show a generation.
    var onLayoutShown: (@Sendable (Int, Date) -> Void)?

    /// The layout of the picture sent to the model, which commands are resolved against.
    private(set) var geometry: CompositeGeometry?

    private let targetWidth: Int
    private let targetHeight: Int
    private let fps: Int
    private let queue = DispatchQueue(label: "ai.opendive.live.screen", qos: .userInitiated)
    private var streams: [UInt32: DisplayStream] = [:]
    private var compositor: LiveCompositor?
    private var displays: [CompositeDisplay] = []
    private var focus = CompositeFocus()
    private var generation = 0
    private var content: SCShareableContent?
    private var contentFetchedAt = Date.distantPast
    private var wantedWindows: [Int] = []
    private var includedWindows: Set<UInt32> = []
    private var filterUpdate: Task<Void, Never>?
    private var filterIsStale = false
    private var configurationUpdate: Task<Void, Never>?
    private var configurationIsStale = false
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
        running = true
        let onLayoutShown = onLayoutShown
        compositor = LiveCompositor(queue: queue, onFrame: onFrame) { generation, since in
            onLayoutShown?(generation, since)
        }
        try Task.checkCancellation()
        let snapshot = try await shareableContent(forceRefresh: true)
        try Task.checkCancellation()
        do {
            try await startStreams(content: snapshot)
        } catch {
            stop()
            throw error
        }
        monitor = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(750))
                guard let self, self.running else { return }
                await self.updateDisplaysIfNeeded()
            }
        }
    }

    /// Shows another display in the large view until the pointer next moves to another display.
    func peek(at displayID: UInt32) -> Bool {
        guard running, !restarting, focus.peek(displayID) else { return false }
        applyLayout(notifies: true)
        return true
    }

    /// Shows these OpenDive windows, by window number, in the captured video. The rest of OpenDive
    /// stays out of the picture.
    func include(windows numbers: [Int]) {
        wantedWindows = numbers
        filterIsStale = true
        guard filterUpdate == nil else { return }
        filterUpdate = Task { [weak self] in
            while let self, self.filterIsStale {
                self.filterIsStale = false
                await self.updateFilter()
            }
            self?.filterUpdate = nil
        }
    }

    func stop() {
        running = false
        monitor?.cancel()
        monitor = nil
        filterIsStale = false
        configurationIsStale = false
        wantedWindows = []
        includedWindows = []
        stopStreams()
        compositor = nil
        geometry = nil
        displays = []
        focus = CompositeFocus()
        generation = 0
        restarting = false
    }

    private func stopStreams() {
        for entry in streams.values {
            Task { @MainActor in
                try? entry.stream.removeStreamOutput(entry.output, type: .screen)
                try? await entry.stream.stopCapture()
            }
        }
        streams = [:]
        compositor?.forget(displaysOtherThan: [])
    }

    private func updateDisplaysIfNeeded() async {
        guard running, !restarting else { return }
        do {
            let snapshot = try await shareableContent(forceRefresh: false)
            guard running, !restarting else { return }
            let current = Self.numbered(snapshot)
            if current.map(\.id) != displays.map(\.id) {
                restarting = true
                defer { restarting = false }
                stopStreams()
                try await startStreams(content: snapshot, notifies: true)
                return
            }
            if current != displays {
                displays = current
                applyLayout(notifies: geometry?.isComposite ?? false)
            }
            guard let pointerDisplay = Self.display(under: currentPointer(), in: snapshot) else { return }
            if focus.update(pointer: pointerDisplay.displayID, displays: Set(displays.map(\.id))) {
                applyLayout(notifies: true)
            }
        } catch {
            // Keep the existing streams when a background display refresh fails.
        }
    }

    private func startStreams(content: SCShareableContent, notifies: Bool = false) async throws {
        displays = Self.numbered(content)
        guard let pointerDisplay = Self.display(under: currentPointer(), in: content) else {
            throw LiveScreenCaptureError.noDisplay
        }
        focus.update(pointer: pointerDisplay.displayID, displays: Set(displays.map(\.id)))
        applyLayout(notifies: notifies)
        for display in content.displays {
            try await startStream(display: display, content: content)
        }
        if streams.count > 1 { Self.log.info("Capturing \(self.streams.count) displays") }
    }

    /// Makes the focused display the large view. Frames show the new layout from the next one the
    /// compositor sends; the streams are resized to their new roles in the background.
    private func applyLayout(notifies: Bool) {
        guard let large = focus.large else { return }
        let size = CGSize(width: targetWidth, height: targetHeight)
        guard let layout = CompositeGeometry(imageSize: size, displays: displays, large: large) else { return }
        if notifies {
            generation += 1
            onLayoutChange?(generation)
            Self.log.info("Large view shows display \(large)")
        }
        geometry = layout
        compositor?.setLayout(layout, generation: generation)
        configurationIsStale = true
        guard configurationUpdate == nil else { return }
        configurationUpdate = Task { [weak self] in
            while let self, self.configurationIsStale {
                self.configurationIsStale = false
                await self.updateConfigurations()
            }
            self?.configurationUpdate = nil
        }
    }

    private func role(of displayID: UInt32) -> (size: (width: Int, height: Int), fps: Int) {
        guard let geometry, geometry.isComposite else { return ((targetWidth, targetHeight), fps) }
        func even(_ rect: CGRect) -> (width: Int, height: Int) {
            (max(2, Int(rect.width) & ~1), max(2, Int(rect.height) & ~1))
        }
        if geometry.main.displayID == displayID { return (even(geometry.main.pictureRect), fps) }
        let rect = geometry.thumbnails.first { $0.display.id == displayID }?.rect ?? CGRect(x: 0, y: 0, width: 2, height: 2)
        return (even(rect), Self.thumbnailFPS)
    }

    private func configuration(width: Int, height: Int, fps: Int) -> SCStreamConfiguration {
        let configuration = SCStreamConfiguration()
        configuration.width = width
        configuration.height = height
        configuration.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(fps))
        configuration.queueDepth = 4
        configuration.pixelFormat = kCVPixelFormatType_32BGRA
        configuration.showsCursor = true
        configuration.capturesAudio = false
        return configuration
    }

    private func updateConfigurations() async {
        for (id, entry) in streams {
            let role = role(of: id)
            guard role.size != entry.size || role.fps != entry.fps else { continue }
            do {
                try await entry.stream.updateConfiguration(configuration(width: role.size.width, height: role.size.height, fps: role.fps))
                guard streams[id]?.stream === entry.stream else { continue }
                streams[id]?.size = role.size
                streams[id]?.fps = role.fps
            } catch {
                Self.log.error("Could not resize the capture of display \(id): \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    private func startStream(display: SCDisplay, content: SCShareableContent) async throws {
        let (filter, included) = await contentFilter(for: display, content: content)
        let role = role(of: display.displayID)
        let configuration = configuration(width: role.size.width, height: role.size.height, fps: role.fps)

        let compositor = compositor
        let id = display.displayID
        let output = FrameOutput { pixelBuffer, _ in
            compositor?.receive(pixelBuffer, from: id)
        }
        let delegate = StreamDelegate { [weak self] error in
            Task { @MainActor in
                guard let self, self.running else { return }
                self.onError?("Screen capture stopped: \(error)")
            }
        }
        let stream = SCStream(filter: filter, configuration: configuration, delegate: delegate)
        try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: queue)
        try await stream.startCapture()
        streams[id] = DisplayStream(stream: stream, output: output, delegate: delegate, display: display, size: role.size, fps: role.fps)
        includedWindows = included
    }

    private func updateFilter() async {
        guard running, !restarting, !streams.isEmpty else { return }
        guard let content = try? await shareableContent(forceRefresh: false) else { return }
        var changed = false
        for (id, entry) in streams {
            let (filter, included) = await contentFilter(for: entry.display, content: content)
            guard running, streams[id]?.stream === entry.stream, changed || included != includedWindows else { continue }
            do {
                try await entry.stream.updateContentFilter(filter)
                includedWindows = included
                changed = true
            } catch {
                Self.log.error("Could not update the capture filter: \(error.localizedDescription, privacy: .public)")
            }
        }
        if changed { Self.log.info("Capture shows \(self.includedWindows.count) OpenDive windows") }
    }

    /// Excludes OpenDive except for the wanted windows. A window created after the last window
    /// list was fetched is missing from it, so the list is refreshed once in that case.
    private func contentFilter(for display: SCDisplay, content: SCShareableContent) async -> (SCContentFilter, Set<UInt32>) {
        var content = content
        var display = display
        var plan = LiveCaptureWindowPlan(wanted: wantedWindows, available: Set(content.windows.map(\.windowID)))
        if !plan.missing.isEmpty, let fresh = try? await shareableContent(forceRefresh: true) {
            content = fresh
            display = fresh.displays.first { $0.displayID == display.displayID } ?? display
            plan = LiveCaptureWindowPlan(wanted: wantedWindows, available: Set(fresh.windows.map(\.windowID)))
        }
        if !plan.missing.isEmpty {
            Self.log.error("Capture could not find \(plan.missing.count) OpenDive windows to show")
        }
        let ownApp = content.applications.filter { $0.processID == getpid() }
        let windows = content.windows.filter { plan.included.contains($0.windowID) }
        return (SCContentFilter(display: display, excludingApplications: ownApp, exceptingWindows: windows), plan.included)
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

    private func currentPointer() -> CGPoint {
        CGEvent(source: nil)?.location ?? .zero
    }

    private static func numbered(_ content: SCShareableContent) -> [CompositeDisplay] {
        CompositeDisplay.numbered(content.displays.map { (id: $0.displayID, frame: CGDisplayBounds($0.displayID)) })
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
