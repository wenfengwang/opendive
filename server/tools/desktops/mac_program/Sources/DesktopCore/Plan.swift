import Foundation

/// A place on the screen, or how large something is. Apple's headers have a `Point` and a `Picture` already, and whoever imports them as well couldn't tell which one is meant.
public struct Spot: Equatable, Sendable {
    public var x: Int
    public var y: Int

    public init(_ x: Int, _ y: Int) {
        self.x = x
        self.y = y
    }
}

public enum Button: Int, Sendable {
    case left = 1, middle, right
}

/// One notch of the wheel. The numbers are those of the buttons that X11 has for it.
public enum Notch: Int, Sendable {
    case up = 4, down, left, right
}

public enum Input: Equatable, Sendable {
    case move(Spot)
    case down(Button)
    case up(Button)
    case click(Button)
    case tick(Notch)
    case character(Unicode.Scalar)
    case chord([Key])
}

/// An input and the pause after it.
public struct Step: Equatable, Sendable {
    public let input: Input
    public let rest: Double
}

public struct Refused: Error, Equatable {
    public let code: String
}

/// The times are those of `desktops/hands.py`, and plans.json in the tests holds what that makes of many commands.
public enum Pace {
    public static let hold = 0.012
    static let clickGap = 0.04
    static let scrollGap = 0.015
    static let characterGap = 0.018
    static let dragStep = 0.01
    static let dragPixels = 10.0
    static let near = 0.02
    static let nearPixels = 2
    static let pixelsPerNotch = 50.0
}

/// Every input that a command needs. An input is never split, so a click always lets go.
public func plan(_ command: JSON, pointer: Spot, held: Button?, size: Spot) throws -> [Step] {
    guard let kind = command["type"]?.text else { throw Refused(code: "invalid_command") }
    switch kind {
    case "computer.click", "computer.move", "computer.drag":
        let to = try target(command, pointer: pointer, size: size)
        if kind == "computer.move" {
            if held != nil { return path(from: pointer, to: to) }
            let beside = to.x < Pace.nearPixels ? to.x + Pace.nearPixels : to.x - Pace.nearPixels
            return [Step(input: .move(Spot(beside, to.y)), rest: Pace.near), Step(input: .move(to), rest: 0)]
        }
        let button = try button(command)
        if kind == "computer.drag" {
            return [Step(input: .move(to), rest: 0), Step(input: .down(button), rest: Pace.hold)]
        }
        let count = max(1, try whole(command["count"], else: 1))
        return [Step(input: .move(to), rest: 0)] + Array(repeating: Step(input: .click(button), rest: Pace.clickGap), count: count)
    case "computer.release":
        return held.map { [Step(input: .up($0), rest: 0)] } ?? []
    case "computer.scroll":
        return try notches(command["dy"], .down, .up) + notches(command["dx"], .right, .left)
    case "computer.text", "computer.type":
        guard let text = command["text"]?.text else { throw Refused(code: "invalid_command") }
        return try text.unicodeScalars.map {
            if $0.properties.generalCategory == .control && Key(control: $0) == nil { throw Refused(code: "invalid_command") }
            return Step(input: .character($0), rest: Pace.characterGap)
        }
    case "computer.press":
        guard let key = command["key"] else { throw Refused(code: "invalid_command") }
        return try chord((command["modifiers"]?.list ?? []) + [key])
    case "computer.hotkey":
        guard let keys = command["keys"]?.list else { throw Refused(code: "invalid_command") }
        return try chord(keys)
    default:
        throw Refused(code: "unsupported")
    }
}

private func chord(_ names: [JSON]) throws -> [Step] {
    var keys: [Key] = []
    for name in names {
        guard let text = name.text, let key = Key(name: text) else { throw Refused(code: "invalid_command") }
        if !keys.contains(key) { keys.append(key) }
    }
    return [Step(input: .chord(keys), rest: 0)]
}

private func path(from start: Spot, to end: Spot) -> [Step] {
    let far = Double(max(abs(end.x - start.x), abs(end.y - start.y)))
    let steps = max(1, Int((far / Pace.dragPixels).rounded(.toNearestOrEven)))
    func between(_ a: Int, _ b: Int, _ k: Int) -> Int { Int((Double(a) + Double((b - a) * k) / Double(steps)).rounded(.toNearestOrEven)) }
    return (1...steps).map { Step(input: .move(Spot(between(start.x, end.x, $0), between(start.y, end.y, $0))), rest: Pace.dragStep) }
}

private func notches(_ amount: JSON?, _ positive: Notch, _ negative: Notch) throws -> [Step] {
    let pixels = try finite(amount, else: 0)
    if pixels == 0 { return [] }
    let count = max(1, Int((abs(pixels) / Pace.pixelsPerNotch).rounded(.toNearestOrEven)))
    return Array(repeating: Step(input: .tick(pixels > 0 ? positive : negative), rest: Pace.scrollGap), count: count)
}

private func target(_ command: JSON, pointer: Spot, size: Spot) throws -> Spot {
    if let at = command["at"] {
        guard let both = at.list?.map(\.number), both.count == 2, let x = both[0], let y = both[1] else { throw Refused(code: "invalid_command") }
        return Spot(clamp(x, size.x), clamp(y, size.y))
    }
    return Spot(axis(command["x"], pointer.x, size.x), axis(command["y"], pointer.y, size.y))
}

private func axis(_ value: JSON?, _ now: Int, _ size: Int) -> Int {
    if let number = value?.number { return clamp(number, size) }
    let from = value?["absolute"]?.number ?? Double(now), by = value?["relative"]?.number ?? 0
    return clamp(from + by, size)
}

private func clamp(_ value: Double, _ size: Int) -> Int {
    Int(min(max(value.rounded(.toNearestOrEven), 0), Double(size - 1)))
}

private func button(_ command: JSON) throws -> Button {
    switch command["button"]?.text ?? "left" {
    case "left": return .left
    case "middle": return .middle
    case "right": return .right
    default: throw Refused(code: "invalid_command")
    }
}

private func finite(_ value: JSON?, else usual: Double) throws -> Double {
    guard let value else { return usual }
    guard let number = value.number, number.isFinite else { throw Refused(code: "invalid_command") }
    return number
}

private func whole(_ value: JSON?, else usual: Int) throws -> Int {
    Int(try finite(value, else: Double(usual)))
}
