import Testing
@testable import OpenDiveCore

@Suite("Session machine")
struct SessionMachineTests {
    @Test func startsOnTheWindow() {
        let machine = SessionMachine()
        #expect(machine.phase == .window)
        #expect(!machine.isInSession)
    }

    @Test func startShowsTheBar() {
        var machine = SessionMachine()
        let r1 = machine.start()
        #expect(r1)
        #expect(machine.phase == .toBar)
        #expect(machine.isInSession)
        machine.finishTransition(from: .toBar)
        #expect(machine.phase == .bar)
        #expect(machine.isInSession)
    }

    @Test func stopReturnsToTheWindow() {
        var machine = SessionMachine()
        machine.start()
        machine.finishTransition(from: .toBar)
        let r2 = machine.stop()
        #expect(r2)
        #expect(machine.phase == .toWindow)
        #expect(!machine.isInSession)
        machine.finishTransition(from: .toWindow)
        #expect(machine.phase == .window)
    }

    @Test func startAndStopCanInterruptATransition() {
        var machine = SessionMachine()
        machine.start()
        let r3 = machine.stop()
        #expect(r3)
        #expect(machine.phase == .toWindow)
        let r4 = machine.start()
        #expect(r4)
        #expect(machine.phase == .toBar)
    }

    @Test func redundantCommandsAreIgnored() {
        var machine = SessionMachine()
        let r5 = machine.stop()
        #expect(!r5)
        #expect(machine.phase == .window)
        machine.start()
        let r6 = machine.start()
        #expect(!r6)
        machine.finishTransition(from: .toBar)
        let r7 = machine.start()
        #expect(!r7)
        #expect(machine.phase == .bar)
    }

    @Test func closingHidesTheWindowUntilReopened() {
        var machine = SessionMachine()
        let r8 = machine.close()
        #expect(r8)
        #expect(machine.phase == .hidden)
        let r9 = machine.start()
        #expect(!r9)
        let r10 = machine.reopen()
        #expect(r10)
        #expect(machine.phase == .window)
    }

    @Test func aSessionCannotBeClosedLikeAWindow() {
        var machine = SessionMachine()
        machine.start()
        machine.finishTransition(from: .toBar)
        let r11 = machine.close()
        #expect(!r11)
        let r12 = machine.reopen()
        #expect(!r12)
        #expect(machine.phase == .bar)
    }
}
