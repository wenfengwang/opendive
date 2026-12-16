import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live action record details")
struct LiveActionRecordTests {
    @Test func namedKeysAreDetailsAndCharactersAreContent() {
        let arrow = LiveComputerCommand.press(key: "down", character: nil, modifiers: []).recordDetails
        #expect(arrow.meta == ["key": .string("down")])
        #expect(arrow.content.isEmpty)

        let shortcut = LiveComputerCommand.press(key: nil, character: "a", modifiers: ["cmd"]).recordDetails
        #expect(shortcut.meta == ["modifiers": .string("cmd")])
        #expect(shortcut.content == ["character": .string("a")])
    }

    @Test func typedTextIsContentAndOnlyItsLengthIsADetail() {
        let typed = LiveComputerCommand.text("hello").recordDetails
        #expect(typed.meta == ["characters": .number(5)])
        #expect(typed.content == ["text": .string("hello")])
    }

    @Test func pointerActionsKeepTheirButtonAndPlace() {
        let click = LiveComputerCommand.click(button: .right, count: 2, x: LiveAxis(absolute: 10), y: LiveAxis(absolute: 20)).recordDetails
        #expect(click.meta == ["button": .string("right"), "count": .number(2), "at": .array([.number(10), .number(20)])])
        let nudge = LiveComputerCommand.move(x: LiveAxis(relative: 5), y: nil).recordDetails
        #expect(nudge.meta.isEmpty)
        let drag = LiveComputerCommand.drag(button: .left, x: LiveAxis(absolute: 1), y: LiveAxis(absolute: 2)).recordDetails
        #expect(drag.meta == ["button": .string("left"), "at": .array([.number(1), .number(2)])])
    }

    @Test func otherActionsDescribeThemselves() {
        #expect(LiveComputerCommand.hotkey(keys: ["cmd", "space"]).recordDetails.meta == ["keys": .string("cmd+space")])
        #expect(LiveComputerCommand.hold(key: "up").recordDetails.meta == ["key": .string("up")])
        #expect(LiveComputerCommand.scroll(dx: 0, dy: -3).recordDetails.meta == ["dx": .number(0), "dy": .number(-3)])
        #expect(LiveComputerCommand.sleep(milliseconds: 250).recordDetails.meta == ["sleep_ms": .number(250)])
        #expect(LiveComputerCommand.unsupported(type: "computer.circle").recordDetails.meta == ["type": .string("computer.circle")])
        #expect(LiveComputerCommand.release.recordDetails.meta.isEmpty)
    }
}
