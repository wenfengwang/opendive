import Foundation

/// Commands of the user, for whoever sets a task up and checks it. They may read what this program may read, and `MAC_DESKTOP` tells them where it is.
final class Runs: @unchecked Sendable {
    /// Everything happens in this one folder, also when somebody has started the program with another one than the system has for the user.
    static let home = ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()

    private let lock = NSLock()
    private var running: [Process] = []

    func start(_ command: [String], _ data: Data, _ done: @escaping @Sendable (Int, Data, Data) -> Void) {
        let process = Process(), into = Pipe(), out = Pipe(), err = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = command
        process.environment = ProcessInfo.processInfo.environment.merging(["HOME": Runs.home, "MAC_DESKTOP": Bundle.main.executablePath ?? ""]) { $1 }
        process.currentDirectoryURL = URL(fileURLWithPath: Runs.home)
        (process.standardInput, process.standardOutput, process.standardError) = (into, out, err)
        do {
            try lock.withLock {
                try process.run()
                running.append(process)
            }
        } catch {
            return done(127, Data(), Data("\(error)".utf8))
        }
        inBackground {
            try? into.fileHandleForWriting.write(contentsOf: data)
            try? into.fileHandleForWriting.close()
        }
        inBackground { [self] in
            let both = Both()
            let reading = DispatchGroup()
            reading.enter()
            inBackground {
                both.err = err.fileHandleForReading.readDataToEndOfFile()
                reading.leave()
            }
            both.out = out.fileHandleForReading.readDataToEndOfFile()
            reading.wait()
            process.waitUntilExit()
            lock.withLock { running.removeAll { $0 === process } }
            done(Int(process.terminationStatus), both.out, both.err)
        }
    }

    func end() {
        lock.withLock { running.forEach { $0.terminate() } }
    }

    private final class Both: @unchecked Sendable {
        var out = Data()
        var err = Data()
    }
}
