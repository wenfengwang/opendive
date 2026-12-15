import ScreenCaptureKit
import VideoToolbox
import Vision
import CoreML

/// One picker observer and one stream per gesture. The reader is never reused.
@MainActor
final class WindowReader: NSObject, WindowSource, SCContentSharingPickerObserver, SCStreamDelegate {
    private var notify: (@MainActor @Sendable (WindowEvent) -> Void)?
    private var stream: SCStream?
    private var output: WindowFrames?
    private var recognition: Task<Void, Never>?
    private var previousConfiguration: SCContentSharingPickerConfiguration?

    func choose(_ notify: @escaping @MainActor @Sendable (WindowEvent) -> Void) {
        self.notify = notify
        let picker = SCContentSharingPicker.shared
        previousConfiguration = picker.defaultConfiguration
        picker.defaultConfiguration = Self.pickerOptions()
        picker.add(self)
        picker.isActive = true
        picker.present(using: .window)
    }

    static func pickerOptions() -> SCContentSharingPickerConfiguration {
        var config = SCContentSharingPickerConfiguration()
        config.allowedPickerModes = [.singleWindow]
        config.allowsChangingSelectedContent = false
        if let ownID = Bundle.main.bundleIdentifier { config.excludedBundleIDs = [ownID] }
        return config
    }

    static func accepts(style: SCShareableContentStyle, count: Int) -> Bool {
        style == .window && count == 1
    }

    func stop() {
        notify = nil
        let picker = SCContentSharingPicker.shared
        picker.remove(self)
        picker.isActive = false
        if let previousConfiguration { picker.defaultConfiguration = previousConfiguration }
        recognition?.cancel()
        recognition = nil
        output?.frames.continuation.finish()
        if let stream, let output { try? stream.removeStreamOutput(output, type: .screen) }
        stream?.stopCapture(completionHandler: nil)
        stream = nil
        output = nil
    }

    // The system picker supplies a non-Sendable object. Keep the exact authorized
    // filter intact and read it only on the main actor after this handoff.
    private struct Selection: @unchecked Sendable {
        let filter: SCContentFilter
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker,
                                          didUpdateWith filter: SCContentFilter, for stream: SCStream?) {
        guard stream == nil else { return end(.failed) }
        let selection = Selection(filter: filter)
        Task { @MainActor [weak self] in self?.begin(selection) }
    }

    private func begin(_ selection: Selection) {
        guard let notify else { return }
        let filter = selection.filter
        guard stream == nil, Self.accepts(style: filter.style, count: filter.includedWindows.count)
        else { return notify(.failed) }
        let config = SCStreamConfiguration()
        let size = filter.contentRect.size
        guard size.width > 0, size.height > 0 else { return notify(.failed) }
        let scale = min(CGFloat(filter.pointPixelScale), 1920 / max(size.width, size.height))
        config.width = max(1, Int(size.width * scale))
        config.height = max(1, Int(size.height * scale))
        config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        config.queueDepth = 3
        config.includeChildWindows = false
        config.showsCursor = false
        config.capturesAudio = false
        config.captureMicrophone = false
        config.ignoreShadowsSingleWindow = true
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        let output = WindowFrames { [weak self] in self?.end(.failed) }
        let queue = DispatchQueue(label: "OpenDive.window.frames", qos: .utility)
        do {
            try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: queue)
        } catch {
            notify(.failed)
            return
        }
        self.stream = stream
        self.output = output
        recognition = Task.detached(priority: .utility) {
            for await image in output.frames.stream {
                guard !Task.isCancelled else { return }
                do {
                    let text = try WindowFrames.read(image)
                    guard !Task.isCancelled else { return }
                    await notify(.text(text))
                } catch {
                    break
                }
            }
            if !Task.isCancelled { await notify(.failed) }
        }
        notify(.selected)
        stream.startCapture { [weak self] error in
            if error != nil { self?.end(.failed) }
        }
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        end(.cancelled)
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: Error) { end(.failed) }
    nonisolated func stream(_ stream: SCStream, didStopWithError error: Error) { end(.failed) }
    nonisolated func streamDidBecomeInactive(_ stream: SCStream) { end(.cancelled) }

    private nonisolated func end(_ event: WindowEvent) {
        Task { @MainActor [weak self] in self?.notify?(event) }
    }
}

/// The OCR worker handles one image and keeps at most one pending replacement.
final class WindowFrames: NSObject, SCStreamOutput, Sendable {
    let inactive: @Sendable () -> Void

    init(inactive: @escaping @Sendable () -> Void) { self.inactive = inactive }

    let frames = AsyncStream.makeStream(of: CGImage.self, bufferingPolicy: .bufferingNewest(1))

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard type == .screen else { return }
        guard let info = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]],
              let raw = info.first?[.status] as? Int,
              let status = SCFrameStatus(rawValue: raw) else { return inactive() }
        if status == .idle || (status == .started && sampleBuffer.imageBuffer == nil) { return }
        var image: CGImage?
        guard status == .complete || status == .started, let buffer = sampleBuffer.imageBuffer,
              VTCreateCGImageFromCVPixelBuffer(buffer, options: nil, imageOut: &image) == noErr,
              let image else { return inactive() }
        frames.continuation.yield(image)
    }

    static func recognitionRequest() throws -> VNRecognizeTextRequest {
        let request = VNRecognizeTextRequest()
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        request.recognitionLevel = .accurate
        // Some Macs report hardware acceleration but fail when preparing the model.
        for (stage, devices) in try request.supportedComputeStageDevices {
            for case .cpu(let cpu) in devices {
                request.setComputeDevice(.cpu(cpu), for: stage)
            }
        }
        return request
    }

    static func read(_ image: CGImage) throws -> String {
        let request = try recognitionRequest()
        try VNImageRequestHandler(cgImage: image).perform([request])
        return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
            .joined(separator: "\n")
    }
}
