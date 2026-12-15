import Testing
@testable import OpenDiveCore

@Suite("Session controls")
struct SessionControlsTests {
    @Test func preparationCanBeCancelledFromTheMenu() {
        #expect(Phase.window.menuAction(hasRunner: false) == .start)
        #expect(Phase.window.menuAction(hasRunner: true) == .cancelPreparation)
    }

    @Test func liveSessionsKeepStopAndHiddenWindowsCanReopen() {
        #expect(Phase.toBar.menuAction(hasRunner: true) == .stop)
        #expect(Phase.bar.menuAction(hasRunner: true) == .stop)
        #expect(Phase.toWindow.menuAction(hasRunner: false) == nil)
        #expect(Phase.hidden.menuAction(hasRunner: false) == .reopen)
    }

    @Test func closingSettingsYieldsOnlyDuringAnActiveSessionWithoutAKeyWindow() {
        #expect(Phase.bar.shouldYieldAfterSettings(isActive: true, hasKeyWindow: false))
        #expect(!Phase.bar.shouldYieldAfterSettings(isActive: false, hasKeyWindow: false))
        #expect(!Phase.bar.shouldYieldAfterSettings(isActive: true, hasKeyWindow: true))
        for phase in [Phase.hidden, .window, .toWindow, .toBar] {
            #expect(!phase.shouldYieldAfterSettings(isActive: true, hasKeyWindow: false))
        }
    }
}
