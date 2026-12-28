import Foundation

/// The mouse and the keyboard of the system.
public protocol Device: AnyObject {
    func move(to point: Point, holding button: Button?)
    func turn(_ button: Button, down: Bool, at point: Point)
    func scroll(_ notch: Notch, at point: Point)
    /// `held` has the modifiers that are down once this has happened.
    func strike(_ key: Key, down: Bool, held: [Key])
    /// A character that isn't on the keyboard.
    func write(_ character: Unicode.Scalar, down: Bool)
}

final class Job: @unchecked Sendable {
    let id: String
    let command: JSON
    let cancelled = Flag()

    init(id: String, command: JSON) {
        self.id = id
        self.command = command
    }
}

/// Carries out one command after another, as `Hands` in `desktops/hands.py` does.
final class Hands: @unchecked Sendable {
    typealias Emit = @Sendable (String, Double, [String: JSON]) -> Void

    private let device: Device
    private let size: Point
    private let commandForControl: Bool
    private let emit: Emit
    private let jobs = Queue<Job?>()
    private var pointer: Point
    private var held: Button?
    private var heldFrom: Point
    private var rest = 0.0

    init(device: Device, size: Point, commandForControl: Bool, emit: @escaping Emit) {
        self.device = device
        self.size = size
        self.commandForControl = commandForControl
        self.emit = emit
        pointer = Point(size.x / 2, size.y / 2)
        heldFrom = pointer
    }

    func start() {
        device.move(to: pointer, holding: nil)
        inBackground { [self] in
            while let job = jobs.take() {
                rest = 0
                let (status, code) = perform(job)
                emit("action.finished", now(), ["action": .text(job.id), "status": .text(status)].merging(code.map { ["code": .text($0)] } ?? [:]) { first, _ in first })
                Thread.sleep(forTimeInterval: rest)
            }
            letGo()
        }
    }

    func add(_ job: Job) {
        jobs.put(job)
    }

    /// No command comes after this.
    func end() {
        jobs.put(nil)
    }

    private func perform(_ job: Job) -> (status: String, code: String?) {
        var steps: ArraySlice<Step>
        do {
            steps = try plan(job.command, pointer: pointer, held: held, size: size)[...]
        } catch {
            return ("failed", (error as? Refused)?.code ?? "invalid_command")
        }
        var stopped = job.cancelled.isSet
        if stopped && held == nil { return ("skipped", "cancelled") }
        emit("action.started", now(), ["action": .text(job.id)])
        while !stopped, let step = steps.popFirst() {
            rest = step.rest
            deliver(step.input)
            stopped = !steps.isEmpty && job.cancelled.wait(rest)
        }
        if steps.isEmpty { return ("succeeded", nil) }
        rest = 0
        if held != nil {
            // Letting go where the drag began leaves the thing where it was, not on whatever the pointer had reached.
            emit("action.put_back", now(), ["action": .text(job.id), "at": .list([.integer(heldFrom.x), .integer(heldFrom.y)])])
            letGo()
        }
        return ("interrupted", "cancelled")
    }

    private func letGo() {
        guard let button = held else { return }
        deliver(.move(heldFrom))
        deliver(.up(button))
    }

    private func deliver(_ input: Input) {
        switch input {
        case .move(let to):
            device.move(to: to, holding: held)
            pointer = to
        case .down(let button):
            device.turn(button, down: true, at: pointer)
            held = button
            heldFrom = pointer
        case .up(let button):
            device.turn(button, down: false, at: pointer)
            held = nil
        case .click(let button):
            device.turn(button, down: true, at: pointer)
            Thread.sleep(forTimeInterval: Pace.hold)
            device.turn(button, down: false, at: pointer)
        case .tick(let notch):
            device.scroll(notch, at: pointer)
        case .character(let character):
            if let (key, shifted) = Key.typing(character) {
                strike(shifted ? [.shift, key] : [key])
            } else {
                device.write(character, down: true)
                Thread.sleep(forTimeInterval: Pace.hold)
                device.write(character, down: false)
            }
        case .chord(let keys):
            strike(commandForControl ? keys.map { $0 == .control ? .command : $0 } : keys)
        }
    }

    private func strike(_ keys: [Key]) {
        var held: [Key] = []
        for key in keys {
            if Key.modifiers.contains(key) { held.append(key) }
            device.strike(key, down: true, held: held)
        }
        Thread.sleep(forTimeInterval: Pace.hold)
        for key in keys.reversed() {
            held.removeAll { $0 == key }
            device.strike(key, down: false, held: held)
        }
    }
}
