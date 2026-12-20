import Foundation
import os

@MainActor
package protocol LiveActionExecuting: AnyObject {
    func perform(_ command: LiveComputerCommand) async -> LiveInputResult
    func cancel()
}

/// Runs a live session's commands one at a time through the action gate and the input executor,
/// and produces exactly one result for every command the service issued with an id.
///
/// Taking the mouse or keyboard does not clear the queue: commands that reach the gate while the
/// user is in control, or that were decided from a frame older than the user's release, are
/// skipped, so nothing from before the interruption is replayed. Likewise a click or drag decided
/// from a frame older than the last change to the overlay's drawings is skipped as stale.
@MainActor
package final class LiveActionPipeline {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live-actions")

    package var onResult: ((LiveCommandResult) -> Void)?
    package var onEndRequested: (() -> Void)?
    package var recorder: SessionRecorder?
    package var frames: SessionFrameRecorder?

    private let executor: any LiveActionExecuting
    private let confirmationMode: LiveConfirmationMode
    private var gate = LiveActionGate()
    private(set) var consumer: Task<Void, Never>?
    private var action: Task<Void, Never>?
    private var continuation: AsyncStream<(commandID: String?, command: LiveComputerCommand, capturedAt: Date?)>.Continuation?

    package init(executor: any LiveActionExecuting, confirmationMode: LiveConfirmationMode) {
        self.executor = executor
        self.confirmationMode = confirmationMode
    }

    package func start() {
        guard consumer == nil else { return }
        gate.reset()
        let (stream, continuation) = AsyncStream.makeStream(
            of: (commandID: String?, command: LiveComputerCommand, capturedAt: Date?).self
        )
        self.continuation = continuation
        consumer = Task { [weak self] in
            for await item in stream {
                guard let self, !Task.isCancelled else { break }
                let action = Task {
                    await self.run(item.command, id: item.commandID, capturedAt: item.capturedAt)
                }
                self.action = action
                await action.value
                guard !Task.isCancelled else { break }
                self.action = nil
            }
        }
    }

    package func stop() {
        continuation?.finish()
        continuation = nil
        consumer?.cancel()
        consumer = nil
        action?.cancel()
        action = nil
        executor.cancel()
        gate.reset()
    }

    /// Drops the commands of a lost connection and keeps the user's takeover state.
    package func connectionReset() {
        let userInControl = gate.userIsInControl
        stop()
        start()
        if userInControl { _ = gate.userTookControl() }
    }

    /// Process the whole batch without yielding the main actor: withdrawals apply to ready
    /// commands in either wire order, before the consumer can start any of them.
    package func receive(
        _ event: LiveServerEvent,
        issued: (String) -> Void,
        draw: (LiveCommand, String?, Date?, LiveJSON?) -> Void
    ) {
        for update in event.readyUpdates {
            if let id = update.commandID { issued(id) }
            if LiveDrawCommand.handles(update.command.type) {
                draw(update.command, update.commandID, update.capturedAt, update.points)
            } else {
                enqueue(update.command, id: update.commandID, capturedAt: update.capturedAt)
            }
        }
        for id in event.cancelledCommandIDs { serviceCancelled(id) }
    }

    private func enqueue(_ command: LiveCommand, id: String?, capturedAt: Date?) {
        guard let parsed = LiveComputerCommand.parse(command) else {
            if let id { finish(LiveCommandResult(commandID: id, notExecuted: command.type), action: command.type) }
            return
        }
        if case .confirm = parsed {
            Self.log.info("Confirmation request answered by mode \(String(describing: self.confirmationMode), privacy: .public)")
        }
        guard let action = parsed.resolvingConfirmation(confirmationMode) else {
            if let id { finish(LiveCommandResult(commandID: id, notExecuted: command.type), action: command.type) }
            return
        }
        guard let continuation, consumer?.isCancelled == false else { return }
        if let id, !action.endsSession, !gate.enqueue(id) { return }
        continuation.yield((id, action, capturedAt))
    }

    private func serviceCancelled(_ id: String) {
        if gate.cancel(id) {
            Self.log.info("Service cancelled the running action")
            action?.cancel()
            executor.cancel()
        }
    }

    package func userTookControl() {
        _ = gate.userTookControl()
        executor.cancel()
    }

    package func userReleasedControl(at date: Date) {
        gate.userReleasedControl(at: date)
    }

    package func drawingsChanged(decidedAt date: Date) {
        gate.drawingsChanged(decidedAt: date)
    }

    package func displaySwitching(to generation: Int) {
        gate.displaySwitching(to: generation)
    }

    package func displayShown(generation: Int, since date: Date) {
        gate.displayShown(generation: generation, since: date)
    }

    private func run(_ command: LiveComputerCommand, id: String?, capturedAt: Date?) async {
        guard let consumer, !Task.isCancelled else { return }
        let started = ContinuousClock.now
        let result: LiveInputResult
        if command.endsSession {
            executor.cancel()
            result = LiveComputerCommand.sessionEndedResult
        } else if let skip = gate.admit(id, capturedAt: capturedAt, pressesPointer: command.pressesPointer) {
            result = .skipped(skip)
        } else {
            result = await executor.perform(command)
            guard !consumer.isCancelled else { return }
            gate.finish(id)
        }
        Self.log.info("Action \(Self.name(of: command), privacy: .public): \(String(describing: result), privacy: .public)")
        defer {
            if command.endsSession {
                consumer.cancel()
                onEndRequested?()
            }
        }
        guard let id else { return }
        let elapsed = started.duration(to: .now).components
        let milliseconds = Double(elapsed.seconds * 1000) + Double(elapsed.attoseconds) / 1e15
        let details = command.recordDetails
        var extra: [String: LiveJSON] = details.meta.merging([
            "duration_ms": .number(milliseconds.rounded()),
            "captured_at": capturedAt.map { .string(Date.ISO8601FormatStyle(includingFractionalSeconds: true).format($0)) } ?? .null,
        ]) { $1 }
        if let frame = capturedAt.flatMap({ frames?.path(closestTo: $0) }) { extra["frame"] = .string(frame) }
        let reply = result == .interrupted && Task.isCancelled
            ? LiveCommandResult(commandID: id, status: .interrupted, code: "cancelled")
            : LiveCommandResult(commandID: id, result: result)
        finish(reply, action: Self.name(of: command), extra: extra, content: details.content)
    }

    private func finish(_ result: LiveCommandResult, action: String, extra: [String: LiveJSON] = [:], content: [String: LiveJSON] = [:]) {
        var meta = result.recordMeta.merging(extra) { $1 }
        meta["action"] = .string(action)
        recorder?.record(SessionEventKind.actionFinished, meta, content: content)
        onResult?(result)
    }

    private static func name(of command: LiveComputerCommand) -> String {
        String(describing: command).prefix { $0 != "(" }.description
    }
}
