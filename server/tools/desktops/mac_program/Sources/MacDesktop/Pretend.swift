#if !os(macOS)
import DesktopCore
import Foundation

/// Stands in for a Mac on other systems, so that both sides can be tested there: a gray screen on which every input leaves a mark where the pointer is.
final class Pretend: Desk, Device, @unchecked Sendable {
    let size = Point(320, 200)
    var device: Device { self }
    private let lock = NSLock()
    private var pixels: [UInt8]
    private var change: (@Sendable (Double) -> Void)?
    private var pointer = Point(0, 0)
    private var written = ""

    init() {
        pixels = [UInt8](repeating: 128, count: 4 * 320 * 200)
    }

    var windows: [String] { lock.withLock { ["\(written) - Pretend"] } }

    var picture: Picture {
        let t = now()
        return lock.withLock { Picture(size: size, t: t, err: 0, pixels: pixels) }
    }

    func watch(_ change: @escaping @Sendable (Double) -> Void) {
        lock.withLock { self.change = change }
    }

    func move(to point: Point, holding button: Button?) {
        lock.withLock { pointer = point }
        if button != nil { mark(200, 0, 0) }
    }

    func turn(_ button: Button, down: Bool, at point: Point) {
        if down { mark(0, 0, UInt8(80 * button.rawValue)) }
    }

    func scroll(_ notch: Notch, at point: Point) { mark(0, UInt8(40 * notch.rawValue), 0) }

    func strike(_ key: Key, down: Bool, held: [Key]) {
        if down { note("\(held.filter { $0 != key }.map { "\($0.code)+" }.joined())\(key.code) ") }
    }

    func write(_ character: Unicode.Scalar, down: Bool) {
        if down { note("\(character) ") }
    }

    private func note(_ what: String) {
        lock.withLock { written += what }
    }

    private func mark(_ blue: UInt8, _ green: UInt8, _ red: UInt8) {
        let tell = lock.withLock { () -> (@Sendable (Double) -> Void)? in
            let i = 4 * (pointer.y * size.x + pointer.x)
            pixels.replaceSubrange(i..<(i + 3), with: [blue, green, red])
            return change
        }
        tell?(now())
    }
}
#endif
