import Foundation

/// One synthetic gesture. Only the short event posts share this lock. Focus lookups, sleeps
/// and the physical input tap must never wait for it.
package final class HeldInput<Event: Sendable>: @unchecked Sendable {
    package struct Interrupted: Error {
        package init() {}
    }

    private let lock = NSLock()
    private let interrupted: @Sendable () -> Bool
    private let post: @Sendable (Event) -> Void
    private var releases: [Event] = []
    private var releasedAt: TimeInterval?
    private var finished = false

    package init(interrupted: @escaping @Sendable () -> Bool, post: @escaping @Sendable (Event) -> Void) {
        self.interrupted = interrupted
        self.post = post
    }

    @MainActor
    package func run(_ action: (HeldInput) async throws -> Void) async throws {
        defer { finish() }
        try await withTaskCancellationHandler {
            try Task.checkCancellation()
            try await action(self)
            // The user might have taken over and gone quiet during a stalled final step.
            try lock.withLock { try check() }
        } onCancel: {
            self.finish()
        }
    }

    package func press(_ down: Event, release: Event) throws {
        try lock.withLock {
            try check()
            post(down)
            releases.append(release)
        }
    }

    package func drag(_ move: Event, release: Event) throws {
        try lock.withLock {
            try check()
            guard releases.count == 1 else { throw Interrupted() }
            post(move)
            releases[0] = release
        }
    }

    package func lift() throws {
        try lock.withLock {
            guard !finished, !releases.isEmpty else { throw Interrupted() }
            releaseLast()
        }
    }

    /// May race normal cleanup, task cancellation and a takeover on another queue.
    /// Return the actual final up dispatch time even if another caller won the race.
    @discardableResult
    package func finish(since detection: TimeInterval = 0) -> TimeInterval? {
        lock.withLock {
            finished = true
            while !releases.isEmpty { releaseLast() }
            guard let releasedAt, releasedAt >= detection else { return nil }
            return releasedAt
        }
    }

    private func check() throws {
        try Task.checkCancellation()
        guard !finished, !interrupted() else { throw Interrupted() }
    }

    private func releaseLast() {
        post(releases.removeLast())
        if releases.isEmpty { releasedAt = ProcessInfo.processInfo.systemUptime }
    }
}
