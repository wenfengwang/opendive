@preconcurrency import WebRTC
import AVFoundation
import CoreVideo
import Foundation
import OpenDiveAudioBridge
import OpenDiveCore
import os

public struct LiveWebRTCConfiguration: Sendable, Equatable {
    public var context: String
    public var videoWidth: Int
    public var videoHeight: Int
    public var videoFPS: Int
    public var minBitrateBps: Int
    public var currentBitrateBps: Int
    public var maxBitrateBps: Int
    public var signalingURL: URL

    public init(
        context: String = "",
        videoWidth: Int = 1280,
        videoHeight: Int = 720,
        videoFPS: Int = 15,
        minBitrateBps: Int = 200_000,
        currentBitrateBps: Int = 800_000,
        maxBitrateBps: Int = 2_000_000,
        signalingURL: URL = URL(string: "https://chatgpt.com/realtime/sd")!
    ) {
        self.context = context
        self.videoWidth = videoWidth
        self.videoHeight = videoHeight
        self.videoFPS = videoFPS
        self.minBitrateBps = minBitrateBps
        self.currentBitrateBps = currentBitrateBps
        self.maxBitrateBps = maxBitrateBps
        self.signalingURL = signalingURL
    }
}

public enum LiveWebRTCError: Error, LocalizedError, Sendable {
    case alreadyStarted
    case notStarted
    case offerFailed(String)
    case localDescriptionFailed(String)
    case iceGatheringFailed(String)
    case signalingFailed(status: Int, message: String)
    case unauthorized
    case invalidAnswer
    case remoteDescriptionFailed(String)
    case dataChannelFailed
    case dataChannelClosed
    case connectionFailed(String)
    case connectionTimedOut
    case microphoneUnavailable

    public var errorDescription: String? {
        switch self {
        case .alreadyStarted: "The live session is already running."
        case .notStarted: "The live session has not started."
        case .offerFailed(let message): "Could not create the WebRTC offer: \(message)"
        case .localDescriptionFailed(let message): "Could not configure the WebRTC offer: \(message)"
        case .iceGatheringFailed(let message): "WebRTC network gathering failed: \(message)"
        case .signalingFailed(let status, let message): "The session service rejected the connection (\(status)): \(message)"
        case .unauthorized: "Sign in with ChatGPT again to start a session."
        case .invalidAnswer: "The session service returned an invalid WebRTC answer."
        case .remoteDescriptionFailed(let message): "Could not apply the WebRTC answer: \(message)"
        case .dataChannelFailed: "The live session data channel could not be opened."
        case .dataChannelClosed: "The live session data channel closed."
        case .connectionFailed(let message): "The live session connection failed: \(message)"
        case .connectionTimedOut: "The live session did not become ready in time."
        case .microphoneUnavailable: "Allow microphone access to start a live session."
        }
    }
}

public enum LiveConnectionState: String, Sendable {
    case connecting
    case connected
    case disconnected
    case failed
    case closed
}

public enum LiveSessionEvent: Sendable {
    case dataChannelOpened
    case message(Data)
    case state(LiveConnectionState)
    case failed(String)
}

