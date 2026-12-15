import Testing
@testable import OpenDiveCore

@MainActor
struct InputFocusTests {
    @MainActor
    private final class Desktop {
        var pid: Int32? = 17
        var element: String? = "first"
        var lookups = 0

        func focus() throws -> InputFocus<String> {
            try InputFocus(foreground: { self.pid }, target: {
                self.lookups += 1
                return self.element
            })
        }
    }

    @Test func abortsWhenAppOrRequiredElementIsUnavailable() throws {
        let desktop = Desktop()
        desktop.pid = nil
        #expect(throws: InputFocusChanged.self) { try desktop.focus() }
        #expect(desktop.lookups == 0)
        desktop.pid = 17
        desktop.element = nil
        #expect(throws: InputFocusChanged.self) { try desktop.focus() }
        desktop.element = "first"
        let focus = try desktop.focus()
        desktop.element = nil
        #expect(throws: InputFocusChanged.self) { try focus.requireTarget() }
    }

    @Test func motionOnlyChecksForegroundAndMouseDownRechecksTheOriginalTarget() throws {
        let desktop = Desktop()
        let focus = try desktop.focus()
        for _ in 0..<16 { try focus.requireForeground() }
        #expect(desktop.lookups == 1)
        try focus.requireTarget()
        desktop.element = "new button"
        #expect(throws: InputFocusChanged.self) { try focus.requireTarget() }
        desktop.pid = 23
        #expect(throws: InputFocusChanged.self) { try focus.requireForeground() }
        #expect(throws: InputFocusChanged.self) { try focus.requireTarget() }
        #expect(desktop.lookups == 3)
    }

    @Test func onlyOriginalFieldGetsTypingChunks() throws {
        let desktop = Desktop()
        let focus = try desktop.focus()
        var typed = [TypingChunk]()
        #expect(throws: InputFocusChanged.self) {
            for chunk in TypingPlan.chunks("firstsecond", maxUnits: 5) {
                try focus.requireTarget()
                typed.append(chunk)
                desktop.element = "second field"
            }
        }
        #expect(typed == [.text("first")])
    }

    @Test func fieldIdentityComesFromObservationNotTheFirstKeystroke() throws {
        let desktop = Desktop()
        let observed = try desktop.focus()
        #expect(try observed.requireTarget() == "first")
        desktop.element = "retargeted"
        #expect(throws: InputFocusChanged.self) { try observed.requireTarget() }
        desktop.element = nil
        #expect(throws: InputFocusChanged.self) { try observed.requireTarget() }
    }

    @Test func cancellationDuringLookupCannotAuthorizeTheFirstKeystroke() async {
        let desktop = Desktop()
        let task = Task { @MainActor in
            let observed = try InputFocus(foreground: { desktop.pid }, target: {
                desktop.lookups += 1
                if desktop.lookups == 2 { withUnsafeCurrentTask { $0?.cancel() } }
                return desktop.element
            })
            _ = try observed.requireTarget()
            Issue.record("Used a field from a cancelled observation")
        }
        await #expect(throws: CancellationError.self) { try await task.value }
    }

    @Test func foregroundChangeDuringAnElementLookupAborts() throws {
        let desktop = Desktop()
        let focus = try InputFocus(foreground: { desktop.pid }, target: {
            desktop.lookups += 1
            if desktop.lookups == 2 { desktop.pid = 22 }
            return desktop.element
        })
        #expect(throws: InputFocusChanged.self) { try focus.requireTarget() }
    }

    @Test func movingWithoutAnElementStillStopsAtAppSwitch() throws {
        let desktop = Desktop()
        let focus = try InputFocus<String>(foreground: { desktop.pid })
        try focus.requireForeground()
        #expect(throws: InputFocusChanged.self) { try focus.requireTarget() }
        desktop.pid = nil
        #expect(throws: InputFocusChanged.self) { try focus.requireForeground() }
    }

    @Test func appSwitchDuringTheInitialLookupDoesNotCaptureTheNewApp() throws {
        let desktop = Desktop()
        #expect(throws: InputFocusChanged.self) {
            try InputFocus(foreground: { desktop.pid }, target: {
                desktop.pid = 41
                return desktop.element
            })
        }
    }
}
