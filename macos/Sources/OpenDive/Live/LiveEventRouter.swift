import Foundation
import OpenDiveCore
import os

/// Sends each service event to the part of the session that handles it.
@MainActor
final class LiveEventRouter {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live")

    var onReady: (() -> Void)?
    var onFailure: ((String) -> Void)?
    var onConnectionLost: ((String) -> Void)?
    var onNotice: ((String) -> Void)?
    var onResult: ((LiveCommandResult) -> Void)?
    var recorder: SessionRecorder?
    var frames: SessionFrameRecorder?

    private let presenter: LiveReplyPresenter
    private let pipeline: LiveActionPipeline
    private let overlay: LiveOverlay
    private var speech = LiveSpeechExtractor()
    private var commands = LiveCommandLedger()

    init(presenter: LiveReplyPresenter, pipeline: LiveActionPipeline, overlay: LiveOverlay) {
        self.presenter = presenter
        self.pipeline = pipeline
        self.overlay = overlay
    }

    func reset() {
        speech.reset()
        commands.reset()
    }

    /// True once for each command issued on the current connection, whose result may be reported.
    func claim(_ commandID: String) -> Bool {
        commands.resolve(commandID)
    }

    func route(_ data: Data) {
        record(data)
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
                recorder?.record(SessionEventKind.assistantReply, ["command_id": reply.commandID.map(LiveJSON.string) ?? .null],
                                 content: ["text": .string(reply.text)])
                presenter.reply(reply.text)
            }
            for id in event.cancelledCommandIDs {
                pipeline.serviceCancelled(id)
            }
            for update in event.readyUpdates {
                if let id = update.commandID { commands.issued(id) }
                if LiveDrawCommand.handles(update.command.type) {
                    draw(update.command, id: update.commandID, capturedAt: update.capturedAt, points: update.points)
                } else {
                    pipeline.enqueue(update.command, id: update.commandID, capturedAt: update.capturedAt)
                }
            }
        case .serviceError(let error) where error.endsSession:
            recordError(error)
            onConnectionLost?(error.message)
        case .serviceError(let error):
            recordError(error)
            Self.log.error("Service rejected a request (\(error.code ?? "", privacy: .public)): \(error.message, privacy: .public)")
            if error.code == "limit_exceeded" { onNotice?(error.message) }
        case .closed(let reason, _):
            onFailure?(reason.map { "The live session ended: \($0)" } ?? "The live session ended.")
        case .safetyStarted:
            presenter.safetyCheckStarted()
        case .safetyFinished(_, let outcome, let explanation, _):
            Self.log.info("Safety review \(outcome ?? "unknown", privacy: .public)")
            presenter.safetyCheckFinished(notice: LiveSafetyReview.notice(outcome: outcome, explanation: explanation))
        case .labelUpdated(let update):
            let found = changingDrawings(decidedAt: nil) { overlay.update(update) }
            Self.log.info("Label update for \(update.labelID ?? "no id", privacy: .public): \(found ? "applied" : "no drawn label", privacy: .public)")
        case .accepted, .unknown:
            break
        }
    }

    private func draw(_ command: LiveCommand, id: String?, capturedAt: Date?, points: LiveJSON?) {
        guard let drawing = LiveDrawCommand(command, updatePoints: points) else {
            Self.log.error("Ignored a malformed \(command.type, privacy: .public) command")
            if let id { onResult?(LiveCommandResult(commandID: id, status: .failed, code: "invalid_command")) }
            return
        }
        let outcome = changingDrawings(decidedAt: capturedAt) { overlay.apply(drawing) }
        Self.log.info("Drawing \(command.type, privacy: .public): \(String(describing: outcome), privacy: .public)")
        if let id {
            let result = LiveCommandResult(commandID: id, result: outcome)
            var meta = result.recordMeta
            meta["action"] = .string(command.type)
            if let frame = capturedAt.flatMap({ frames?.path(closestTo: $0) }) { meta["frame"] = .string(frame) }
            recorder?.record(SessionEventKind.actionFinished, meta)
            onResult?(result)
        }
    }

    private func changingDrawings<Result>(decidedAt: Date?, _ change: () -> Result) -> Result {
        let before = overlay.drawings
        let result = change()
        if overlay.drawings != before {
            pipeline.drawingsChanged(decidedAt: decidedAt ?? Date())
        }
        return result
    }

    private func record(_ data: Data) {
        guard let recorder else { return }
        let raw = try? JSONDecoder().decode(LiveJSON.self, from: data)
        var meta: [String: LiveJSON] = ["type": raw?.objectValue?["type"] ?? .string("unreadable")]
        if let updates = raw?.objectValue?["updates"]?.arrayValue {
            let summary = updates.compactMap { update -> String? in
                guard let object = update.objectValue else { return nil }
                let op = object["op"]?.stringValue ?? "?"
                return "\(op):\(object["command"]?.objectValue?["type"]?.stringValue ?? "?")"
            }
            meta["commands"] = .string(summary.joined(separator: " "))
        }
        recorder.record(SessionEventKind.serverEvent, meta, content: raw.map { ["event": $0] } ?? [:])
    }

    private func recordError(_ error: LiveServiceError) {
        var meta: [String: LiveJSON] = ["message": .string(error.message)]
        if let code = error.code { meta["code"] = .string(code) }
        if let type = error.type { meta["type"] = .string(type) }
        if let id = error.clientEventID { meta["client_event_id"] = .string(id) }
        meta["ends_session"] = .bool(error.endsSession)
        recorder?.record(SessionEventKind.serviceError, meta)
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