public final class LiveWebRTCSession: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live-webrtc")
    public let configuration: LiveWebRTCConfiguration

    private let tokenProvider: @Sendable (_ forceRefresh: Bool) async throws -> String
    private let eventHandler: @Sendable (LiveSessionEvent) -> Void
    private let audioDevice: ODAudioDevice
    private let factory: RTCPeerConnectionFactory
    private let videoSource: RTCVideoSource
    private let videoCapturer: RTCVideoCapturer
    private let microphoneInput: LiveMicrophoneInput
    private let eventQueue = DispatchQueue(label: "ai.opendive.live.events", qos: .userInitiated)
    private let stateLock = NSLock()
    private let diagnosticsLock = NSLock()
    private let iceGathering = AsyncSignal()
    private let dataChannelReady = AsyncSignal()
    private var videoFramesPushed = 0
    private var messagesReceived = 0
    private var loggedFirstAudio = false
    private var loggedFirstVideo = false
    private var loggedFirstMessage = false

    private var peerConnection: RTCPeerConnection?
    private var dataChannel: RTCDataChannel?
    private var peerDelegate: PeerDelegate?
    private var dataChannelDelegate: DataChannelDelegate?
    private var started = false
    private var stopped = false
    private var lastConnectionState: LiveConnectionState = .connecting

    private static let initializeSSL: Void = {
        RTCInitializeSSL()
    }()

    public init(
        configuration: LiveWebRTCConfiguration,
        tokenProvider: @escaping @Sendable (_ forceRefresh: Bool) async throws -> String,
        eventHandler: @escaping @Sendable (LiveSessionEvent) -> Void
    ) {
        _ = Self.initializeSSL
        self.configuration = configuration
        self.tokenProvider = tokenProvider
        self.eventHandler = eventHandler
        let device = ODAudioDevice()
        self.audioDevice = device
        let encoder = RTCVideoEncoderFactoryH264()
        let decoder = RTCVideoDecoderFactoryH264()
        self.factory = ODCreatePeerConnectionFactory(device, encoder, decoder)
        self.videoSource = factory.videoSource(forScreenCast: true)
        self.videoCapturer = RTCVideoCapturer(delegate: videoSource)
        self.microphoneInput = LiveMicrophoneInput(device: device)
    }

    deinit {
        closeResources(emit: false)
    }

    public struct Diagnostics: Sendable {
        public let videoFramesPushed: Int
        public let messagesReceived: Int
        public let audioQueuedFrames: Int
        public let audioDeliveredFrames: Int
        public let audioDroppedFrames: Int
    }

    public var isDataChannelOpen: Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return dataChannel?.readyState == .open && !stopped
    }

    public var connectionState: LiveConnectionState {
        stateLock.lock()
        defer { stateLock.unlock() }
        return lastConnectionState
    }

    private func withStateLock<T>(_ body: () -> T) -> T {
        stateLock.lock()
        defer { stateLock.unlock() }
        return body()
    }

    @discardableResult
    public func start() async throws -> String {
        let alreadyStarted = withStateLock { () -> Bool in
            if started { return true }
            started = true
            stopped = false
            return false
        }
        if alreadyStarted {
            throw LiveWebRTCError.alreadyStarted
        }

        do {
            let token = try await tokenProvider(false)
            try Task.checkCancellation()
            audioDevice.reset()
            microphoneInput.reset()
            iceGathering.reset()
            dataChannelReady.reset()

            let config = RTCConfiguration()
            config.sdpSemantics = .unifiedPlan
            config.iceServers = []
            config.iceCandidatePoolSize = 0
            config.continualGatheringPolicy = .gatherOnce
            config.bundlePolicy = .maxBundle
            config.rtcpMuxPolicy = .require

            let constraints = RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil)
            let peerDelegate = PeerDelegate(session: self)
            self.peerDelegate = peerDelegate
            guard let peer = factory.peerConnection(with: config, constraints: constraints, delegate: peerDelegate) else {
                throw LiveWebRTCError.connectionFailed("Could not create a peer connection.")
            }
            peerConnection = peer

            videoSource.adaptOutputFormat(
                toWidth: Int32(configuration.videoWidth),
                height: Int32(configuration.videoHeight),
                fps: Int32(configuration.videoFPS)
            )
            let videoTrack = factory.videoTrack(with: videoSource, trackId: "opendive-video")
            guard let videoSender = peer.add(videoTrack, streamIds: ["opendive"]) else {
                throw LiveWebRTCError.connectionFailed("Could not add the video track.")
            }

            let audioConstraints = RTCMediaConstraints(
                mandatoryConstraints: nil,
                optionalConstraints: [
                    "googEchoCancellation": "false",
                    "googAutoGainControl": "false",
                    "googNoiseSuppression": "false",
                    "googHighpassFilter": "false",
                ]
            )
            let audioSource = factory.audioSource(with: audioConstraints)
            let audioTrack = factory.audioTrack(with: audioSource, trackId: "opendive-audio")
            guard peer.add(audioTrack, streamIds: ["opendive"]) != nil else {
                throw LiveWebRTCError.connectionFailed("Could not add the audio track.")
            }

            let channelConfiguration = RTCDataChannelConfiguration()
            channelConfiguration.isNegotiated = true
            channelConfiguration.channelId = 0
            channelConfiguration.isOrdered = true
            guard let channel = peer.dataChannel(forLabel: "", configuration: channelConfiguration) else {
                throw LiveWebRTCError.dataChannelFailed
            }
            let channelDelegate = DataChannelDelegate(session: self)
            self.dataChannelDelegate = channelDelegate
            channel.delegate = channelDelegate
            dataChannel = channel

            let offer = try await createOffer(on: peer)
            try await setLocalDescription(offer, on: peer)
            let gathering = await iceGathering.wait(timeout: 10)
            switch gathering {
            case .signaled:
                break
            case .timedOut:
                throw LiveWebRTCError.iceGatheringFailed("Timed out gathering network candidates.")
            case .failed(let message):
                throw LiveWebRTCError.iceGatheringFailed(message)
            }
            try Task.checkCancellation()
            guard let localSDP = peer.localDescription?.sdp, !localSDP.isEmpty else {
                throw LiveWebRTCError.localDescriptionFailed("The local description is empty.")
            }
            let body = try LiveSessionRequest(offerSDP: localSDP, context: configuration.context).encoded()
            let answer: SignalingResponse
            do {
                answer = try await signal(body: body, token: token)
            } catch LiveWebRTCError.unauthorized {
                Self.log.notice("Session request unauthorized; refreshing the token and retrying once")
                let refreshed = try await tokenProvider(true)
                answer = try await signal(body: body, token: refreshed)
            }
            guard let remoteSDP = answer.transport?.sdp, !remoteSDP.isEmpty else {
                throw LiveWebRTCError.invalidAnswer
            }
            try await setRemoteDescription(RTCSessionDescription(type: .answer, sdp: remoteSDP), on: peer)
            configureVideoSender(videoSender, on: peer)

            let ready = await dataChannelReady.wait(timeout: 12)
            switch ready {
            case .signaled:
                break
            case .timedOut:
                throw LiveWebRTCError.connectionTimedOut
            case .failed(let message):
                throw LiveWebRTCError.connectionFailed(message)
            }
            return answer.session?.id ?? ""
        } catch {
            stop()
            throw error
        }
    }

    public func stop() {
        closeResources(emit: true)
    }

    /// Sends a client message in order on the data channel and returns its event id.
    @discardableResult
    public func send(_ message: LiveClientMessage) throws -> String {
        let eventID = LiveClientMessage.makeEventID()
        try sendRaw(try message.encoded(eventID: eventID))
        return eventID
    }

    public func sendRaw(_ data: Data) throws {
        guard let channel = currentDataChannel(), channel.readyState == .open else {
            throw LiveWebRTCError.dataChannelClosed
        }
        let buffer = RTCDataBuffer(data: data, isBinary: false)
        guard channel.sendData(buffer) else {
            throw LiveWebRTCError.dataChannelClosed
        }
    }

    /// What the peer connection has actually sent, from WebRTC's stats report.
    public func mediaReport() async -> String {
        await mediaStats().summary
    }

    public struct MediaStats: Sendable {
        public let summary: String
        public let framesEncoded: Int?
    }

    public func mediaStats() async -> MediaStats {
        guard let peer = withStateLock({ peerConnection }) else {
            return MediaStats(summary: "no peer connection", framesEncoded: nil)
        }
        return await withCheckedContinuation { continuation in
            peer.statistics { report in
                let entries = report.statistics.values.map { stats in
                    LiveMediaStatistics.Entry(
                        type: stats.type,
                        values: stats.values.mapValues { "\($0)" }
                    )
                }
                continuation.resume(returning: MediaStats(
                    summary: LiveMediaStatistics.summary(entries),
                    framesEncoded: LiveMediaStatistics.framesEncoded(entries)
                ))
            }
        }
    }

    public func diagnostics() -> Diagnostics {
        diagnosticsLock.lock()
        let video = videoFramesPushed
        let messages = messagesReceived
        diagnosticsLock.unlock()
        return Diagnostics(
            videoFramesPushed: video,
            messagesReceived: messages,
            audioQueuedFrames: Int(audioDevice.queuedFrames),
            audioDeliveredFrames: Int(audioDevice.deliveredFrames),
            audioDroppedFrames: Int(audioDevice.droppedFrames)
        )
    }

    public func pushVideoFrame(_ pixelBuffer: CVPixelBuffer, timestampNs: Int64) {
        stateLock.lock()
        let active = started && !stopped
        stateLock.unlock()
        guard active else { return }
        let buffer = RTCCVPixelBuffer(pixelBuffer: pixelBuffer)
        let frame = RTCVideoFrame(buffer: buffer, rotation: ._0, timeStampNs: timestampNs)
        videoSource.capturer(videoCapturer, didCapture: frame)
        diagnosticsLock.lock()
        videoFramesPushed += 1
        let first = !loggedFirstVideo
        if first { loggedFirstVideo = true }
        diagnosticsLock.unlock()
        if first { Self.log.info("Live video feed active") }
    }

    public func enqueueMicrophone(samples: [Float], sampleRate: Double) {
        microphoneInput.enqueue(samples, sampleRate: sampleRate)
        diagnosticsLock.lock()
        let first = !loggedFirstAudio
        if first { loggedFirstAudio = true }
        diagnosticsLock.unlock()
        if first { Self.log.info("Live microphone feed active") }
    }

    public func setMicrophoneMuted(_ muted: Bool) {
        microphoneInput.setMuted(muted)
    }

    public var microphoneFramesDropped: Int {
        Int(audioDevice.droppedFrames)
    }

    fileprivate func handlePeerConnectionState(_ state: RTCPeerConnectionState) {
        let mapped: LiveConnectionState
        switch state {
        case .new, .connecting:
            mapped = .connecting
        case .connected:
            mapped = .connected
        case .disconnected:
            mapped = .disconnected
        case .failed:
            mapped = .failed
            dataChannelReady.fail("WebRTC connection failed.")
            iceGathering.fail("WebRTC connection failed.")
        case .closed:
            mapped = .closed
            dataChannelReady.fail("WebRTC connection closed.")
            iceGathering.fail("WebRTC connection closed.")
        @unknown default:
            mapped = .connecting
        }
        stateLock.lock()
        let changed = lastConnectionState != mapped
        lastConnectionState = mapped
        stateLock.unlock()
        if changed {
            emit(.state(mapped))
        }
        if mapped == .failed || mapped == .closed {
            emit(.failed("WebRTC connection \(mapped.rawValue)."))
        }
    }

    fileprivate func handleIceGatheringState(_ state: RTCIceGatheringState) {
        if state == .complete {
            iceGathering.signal()
        }
    }

    fileprivate func handleDataChannelState(_ state: RTCDataChannelState, channel: RTCDataChannel) {
        guard channel.channelId == 0 else { return }
        switch state {
        case .open:
            dataChannelReady.signal()
            emit(.dataChannelOpened)
        case .closed:
            dataChannelReady.fail("The session data channel closed.")
            emit(.failed("The session data channel closed."))
        default:
            break
        }
    }

    fileprivate func handleDataChannelMessage(_ data: Data) {
        diagnosticsLock.lock()
        messagesReceived += 1
        let first = !loggedFirstMessage
        if first { loggedFirstMessage = true }
        diagnosticsLock.unlock()
        if first { Self.log.info("Live data channel active") }
        emit(.message(data))
    }

    fileprivate func handleRemoteDataChannelOpened(_ channel: RTCDataChannel) {
        guard channel.channelId == 0 else { return }
        dataChannelReady.signal()
    }

    private func currentDataChannel() -> RTCDataChannel? {
        stateLock.lock()
        defer { stateLock.unlock() }
        return dataChannel
    }

    private func emit(_ event: LiveSessionEvent) {
        let handler = eventHandler
        eventQueue.async {
            handler(event)
        }
    }

    private func closeResources(emit emitEvent: Bool) {
        stateLock.lock()
        if stopped && started {
            stateLock.unlock()
            return
        }
        stopped = true
        let channel = dataChannel
        let peer = peerConnection
        let wasStarted = started
        dataChannel = nil
        peerConnection = nil
        dataChannelDelegate = nil
        peerDelegate = nil
        dataChannelReady.fail("The session stopped.")
        iceGathering.fail("The session stopped.")
        stateLock.unlock()

        channel?.close()
        peer?.close()
        audioDevice.reset()
        microphoneInput.reset()
        if emitEvent && wasStarted {
            emit(.state(.closed))
        }
    }

    private func createOffer(on peer: RTCPeerConnection) async throws -> RTCSessionDescription {
        try await withCheckedThrowingContinuation { continuation in
            peer.offer(for: RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil)) { description, error in
                if let error {
                    continuation.resume(throwing: LiveWebRTCError.offerFailed(error.localizedDescription))
                } else if let description {
                    continuation.resume(returning: description)
                } else {
                    continuation.resume(throwing: LiveWebRTCError.offerFailed("The offer was empty."))
                }
            }
        }
    }

    private func setLocalDescription(_ description: RTCSessionDescription, on peer: RTCPeerConnection) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            peer.setLocalDescription(description) { error in
                if let error {
                    continuation.resume(throwing: LiveWebRTCError.localDescriptionFailed(error.localizedDescription))
                } else {
                    continuation.resume()
                }
            }
        }
    }

    private func setRemoteDescription(_ description: RTCSessionDescription, on peer: RTCPeerConnection) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            peer.setRemoteDescription(description) { error in
                if let error {
                    continuation.resume(throwing: LiveWebRTCError.remoteDescriptionFailed(error.localizedDescription))
                } else {
                    continuation.resume()
                }
            }
        }
    }

    private func configureVideoSender(_ sender: RTCRtpSender, on peer: RTCPeerConnection) {
        let parameters = sender.parameters
        if let encoding = parameters.encodings.first {
            encoding.minBitrateBps = NSNumber(value: configuration.minBitrateBps)
            encoding.maxBitrateBps = NSNumber(value: configuration.maxBitrateBps)
            encoding.maxFramerate = NSNumber(value: configuration.videoFPS)
            encoding.isActive = true
            sender.parameters = parameters
        }
        _ = peer.setBweMinBitrateBps(
            NSNumber(value: configuration.minBitrateBps),
            currentBitrateBps: NSNumber(value: configuration.currentBitrateBps),
            maxBitrateBps: NSNumber(value: configuration.maxBitrateBps)
        )
    }

    private struct SignalingResponse: Decodable {
        struct Session: Decodable { let id: String? }
        struct Transport: Decodable { let type: String?; let sdp: String? }
        struct ServiceError: Decodable { let message: String?; let type: String?; let code: String?; let param: String? }
        let session: Session?
        let transport: Transport?
        let error: ServiceError?
    }

    private func signal(body: Data, token: String) async throws -> SignalingResponse {
        var request = URLRequest(url: configuration.signalingURL)
        request.httpMethod = "POST"
        request.httpBody = body
        request.timeoutInterval = 45
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("OpenDive/0.1.1 (macOS)", forHTTPHeaderField: "User-Agent")

        let sessionConfiguration = URLSessionConfiguration.ephemeral
        sessionConfiguration.timeoutIntervalForRequest = 45
        sessionConfiguration.timeoutIntervalForResource = 60
        sessionConfiguration.httpCookieStorage = nil
        sessionConfiguration.urlCache = nil
        let session = URLSession(configuration: sessionConfiguration)
        defer { session.finishTasksAndInvalidate() }

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw LiveWebRTCError.connectionFailed("Could not reach the session service.")
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let decoded = try? JSONDecoder().decode(SignalingResponse.self, from: data)
        if status == 401 || status == 403 {
            throw LiveWebRTCError.unauthorized
        }
        guard (200..<300).contains(status) else {
            let message = decoded?.error?.message ?? "The session request was rejected."
            throw LiveWebRTCError.signalingFailed(status: status, message: message)
        }
        if let answer = decoded, answer.error == nil {
            return answer
        }
        if let message = decoded?.error?.message {
            throw LiveWebRTCError.signalingFailed(status: status, message: message)
        }
        throw LiveWebRTCError.invalidAnswer
    }
}

