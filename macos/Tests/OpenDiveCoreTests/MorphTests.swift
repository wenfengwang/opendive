import Testing
@testable import OpenDiveCore

@Suite("Session transitions")
struct MorphTests {
    @Test func startingAcknowledgesPressFor100msThenHoldsFor150ms() {
        #expect(Morph.pressDuration == 0.1)
        #expect(Morph.startDelay == 0.25)
        #expect(Morph.crossfadeDuration > 0)
    }

    @Test func delayedStartCannotReopenTheBarAfterStop() {
        var machine = SessionMachine()
        machine.start()
        machine.stop()
        machine.finishTransition(from: .toBar)
        #expect(machine.phase == .toWindow)
        machine.finishTransition(from: .toWindow)
        #expect(machine.phase == .window)
    }

    @Test func interruptedReturnCannotDismissANewSession() {
        var machine = SessionMachine()
        machine.start()
        machine.stop()
        machine.start()
        machine.finishTransition(from: .toWindow)
        #expect(machine.phase == .toBar)
        machine.finishTransition(from: .toBar)
        #expect(machine.phase == .bar)
    }
}
