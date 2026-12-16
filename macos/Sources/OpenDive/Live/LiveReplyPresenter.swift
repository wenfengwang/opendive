import Foundation
import OpenDiveCore
import os

/// Shows and speaks a live session's replies and keeps the session bar's status current.
///
/// Replies that arrive while the user is talking are held until they stop, and dropped if they
/// start talking again. In silent sessions replies are only shown.
@MainActor
final class LiveReplyPresenter {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live")
    private static let thinkingTimeout: Duration = .seconds(12)

    private let panel: PanelController
    private let voice: any SpeechVoice
    private var queue = LiveSpeechQueue()
    private var thinkingReset: Task<Void, Never>?
    private var labelShownAt: TimeInterval?
    private var paused = false

    var speaksReplies = true
    var recorder: SessionRecorder?

    init(panel: PanelController, voice: any SpeechVoice) {
        self.panel = panel
        self.voice = voice
    }

    func connecting() {
        panel.updateStatus("Connecting…")
    }

    func ready() {
        panel.updateStatus(restingStatus)
    }

    func reset() {
        cancelThinkingReset()
        queue.reset()
        labelShownAt = nil
        paused = false
        panel.updateStatus(nil)
        panel.updateLevel(0)
    }

    // MARK: Replies

    func reply(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        panel.updateTranscript(trimmed, isFinal: true)
        guard speaksReplies else {
            cancelThinkingReset()
            panel.updateStatus(restingStatus)
            return
        }
        if labelShownAt == nil || !voice.isSpeaking { labelShownAt = ProcessInfo.processInfo.systemUptime }
        let ready = queue.receive(trimmed)
        if ready.isEmpty {
            Self.log.info("Reply held until the user stops speaking")
        }
        ready.forEach(speak)
    }

    private func speak(_ text: String) {
        cancelThinkingReset()
        panel.updateStatus("Speaking")
        voice.speak(text)
    }

    func voiceStarted(heardAt: TimeInterval) {
        if let shownAt = labelShownAt {
            labelShownAt = nil
            let latency = Int(((heardAt - shownAt) * 1000).rounded())
            Self.log.info("Voice audible \(latency) ms after its label was shown")
            recorder?.record(SessionEventKind.voiceAudible, ["latency_ms": .number(Double(latency))])
        }
        cancelThinkingReset()
        panel.updateStatus("Speaking")
    }

    func voiceFinished() {
        guard !queue.isUserSpeaking, queue.pendingCount == 0 else { return }
        panel.updateStatus(restingStatus)
    }

    // MARK: The user

    func userSpeechStarted(at onset: TimeInterval) {
        cancelThinkingReset()
        panel.updateStatus("Listening")
        queue.userSpeechStarted()
        if voice.isSpeaking { voice.stopSpeaking() }
        voice.acknowledgeSpeechStart(at: onset)
    }

    func userSpeechEnded() {
        let held = queue.userSpeechEnded()
        if held.isEmpty { showThinking() }
        held.forEach(speak)
    }

    func audioInterrupted() {
        queue.interrupted()
        cancelThinkingReset()
        if voice.isSpeaking { voice.stopSpeaking() }
        panel.updateLevel(0)
        panel.updateStatus(restingStatus)
    }

    func microphoneLost(_ error: Error) {
        queue.interrupted()
        cancelThinkingReset()
        panel.updateStatus("Microphone unavailable")
        panel.updateTranscript("Microphone unavailable: \(error.localizedDescription)", isFinal: true)
    }

    func microphoneRestored() {
        panel.updateStatus(restingStatus)
        panel.updateTranscript("Microphone restored", isFinal: true)
    }

    func safetyCheckStarted() {
        cancelThinkingReset()
        panel.updateStatus("Checking an action…")
    }

    func safetyCheckFinished(notice: String?) {
        if let notice { panel.updateTranscript(notice, isFinal: true) }
        panel.updateStatus(restingStatus)
    }

    func notice(_ text: String) {
        panel.updateTranscript(text, isFinal: true)
    }

    func reconnecting() {
        cancelThinkingReset()
        panel.updateStatus("Reconnecting…")
    }

    func noResponse() {
        cancelThinkingReset()
        panel.updateTranscript("No reply from the service yet. Try asking again.", isFinal: true)
        panel.updateStatus(restingStatus)
    }

    func level(_ value: Double) {
        panel.updateLevel(value)
    }

    func userTookControl() {
        paused = true
        cancelThinkingReset()
        panel.updateStatus(restingStatus)
    }

    func userReleasedControl() {
        paused = false
        panel.updateStatus(restingStatus)
    }

    // MARK: Status

    private var restingStatus: String { paused ? "Paused" : "Listening" }

    private func showThinking() {
        guard !paused else { return }
        panel.updateStatus("Thinking…")
        thinkingReset?.cancel()
        thinkingReset = Task { [weak self] in
            try? await Task.sleep(for: Self.thinkingTimeout)
            guard let self, !Task.isCancelled, self.queue.pendingCount == 0, !self.voice.isSpeaking else { return }
            self.panel.updateStatus(self.restingStatus)
        }
    }

    private func cancelThinkingReset() {
        thinkingReset?.cancel()
        thinkingReset = nil
    }
}