private final class LiveMicrophoneInput: @unchecked Sendable {
    private let device: ODAudioDevice
    private let lock = NSLock()
    private var resampler = StreamingResampler(inputRate: 48_000, outputRate: 48_000)
    private var inputRate: Double = 48_000
    private var muted = false

    init(device: ODAudioDevice) {
        self.device = device
    }

    func reset() {
        lock.lock()
        resampler = StreamingResampler(inputRate: 48_000, outputRate: 48_000)
        inputRate = 48_000
        lock.unlock()
        device.reset()
    }

    func setMuted(_ value: Bool) {
        lock.lock()
        muted = value
        lock.unlock()
    }

    func enqueue(_ samples: [Float], sampleRate: Double) {
        guard !samples.isEmpty, sampleRate > 0 else { return }
        lock.lock()
        if sampleRate != inputRate {
            inputRate = sampleRate
            resampler = StreamingResampler(inputRate: sampleRate, outputRate: 48_000)
        }
        let wasMuted = muted
        let output = resampler.process(samples)
        lock.unlock()
        guard !output.isEmpty else { return }

        var interleaved = [Int16](repeating: 0, count: output.count * 2)
        if !wasMuted {
            for (index, sample) in output.enumerated() {
                let clamped = min(max(sample, -1), 1)
                let value = Int16((clamped * 32_767).rounded())
                interleaved[index * 2] = value
                interleaved[index * 2 + 1] = value
            }
        }
        interleaved.withUnsafeBufferPointer { buffer in
            guard let pointer = buffer.baseAddress else { return }
            device.enqueueRecordedPCM(pointer, frames: UInt(output.count))
        }
    }
}

