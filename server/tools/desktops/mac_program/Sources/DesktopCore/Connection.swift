import Foundation

public struct Broken: Error, CustomStringConvertible {
    public let description: String

    public init(_ doing: String) {
        description = "\(doing): \(String(cString: strerror(errno)))"
    }
}

#if canImport(Darwin)
private let stream = SOCK_STREAM
#else
private let stream = Int32(SOCK_STREAM.rawValue)
#endif

/// One connection. Whoever has something to say never waits for the other side to read it.
final class Connection: @unchecked Sendable {
    private let descriptor: Int32
    private var buffer = Data()
    private let queue = Queue<Data?>()

    init(_ descriptor: Int32) {
        self.descriptor = descriptor
        var yes: Int32 = 1
        setsockopt(descriptor, Int32(IPPROTO_TCP), TCP_NODELAY, &yes, socklen_t(MemoryLayout<Int32>.size))
        inBackground { [self] in
            while let data = queue.take(), written(data) {}
            shutdown(descriptor, Int32(SHUT_RDWR))
        }
    }

    deinit {
        close(descriptor)
    }

    func send(_ message: [String: JSON], _ data: Data = Data()) {
        queue.put(JSON.object(message).line + data)
    }

    /// Closes the connection once everything is sent.
    func end() {
        queue.put(nil)
    }

    /// The next line, or nil at the end.
    func line() -> Data? {
        while true {
            if let end = buffer.firstIndex(of: 0x0A) {
                defer { buffer = Data(buffer[(end + 1)...]) }
                return buffer[..<end]
            }
            if !more() { return nil }
        }
    }

    func read(_ count: Int) -> Data? {
        while buffer.count < count {
            if !more() { return nil }
        }
        defer { buffer = Data(buffer.dropFirst(count)) }
        return Data(buffer.prefix(count))
    }

    private func more() -> Bool {
        var some = [UInt8](repeating: 0, count: 1 << 16)
        let count = recv(descriptor, &some, some.count, 0)
        if count > 0 { buffer.append(contentsOf: some[..<count]) }
        return count > 0
    }

    private func written(_ data: Data) -> Bool {
        data.withUnsafeBytes { bytes in
            var done = 0
            while done < bytes.count {
                let count = Foundation.send(descriptor, bytes.baseAddress! + done, bytes.count - done, 0)
                if count <= 0 { return false }
                done += count
            }
            return true
        }
    }
}

/// Talks to one side at a time, and only to programs on this computer. Whoever comes later takes the place of the one before.
public func serve(_ desk: Desk, port: UInt16) throws -> Never {
    signal(SIGPIPE, SIG_IGN)
    let listener = socket(AF_INET, stream, 0)
    guard listener >= 0 else { throw Broken("no socket") }
    var yes: Int32 = 1
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
    var address = sockaddr_in()
    address.sin_family = sa_family_t(AF_INET)
    address.sin_port = port.bigEndian
    address.sin_addr.s_addr = inet_addr("127.0.0.1")
    let bound = withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listener, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
    }
    guard bound == 0, listen(listener, 4) == 0 else { throw Broken("port \(port)") }
    var current: Conversation?
    while true {
        let descriptor = accept(listener, nil, nil)
        guard descriptor >= 0 else { throw Broken("no connection") }
        current?.end()
        current = Conversation(desk, Connection(descriptor))
        current?.start()
    }
}
