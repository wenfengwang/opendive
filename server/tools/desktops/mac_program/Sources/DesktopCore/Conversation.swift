import Foundation

/// What the program needs to know from the system that it runs on.
public protocol Desk: AnyObject {
    var size: Point { get }
    var device: Device { get }
    /// The titles of the open windows.
    var windows: [String] { get }
    /// What the screen shows, without the pointer.
    var picture: Picture { get }
    /// Calls `change` with the time whenever the screen shows something new. Only the last one that has asked for it gets it.
    func watch(_ change: @escaping @Sendable (Double) -> Void)
}

/// Says the same as `desktops/inside.py`. In addition, it tells the time (`ping`) and runs commands (`run`), and of a picture it sends only what is new.
final class Conversation: @unchecked Sendable {
    private static let quiet = 0.5
    private static let ready = 10.0
    private static let look = 0.1
    private static let frame = 1.0 / 60

    private let desk: Desk
    private let connection: Connection
    private let runs = Runs()
    private let lock = NSLock()
    private let over = Flag()
    private var started: [(action: String, t: Double)] = []
    private var changed = now()
    private var sender = Sender()

    init(_ desk: Desk, _ connection: Connection) {
        self.desk = desk
        self.connection = connection
    }

    func start() {
        inBackground { [self] in talk() }
    }

    func end() {
        over.set()
        connection.end()
    }

    private func event(_ name: String, _ t: Double, _ fields: [String: JSON], _ data: Data = Data()) {
        connection.send(fields.merging(["event": .text(name), "t": .number(t)]) { first, _ in first }, data)
    }

    private func talk() {
        var hands: Hands?
        var jobs: [String: Job] = [:]
        while let line = connection.line() {
            let t = now()
            guard let message = JSON(line: line) else { break }
            if let number = message["ping"] {
                connection.send(["ping": number, "t": .number(t)])
            } else if message["app"] != nil {
                hands = open(message)
            } else if let id = message["action"]?.text, let command = message["command"] {
                let job = Job(id: id, command: command)
                jobs[id] = job
                event("action.received", t, ["action": .text(id)])
                hands?.add(job)
            } else if let ids = message["cancel"]?.list?.compactMap(\.text) {
                // The last one first, so that nothing queued can start when the running one stops.
                for id in ids.reversed() { jobs[id]?.cancelled.set() }
                for id in ids { event("cancel.received", t, ["action": .text(id)]) }
            } else if let id = message["screen"] {
                show(id)
            } else if let id = message["run"], let command = message["command"]?.list?.compactMap(\.text) {
                guard let data = connection.read(message["bytes"]?.integer ?? 0) else { break }
                runs.start(command, data) { [connection] status, out, err in
                    connection.send(["run": id, "status": .integer(status), "bytes": .list([.integer(out.count), .integer(err.count)])], out + err)
                }
            }
        }
        end()
        jobs.values.forEach { $0.cancelled.set() }
        hands?.end()
        runs.end()
    }

    private func open(_ message: JSON) -> Hands {
        desk.watch { [weak self] t in self?.saw(t) }
        let hands = Hands(device: desk.device, size: desk.size, commandForControl: message["fields"]?["command_for_control"]?.isTrue ?? false) { [weak self] name, t, fields in
            guard let self else { return }
            if name == "action.started", let id = fields["action"]?.text { lock.withLock { self.started.append((id, t)) } }
            event(name, t, fields)
        }
        hands.start()
        inBackground { [self] in observe() }
        inBackground { [self] in
            let end = now() + Conversation.ready
            while now() < min(end, lock.withLock { changed } + Conversation.quiet), !over.wait(0.01) {}
            connection.send(["ready": .number(now()), "size": .list([.integer(desk.size.x), .integer(desk.size.y)]), "home": .text(Runs.home)])
        }
        return hands
    }

    private func saw(_ t: Double) {
        let seen: [String] = lock.withLock {
            changed = t
            defer { started.removeAll { $0.t < t } }
            return started.filter { $0.t < t }.map(\.action)
        }
        for id in seen { event("action.visible", t, ["action": .text(id), "err": .number(Conversation.frame)]) }
    }

    private func observe() {
        var last: [String]?
        var before = now()
        repeat {
            let t = now(), windows = desk.windows
            if windows != last {
                connection.send(["state": .object(["windows": .list(windows.map(JSON.text))]), "t": .number(t), "vt": .integer(0), "err": .number(max(t - before, now() - t)),
                                 "unseen": .number(Conversation.look), "rects": .object([:]), "geom": .object([:])])
                last = windows
            }
            before = t
        } while !over.wait(Conversation.look)
    }

    private func show(_ id: JSON) {
        let picture = desk.picture
        let (rows, packed) = sender.next(picture)
        event("screen", picture.t, ["err": .number(picture.err), "id": id, "size": .list([.integer(picture.size.x), .integer(picture.size.y)]),
                                    "rows": .list([.integer(rows.lowerBound), .integer(rows.upperBound)]), "bytes": .integer(packed.count)], packed)
    }
}