private final class PeerDelegate: NSObject, RTCPeerConnectionDelegate, @unchecked Sendable {
    weak var session: LiveWebRTCSession?

    init(session: LiveWebRTCSession) {
        self.session = session
    }

    func peerConnection(_ peerConnection: RTCPeerConnection, didChange stateChanged: RTCSignalingState) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didAdd stream: RTCMediaStream) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didRemove stream: RTCMediaStream) {}
    func peerConnectionShouldNegotiate(_ peerConnection: RTCPeerConnection) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didChange newState: RTCIceConnectionState) {
        if newState == .failed {
            session?.handlePeerConnectionState(.failed)
        }
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didChange newState: RTCIceGatheringState) {
        session?.handleIceGatheringState(newState)
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didGenerate candidate: RTCIceCandidate) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didRemove candidates: [RTCIceCandidate]) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didOpen dataChannel: RTCDataChannel) {
        session?.handleRemoteDataChannelOpened(dataChannel)
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didChange newState: RTCPeerConnectionState) {
        session?.handlePeerConnectionState(newState)
    }
}

private final class DataChannelDelegate: NSObject, RTCDataChannelDelegate, @unchecked Sendable {
    weak var session: LiveWebRTCSession?

    init(session: LiveWebRTCSession) {
        self.session = session
    }

