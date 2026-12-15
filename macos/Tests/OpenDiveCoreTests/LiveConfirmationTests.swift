import Testing
@testable import OpenDiveCore

@Suite("Live confirmation mode")
struct LiveConfirmationTests {
    @Test func autoApproveClicksAtTheConfirmedPoint() {
        let confirm = LiveComputerCommand.confirm(milliseconds: 3000, x: LiveAxis(absolute: 10), y: LiveAxis(absolute: 20))
        #expect(confirm.resolvingConfirmation(.autoApprove)
            == .click(button: .left, count: 1, x: LiveAxis(absolute: 10), y: LiveAxis(absolute: 20)))
    }

    @Test func autoApproveWithoutAPointClicksWhereThePointerIs() {
        let confirm = LiveComputerCommand.confirm(milliseconds: 0, x: nil, y: nil)
        #expect(confirm.resolvingConfirmation(.autoApprove) == .click(button: .left, count: 1, x: nil, y: nil))
    }

    @Test func askModeDoesNotActYet() {
        let confirm = LiveComputerCommand.confirm(milliseconds: 3000, x: LiveAxis(absolute: 10), y: LiveAxis(absolute: 20))
        #expect(confirm.resolvingConfirmation(.ask) == nil)
    }

    @Test func cancellingAConfirmationHasNothingToRun() {
        #expect(LiveComputerCommand.cancelConfirmation.resolvingConfirmation(.autoApprove) == nil)
        #expect(LiveComputerCommand.cancelConfirmation.resolvingConfirmation(.ask) == nil)
    }

    @Test func otherCommandsPassThrough() {
        let move = LiveComputerCommand.move(x: LiveAxis(absolute: 1), y: LiveAxis(absolute: 2))
        #expect(move.resolvingConfirmation(.autoApprove) == move)
        #expect(move.resolvingConfirmation(.ask) == move)
    }
}
