import Foundation
import Testing
@testable import OpenDiveCore

@MainActor
struct SessionStartupTests {
    @Test func cancelledDeviceStartSkipsQueuedWork() async {
        let queue = DispatchQueue(label: "test.startup.cancelled")
        let task = Task {
            withUnsafeCurrentTask { $0?.cancel() }
            try await SessionStartup.onDeviceQueue(queue) { _ in
                Issue.record("A cancelled device start reached the queue")
            }
        }
        await #expect(throws: CancellationError.self) { try await task.value }
    }

    @Test func stopWhileConfiguringPreventsHardwareStart() async {
        let queue = DispatchQueue(label: "test.startup.configuring")
        let ready = AsyncStream<Void>.makeStream()
        let resume = DispatchSemaphore(value: 0)
        let task = Task {
            defer { ready.continuation.finish() }
            try await SessionStartup.onDeviceQueue(queue) { checkCancellation in
                ready.continuation.yield()
                guard resume.wait(timeout: .now() + 3) == .success else {
                    Issue.record("The test did not release the simulated device")
                    return
                }
                try checkCancellation()
                Issue.record("Started the simulated microphone after Stop")
            }
        }
        for await _ in ready.stream { break }
        task.cancel()
        resume.signal()
        await #expect(throws: CancellationError.self) { try await task.value }
    }

    @Test func captureStartsOnlyAfterTheBarIsVisible() async {
        var steps: [String] = []
        await SessionStartup.run(
            prepare: { steps.append("prepare") },
            showBar: {
                steps.append("press")
                await Task.yield()
                steps.append("visible")
                return true
            },
            startCapture: { steps.append("capture") },
            restoreLauncher: { steps.append("restore"); return true },
            showError: { _ in steps.append("error") })
        #expect(steps == ["prepare", "press", "visible", "capture"])
    }

    @Test func stopDuringPreparationOrTheBarTransitionNeverStartsDevices() async {
        for stopDuringPreparation in [true, false] {
            var steps: [String] = []
            let task = Task { @MainActor in
                await SessionStartup.run(
                    prepare: {
                        steps.append("prepare")
                        if stopDuringPreparation { withUnsafeCurrentTask { $0?.cancel() } }
                    },
                    showBar: {
                        steps.append("press")
                        withUnsafeCurrentTask { $0?.cancel() }
                        return true
                    },
                    startCapture: { steps.append("capture") },
                    restoreLauncher: { steps.append("restore"); return true },
                    showError: { _ in steps.append("error") })
            }
            await task.value
            #expect(steps == (stopDuringPreparation ? ["prepare"] : ["prepare", "press"]))
        }
    }

    @Test func hiddenBarCannotStartCapture() async {
        var steps: [String] = []
        await SessionStartup.run(
            prepare: {},
            showBar: { false },
            startCapture: { steps.append("capture") },
            restoreLauncher: { steps.append("restore"); return true },
            showError: { _ in steps.append("error") })
        #expect(steps == ["restore", "error"])
    }

    @Test func failedPreparationLeavesCaptureOffAndReportsTheOriginalError() async {
        var steps: [String] = []
        await SessionStartup.run(
            prepare: { throw ToolError("permission denied") },
            showBar: { steps.append("bar"); return true },
            startCapture: { steps.append("capture") },
            restoreLauncher: { steps.append("cleanup"); return true },
            showError: { steps.append($0.localizedDescription) })
        #expect(steps == ["cleanup", "permission denied"])
    }

    @Test func failedStartupWaitsForLauncherAndSuppressesErrorsForReplacedSessions() async {
        let queue = DispatchQueue(label: "test.startup.failure")
        for stillCurrent in [true, false] {
            var steps: [String] = []
            let task = Task { @MainActor in
                await SessionStartup.run(
                    prepare: {},
                    showBar: { true },
                    startCapture: {
                        try await SessionStartup.onDeviceQueue(queue) { _ in
                            throw ToolError("device unavailable")
                        }
                    },
                    restoreLauncher: {
                        // Returning to the launcher cancels the original startup task.
                        withUnsafeCurrentTask { $0?.cancel() }
                        await Task.yield()
                        steps.append("launcher")
                        return stillCurrent
                    },
                    showError: { steps.append($0.localizedDescription) })
            }
            await task.value
            #expect(steps == (stillCurrent ? ["launcher", "device unavailable"] : ["launcher"]))
        }
    }
}
