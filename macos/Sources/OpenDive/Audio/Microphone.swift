import AVFoundation
import OpenDiveCore
import os

/// A tap receiving the processed microphone signal on the microphone queue.
protocol MicrophoneTap: AnyObject, Sendable {
    func receive(samples: [Float], sampleRate: Double, endTime: TimeInterval)
}

/// The user's voice, echo-cancelled, as 20 ms frames of 16 kHz mono dated on the host clock.
final class Microphone: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "audio")

    /// Frames are delivered on this serial queue.
    let queue = DispatchQueue(label: "ai.opendive.microphone", qos: .userInteractive)

    private let host: AudioEngineHost
    private let tap = OSAllocatedUnfairLock<MicrophoneTap?>(initialState: nil)
    private var pipeline: MicrophonePipeline?   // only touched on `queue`

    init(host: AudioEngineHost) {
        self.host = host
    }

    /// Whether the user allowed the microphone, asking the first time. False when the app bundle
    /// lacks a usage description, since asking would then terminate the app.
    static func requestPermission() async -> Bool {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            return true
        case .notDetermined:
            guard Bundle.main.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription") != nil else {
                log.fault("NSMicrophoneUsageDescription is missing from Info.plist; cannot ask for the microphone")
                return false
            }
            return await AVCaptureDevice.requestAccess(for: .audio)
        default:
            return false
        }
    }

    static var isAuthorized: Bool { AVCaptureDevice.authorizationStatus(for: .audio) == .authorized }

    /// Installs a tap that receives the processed microphone signal on `queue`. Keeping the tap
    /// off the CoreAudio I/O thread avoids heavy work and closure dispatch inside the render block.
    func setTap(_ tap: MicrophoneTap?) {
        self.tap.withLock { $0 = tap }
    }

    /// Starts delivering frames to `onFrame` on `queue`.
    func start(onFrame: @escaping @Sendable (AudioFrame) -> Void) async throws {
        host.setInputHandler { [weak self] samples, sampleRate, endTime in
            guard let self else { return }
            self.queue.async {
                self.tap.withLock { $0 }?.receive(samples: samples, sampleRate: sampleRate, endTime: endTime)
                // A device change can bring a new rate; start a fresh pipeline then.
                if self.pipeline?.inputRate != sampleRate {
                    self.pipeline = MicrophonePipeline(inputRate: sampleRate)
                }
                guard let frames = self.pipeline?.process(samples, endingAt: endTime) else { return }
                for frame in frames { onFrame(frame) }
            }
        }
        do {
            try await host.start()
        } catch {
            host.setInputHandler(nil)
            throw error
        }
    }

    /// Stops delivering frames. The engine itself is stopped by its owner.
    func stop() {
        host.setInputHandler(nil)
        queue.async { self.pipeline = nil }
    }
}
