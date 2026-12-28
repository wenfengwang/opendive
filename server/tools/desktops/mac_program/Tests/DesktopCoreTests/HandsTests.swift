import Foundation
import Testing
@testable import DesktopCore

/// Writes down what the hands do.
private final class Noted: Device, @unchecked Sendable {
    private let lock = NSLock()
    private var said: [String] = []

    var all: [String] { lock.withLock { said } }

    func note(_ what: String) { lock.withLock { said.append(what) } }

    func move(to point: Point, holding button: Button?) { note("to \(point.x),\(point.y)\(button.map { " with \($0)" } ?? "")") }
    func turn(_ button: Button, down: Bool, at point: Point) { note("\(button) \(down ? "down" : "up")") }
    func scroll(_ notch: Notch, at point: Point) { note("scroll \(notch)") }
    func strike(_ key: Key, down: Bool, held: [Key]) { note("\(down ? "+" : "-")\(key.code)\(held.map { " \($0.code)" }.joined())") }
    func write(_ character: Unicode.Scalar, down: Bool) { note("\(down ? "+" : "-")\(character)") }
}

private func done(_ commands: [[String: JSON]], commandForControl: Bool = false, stop: Int? = nil) -> [String] {
    let noted = Noted(), ended = DispatchSemaphore(value: 0)
    let hands = Hands(device: noted, size: Point(1000, 500), commandForControl: commandForControl) { name, _, fields in
        noted.note("\(name) \(fields["action"]?.text ?? "")\(fields["status"]?.text.map { " \($0)" } ?? "")")
        if name == "action.finished" { ended.signal() }
    }
    hands.start()
    let jobs = commands.enumerated().map { Job(id: "\($0)", command: .object($1)) }
    jobs.forEach(hands.add)
    if let stop {
        Thread.sleep(forTimeInterval: 0.1)
        jobs[stop].cancelled.set()
    }
    jobs.forEach { _ in ended.wait() }
    return noted.all
}

private func hotkey(_ keys: String...) -> [String: JSON] {
    ["type": .text("computer.hotkey"), "keys": .list(keys.map(JSON.text))]
}

@Test func modifiersAreHeldWhileTheKeyIsPressed() {
    #expect(done([hotkey("ctrl", "shift", "s")]) == ["to 500,250", "action.started 0", "+59 59", "+56 59 56", "+1 59 56", "-1 59 56", "-56 59", "-59", "action.finished 0 succeeded"])
}

@Test func commandCanBePressedForControl() {
    #expect(done([hotkey("ctrl", "a")], commandForControl: true)[2...5] == ["+55 55", "+0 55", "-0 55", "-55"])
}

@Test func whatIsNotOnTheKeyboardIsWritten() {
    #expect(done([["type": .text("computer.text"), "text": .text("A数")]])[2...7] == ["+56 56", "+0 56", "-0 56", "-56", "+数", "-数"])
}

@Test func aStoppedDragGoesBack() {
    let far: [String: JSON] = ["type": .text("computer.move"), "x": .object(["absolute": .integer(990)]), "y": .object(["absolute": .integer(100)])]
    let all = done([["type": .text("computer.drag"), "at": .list([.integer(10), .integer(100)])], far], stop: 1)
    #expect(all.prefix(6) == ["to 500,250", "action.started 0", "to 10,100", "left down", "action.finished 0 succeeded", "action.started 1"])
    #expect(all.suffix(5).first?.hasSuffix(" with left") == true)
    #expect(all.suffix(4) == ["action.put_back 1", "to 10,100 with left", "left up", "action.finished 1 interrupted"])
}

@Test func whatIsStoppedBeforeItBeginsIsSkipped() {
    let long: [String: JSON] = ["type": .text("computer.text"), "text": .text(String(repeating: "a", count: 20))]
    #expect(done([long, hotkey("b")], stop: 1).suffix(2) == ["action.finished 0 succeeded", "action.finished 1 skipped"])
}

@Test func onlyTheRowsThatHaveChangedAreSent() throws {
    var sender = Sender(), pixels = [UInt8](repeating: 7, count: 4 * 5 * 6)
    let size = Point(5, 6)
    #expect(sender.next(Picture(size: size, t: 0, err: 0, pixels: pixels)).rows == 0..<6)
    #expect(sender.next(Picture(size: size, t: 0, err: 0, pixels: pixels)).packed.isEmpty)
    pixels[4 * 5 * 2] = 1
    pixels[4 * 5 * 4 + 3] = 1
    #expect(sender.next(Picture(size: size, t: 0, err: 0, pixels: pixels)).rows == 2..<5)
}
