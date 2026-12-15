import AppKit
import OpenDiveCore

if CommandLine.arguments.dropFirst().first == "--timing-report" {
    let files = CommandLine.arguments.dropFirst(2)
    guard !files.isEmpty else {
        FileHandle.standardError.write(Data("Usage: OpenDive --timing-report SESSION.jsonl ...\n".utf8))
        exit(64)
    }
    var report = SessionTimingReport()
    do {
        for path in files {
            try report.addSession(String(contentsOfFile: path, encoding: .utf8))
        }
        print(report.description)
        exit(0)
    } catch {
        FileHandle.standardError.write(Data("Could not read a complete OpenDive timing log.\n".utf8))
        exit(1)
    }
}

let app = NSApplication.shared
let delegate = MainActor.assumeIsolated { AppDelegate() }
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
