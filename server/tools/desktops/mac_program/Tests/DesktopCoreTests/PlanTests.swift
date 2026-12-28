import Foundation
import Testing
@testable import DesktopCore

/// What the hands on Ubuntu do with many commands. `python tests/test_mac_desktop.py` writes the file, and a test there says when it is out of date.
@Test func theHandsDoTheSameAsOnUbuntu() throws {
    let path = try #require(Bundle.module.url(forResource: "plans", withExtension: "json"))
    let cases = try #require(JSON(line: Data(contentsOf: path))?.list)
    #expect(cases.count > 100)
    for one in cases {
        let command = try #require(one["command"]), pointer = try #require(point(one["pointer"]))
        let does = Result { try plan(command, pointer: pointer, held: one["held"]?.integer.flatMap(Button.init), size: Point(1920, 1080)) }
        switch does {
        case .success(let steps): #expect(try steps == inputs(one), "\(command)")
        case .failure(let error): #expect((error as? Refused)?.code == one["refused"]?.text, "\(command)")
        }
    }
}

@Test func commandIsAKeyOfItsOwn() throws {
    let steps = try plan(.object(["type": .text("computer.hotkey"), "keys": .list([.text("cmd"), .text("ctrl"), .text("command"), .text("c")])]), pointer: Point(0, 0), held: nil, size: Point(10, 10))
    #expect(steps == [Step(input: .chord([.command, .control, Key(code: 8)]), rest: 0)])
}

private func point(_ value: JSON?) -> Point? {
    guard let both = value?.list?.compactMap(\.integer), both.count == 2 else { return nil }
    return Point(both[0], both[1])
}

private func inputs(_ one: JSON) throws -> [Step] {
    try #require(one["inputs"]?.list).map { step in
        let parts = try #require(step.list), kind = try #require(parts[0].text), rest = try #require(parts[2].number)
        return Step(input: try #require(input(kind, parts[1])), rest: rest)
    }
}

private func input(_ kind: String, _ detail: JSON) -> Input? {
    switch kind {
    case "move": return point(detail).map(Input.move)
    case "down": return detail.integer.flatMap(Button.init).map(Input.down)
    case "up": return detail.integer.flatMap(Button.init).map(Input.up)
    case "click": return detail.integer.flatMap(Button.init).map(Input.click)
    case "tick": return detail.integer.flatMap(Notch.init).map(Input.tick)
    case "character": return detail.text?.unicodeScalars.first.map(Input.character)
    case "chord": return detail.list.map { .chord($0.compactMap(\.text).compactMap { Key(name: ubuntu[$0] ?? $0) }) }
    default: return nil
    }
}

/// The names that X11 has for the keys.
private let ubuntu = [
    "Control_L": "ctrl", "Alt_L": "alt", "Shift_L": "shift", "Return": "enter", "Prior": "pageup", "Next": "pagedown",
    "grave": "`", "minus": "-", "equal": "=", "bracketleft": "[", "bracketright": "]", "backslash": "\\", "semicolon": ";", "apostrophe": "'", "comma": ",", "period": ".", "slash": "/",
]
