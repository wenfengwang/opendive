import Foundation
import os

/// Keep Stop available throughout capture. The launcher must finish returning before
/// a startup error opens Settings, or the launcher can take key-window status back.
@MainActor
package enum SessionStartup {
    /// Dispatch queues don't inherit Swift task cancellation. Check again on the
    /// device queue before setup and at hardware boundaries during setup.
    nonisolated package static func onDeviceQueue(
        _ queue: DispatchQueue, start: @escaping @Sendable (_ checkCancellation: () throws -> Void) throws -> Void
    ) async throws {
        let cancelled = OSAllocatedUnfairLock(initialState: false)
        try await withTaskCancellationHandler {
            try Task.checkCancellation()
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                queue.async {
                    func check() throws {
                        if cancelled.withLock({ $0 }) { throw CancellationError() }
                    }
                    do {
                        try check()
                        try start(check)
                        continuation.resume()
                    } catch {
                        continuation.resume(throwing: error)
                    }
                }
            }
        } onCancel: {
            cancelled.withLock { $0 = true }
        }
    }

    private struct BarUnavailable: LocalizedError {
        var errorDescription: String? { "OpenDive couldn’t show the session bar. Try starting again." }
    }

    package static func run(
        prepare: () async throws -> Void,
        showBar: () async -> Bool,
        startCapture: () async throws -> Void,
        restoreLauncher: () async -> Bool,
        showError: (Error) -> Void
    ) async {
        do {
            try Task.checkCancellation()
            try await prepare()
            try Task.checkCancellation()
            let visible = await showBar()
            try Task.checkCancellation()
            guard visible else { throw BarUnavailable() }
            try await startCapture()
        } catch {
            // Stop cancels this task. Recovery also calls Stop, so after recovery use
            // the launcher's current state to decide if the error still belongs here.
            guard !Task.isCancelled, await restoreLauncher() else { return }
            showError(error)
        }
    }
}
