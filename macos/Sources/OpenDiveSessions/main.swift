import Foundation
import OpenDiveCore

let usage = """
Usage: opendive-sessions [--root <folder>] <command>

Commands:
  list                                List recorded sessions, newest first
  show <session> [--kind <prefix>]    Print a session's timeline
  conversation <session>              Print what the user and the assistant said
  stats <session>                     Print counts and delays for a session
  export <session> [--without-media] [--output <file.zip>]
                                      Pack a session into a zip file

<session> is a folder name, a unique prefix of one, or "latest".
"""

var arguments = Array(CommandLine.arguments.dropFirst())

@MainActor func option(_ name: String) -> String? {
    guard let index = arguments.firstIndex(of: name), index + 1 < arguments.count else { return nil }
    let value = arguments[index + 1]
    arguments.removeSubrange(index...index + 1)
    return value
}

@MainActor func flag(_ name: String) -> Bool {
    guard let index = arguments.firstIndex(of: name) else { return false }
    arguments.remove(at: index)
    return true
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

let root = option("--root").map { URL(fileURLWithPath: $0, isDirectory: true) } ?? SessionRecorder.defaultRoot

func resolve(_ name: String?) -> SessionArchive {
    let sessions = SessionArchive.sessions(in: root)
    guard let name else { fail("Name a session.\n\n" + usage) }
    let matches = name == "latest" ? Array(sessions.prefix(1)) : sessions.filter { $0.lastPathComponent.hasPrefix(name) }
    guard matches.count == 1, let match = matches.first else {
        fail(matches.isEmpty ? "No session matches \"\(name)\" in \(root.path)." : "\"\(name)\" matches \(matches.count) sessions.")
    }
    do {
        return try SessionArchive(directory: match)
    } catch {
        fail("Could not read \(match.path): \(error.localizedDescription)")
    }
}

func seconds(_ ms: Int?) -> String {
    ms.map { String(format: "%.1f s", Double($0) / 1000) } ?? "-"
}

func describe(_ stats: LatencyStats) -> String {
    guard !stats.values.isEmpty else { return "none" }
    return "median \(seconds(stats.median)), p90 \(seconds(stats.p90)), max \(seconds(stats.maximum)) (\(stats.values.count))"
}

func counts(_ values: [String: Int]) -> String {
    values.isEmpty ? "none" : values.sorted { $0.value > $1.value }.map { "\($0.key) \($0.value)" }.joined(separator: ", ")
}

guard let command = arguments.first else { print(usage); exit(0) }
arguments.removeFirst()

switch command {
case "list":
    let sessions = SessionArchive.sessions(in: root)
    if sessions.isEmpty { print("No sessions in \(root.path).") }
    for url in sessions {
        guard let archive = try? SessionArchive(directory: url) else { continue }
        let summary = SessionSummary(events: archive.events)
        let actions = summary.actionsByStatus.values.reduce(0, +)
        let content = archive.metadata.recordsContent ? "" : "  (no content)"
        print("\(url.lastPathComponent)  \(seconds(summary.durationMilliseconds))  \(summary.endReason ?? archive.metadata.endReason ?? "running")  utterances \(summary.utterances)  replies \(summary.replies)  actions \(actions)\(content)")
    }

case "show":
    let kind = option("--kind")
    let archive = resolve(arguments.first)
    SessionTimeline.lines(archive.events, kindPrefix: kind).forEach { print($0) }

case "conversation":
    let archive = resolve(arguments.first)
    SessionConversation.lines(archive.events).forEach { print($0) }

case "stats":
    let archive = resolve(arguments.first)
    let summary = SessionSummary(events: archive.events)
    func files(_ folder: String) -> Int {
        (try? FileManager.default.contentsOfDirectory(atPath: archive.directory.appendingPathComponent(folder).path))?.count ?? 0
    }
    print("""
    Session      \(archive.directory.lastPathComponent)
    Folder       \(archive.directory.path)
    App          \(archive.metadata.appVersion) on macOS \(archive.metadata.osVersion)
    Settings     \(archive.metadata.settings.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: " "))
    Duration     \(seconds(summary.durationMilliseconds)), ended: \(summary.endReason ?? archive.metadata.endReason ?? "running")
    Utterances   \(summary.utterances)
    Replies      \(summary.replies)
    Transcripts  \(summary.transcripts), failed \(summary.transcriptFailures)
    Media        \(files("audio")) recordings, \(files("frames")) pictures
    Actions      \(counts(summary.actionsByStatus))
    Codes        \(counts(summary.actionsByCode))
    Speech end → first service event   \(describe(summary.firstServerEvent))
    Speech end → first reply           \(describe(summary.firstReply))
    Reply shown → voice audible        \(describe(summary.voice))
    """)

case "export":
    let withoutMedia = flag("--without-media")
    let output = option("--output")
    let archive = resolve(arguments.first)
    let name = archive.directory.lastPathComponent
    let destination = URL(fileURLWithPath: output ?? FileManager.default.currentDirectoryPath + "/opendive-\(name).zip")
    let staging = FileManager.default.temporaryDirectory.appendingPathComponent("opendive-export-\(UUID().uuidString)")
    let copy = staging.appendingPathComponent(name)
    do {
        try FileManager.default.createDirectory(at: staging, withIntermediateDirectories: true)
        try FileManager.default.copyItem(at: archive.directory, to: copy)
        if withoutMedia {
            for folder in ["audio", "frames"] { try? FileManager.default.removeItem(at: copy.appendingPathComponent(folder)) }
        }
        let ditto = Process()
        ditto.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
        ditto.arguments = ["-c", "-k", "--norsrc", "--noextattr", "--keepParent", copy.path, destination.path]
        try ditto.run()
        ditto.waitUntilExit()
        try? FileManager.default.removeItem(at: staging)
        guard ditto.terminationStatus == 0 else { fail("Could not create \(destination.path).") }
        print(destination.path)
    } catch {
        try? FileManager.default.removeItem(at: staging)
        fail("Could not export \(name): \(error.localizedDescription)")
    }

default:
    fail("Unknown command \"\(command)\".\n\n" + usage)
}
