#if os(macOS)
import AppKit
import DesktopCore

/// Events like those of a real mouse and keyboard.
final class Inputs: Device {
    /// A notch of a wheel moves LibreOffice by three rows on Ubuntu.
    private static let linesPerNotch: Int32 = 3
    private static let nearPixels = 3

    private let source = CGEventSource(stateID: .privateState)
    private var clicks = (count: 0, at: Point(0, 0), t: -Double.infinity)

    func move(to point: Point, holding button: Button?) {
        mouse(button.map { [.left: CGEventType.leftMouseDragged, .right: .rightMouseDragged, .middle: .otherMouseDragged][$0]! } ?? .mouseMoved, button ?? .left, point)
    }

    func turn(_ button: Button, down: Bool, at point: Point) {
        if down {
            // With a real mouse, the system counts the clicks that follow each other.
            let t = now(), near = max(abs(point.x - clicks.at.x), abs(point.y - clicks.at.y)) <= Inputs.nearPixels
            clicks = (near && t - clicks.t < NSEvent.doubleClickInterval ? clicks.count + 1 : 1, point, t)
        }
        let types: (down: CGEventType, up: CGEventType) = [.left: (.leftMouseDown, .leftMouseUp), .right: (.rightMouseDown, .rightMouseUp), .middle: (.otherMouseDown, .otherMouseUp)][button]!
        mouse(down ? types.down : types.up, button, point, clicks.count)
    }

    func scroll(_ notch: Notch, at point: Point) {
        let lines = [.up, .left].contains(notch) ? Inputs.linesPerNotch : -Inputs.linesPerNotch, along = [.up, .down].contains(notch)
        let event = CGEvent(scrollWheelEvent2Source: source, units: .line, wheelCount: 2, wheel1: along ? lines : 0, wheel2: along ? 0 : lines, wheel3: 0)
        event?.location = CGPoint(x: point.x, y: point.y)
        event?.post(tap: .cghidEventTap)
    }

    func strike(_ key: Key, down: Bool, held: [Key]) {
        let event = CGEvent(keyboardEventSource: source, virtualKey: key.code, keyDown: down)
        var flags = held.reduce(into: CGEventFlags()) { $0.insert([.command: .maskCommand, .shift: .maskShift, .option: .maskAlternate, .control: .maskControl][$1]!) }
        if key.isArrow { flags.insert(.maskNumericPad) }
        if key.isBeside { flags.insert(.maskSecondaryFn) }
        event?.flags = flags
        event?.post(tap: .cghidEventTap)
    }

    func write(_ character: Unicode.Scalar, down: Bool) {
        let event = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down), units = Array(String(character).utf16)
        event?.flags = []
        event?.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
        event?.post(tap: .cghidEventTap)
    }

    private func mouse(_ type: CGEventType, _ button: Button, _ point: Point, _ clicks: Int = 0) {
        let event = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: CGPoint(x: point.x, y: point.y), mouseButton: [.left: .left, .right: .right, .middle: .center][button]!)
        event?.flags = []
        event?.setIntegerValueField(.mouseEventClickState, value: Int64(clicks))
        event?.post(tap: .cghidEventTap)
    }
}
#endif
