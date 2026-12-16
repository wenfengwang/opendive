import Foundation
import OpenDiveCore
import os

/// Sends each service event to the part of the session that handles it.
@MainActor
final class LiveEventRouter {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live")

    var onReady: (() -> Void)?
    var onFailure: ((String) -> Void)?
    var onNotice: ((String) -> Void)?
    var onResult: ((LiveCommandResult) -> Void)?

    private let presenter: LiveReplyPresenter
    private let pipeline: LiveActionPipeline
    private let overlay: LiveOverlay
    private var speech = LiveSpeechExtractor()

    init(presenter: LiveReplyPresenter, pipeline: LiveActionPipeline, overlay: LiveOverlay) {
        self.presenter = presenter
        self.pipeline = pipeline
        self.overlay = overlay
    }

    func reset() {
        speech.reset()
    }

    func route(_ data: Data) {
        guard let event = try? LiveServerEvent.decode(data) else {
            Self.log.error("Could not decode a live session event: \(Self.rawText(data), privacy: .public)")
            return
        }
        if event.needsRawCapture {
            Self.log.info("Raw server event: \(Self.rawText(data), privacy: .public)")
        }
        Self.log.info("Server event: \(Self.describe(event), privacy: .public)")
        switch event {
        case .sessionCreated:
            onReady?()
        case .commands:
            for reply in speech.consume(event) {
                presenter.reply(reply.text)
            }
            for id in event.cancelledCommandIDs {
                pipeline.serviceCancelled(id)
            }
            for update in event.readyUpdates {
                if LiveDrawCommand.handles(update.command.type) {
                    draw(update.command, id: update.commandID)
                } else {
                    pipeline.enqueue(update.command, id: update.commandID, capturedAt: update.capturedAt)
                }
            }
        case .serviceError(let error) where error.endsSession:
            onFailure?(error.message)
        case .serviceError(let error):
            Self.log.error("Service rejected a request (\(error.code ?? "", privacy: .public)): \(error.message, privacy: .public)")
            if error.code == "limit_exceeded" { onNotice?(error.message) }
        case .closed(let reason, _):
            onFailure?(reason.map { "The live session ended: \($0)" } ?? "The live session ended.")
        case .labelUpdated, .safetyStarted, .safetyFinished, .accepted, .unknown:
            break
        }
    }

    private func draw(_ command: LiveCommand, id: String?) {
        guard let drawing = LiveDrawCommand(command) else {
            Self.log.error("Ignored a malformed \(command.type, privacy: .public) command")
            if let id { onResult?(LiveCommandResult(commandID: id, status: .failed, code: "invalid_command")) }
            return
        }
        let outcome = overlay.apply(drawing)
        Self.log.info("Drawing \(command.type, privacy: .public): \(String(describing: outcome), privacy: .public)")
        if let id { onResult?(LiveCommandResult(commandID: id, result: outcome)) }
    }

    private static func rawText(_ data: Data) -> String {
        let text = String(decoding: data, as: UTF8.self)
        return text.count > 4000 ? String(text.prefix(4000)) + "…" : text
    }

    private static func describe(_ event: LiveServerEvent) -> String {
        switch event {
        case .sessionCreated: return "session.created"
        case .commands(let updates):
            let parts = updates.map { update -> String in
                let op: String
                switch update.operation {
                case .begin: op = "begin"
                case .delta: op = "delta"
                case .ready: op = "ready"
                case .cancelled: op = "cancelled"
                case .other(let value): op = value
                }
                return "\(op):\(update.command?.type ?? "?")"
            }
            return "computer.commands [\(parts.joined(separator: ", "))]"
        case .labelUpdated: return "computer.label.updated"
        case .safetyStarted: return "computer.safety.started"
        case .safetyFinished(_, let outcome, _, _): return "computer.safety.finished \(outcome ?? "")"
        case .accepted: return "accepted"
        case .serviceError(let error): return "error \(error.code ?? "") \(error.message)"
        case .closed(let reason, _): return "closed \(reason ?? "")"
        case .unknown(let type, _): return "unknown \(type)"
        }
    }
}