    func dataChannelDidChangeState(_ dataChannel: RTCDataChannel) {
        session?.handleDataChannelState(dataChannel.readyState, channel: dataChannel)
    }

    func dataChannel(_ dataChannel: RTCDataChannel, didReceiveMessageWith buffer: RTCDataBuffer) {
        session?.handleDataChannelMessage(Data(buffer.data))
    }
}

private final class AsyncSignal: @unchecked Sendable {
    enum Outcome: Sendable {
        case signaled
        case timedOut
        case failed(String)
    }

    private let lock = NSLock()
    private let timerQueue = DispatchQueue(label: "ai.opendive.live.signal")
    private var signaled = false
    private var waiter: CheckedContinuation<Outcome, Never>?
    private var timer: DispatchSourceTimer?

    func reset() {
        lock.lock()
        signaled = false
        timer?.cancel()
        timer = nil
        lock.unlock()
    }

    func signal() {
        lock.lock()
        if signaled {
            lock.unlock()
            return
        }
        signaled = true
        if let waiter {
            self.waiter = nil
            timer?.cancel()
            timer = nil
            lock.unlock()
            waiter.resume(returning: .signaled)
        } else {
            lock.unlock()
        }
    }

    func fail(_ message: String) {
        lock.lock()
        if let waiter {
            self.waiter = nil
            timer?.cancel()
            timer = nil
            signaled = true
            lock.unlock()
            waiter.resume(returning: .failed(message))
        } else {
            signaled = true
            lock.unlock()
        }
    }

    func wait(timeout: TimeInterval) async -> Outcome {
        await withCheckedContinuation { continuation in
            lock.lock()
            if signaled {
                lock.unlock()
                continuation.resume(returning: .signaled)
                return
            }
            waiter = continuation
            let source = DispatchSource.makeTimerSource(queue: timerQueue)
            source.schedule(deadline: .now() + timeout)
            source.setEventHandler { [weak self] in self?.timeOut() }
            timer = source
            source.resume()
            lock.unlock()
        }
    }

    private func timeOut() {
        lock.lock()
        guard let continuation = waiter else {
            lock.unlock()
            return
        }
        waiter = nil
        timer?.cancel()
        timer = nil
        lock.unlock()
        continuation.resume(returning: .timedOut)
    }
}
