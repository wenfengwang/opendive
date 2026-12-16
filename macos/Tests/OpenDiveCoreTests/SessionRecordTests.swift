import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session recorder")
struct SessionRecorderTests {
    private func makeRoot() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("opendive-record-\(UUID().uuidString)")
    }

    private func metadata(_ start: Date) -> SessionMetadata {
        SessionMetadata(appVersion: "0.1.1 (3)", osVersion: "27.2.1", startedAt: start, recordsContent: true,
                        settings: ["speaking_mode": "proactive"])
    }

    private func lines(_ url: URL) throws -> [[String: Any]] {
        try String(contentsOf: url, encoding: .utf8).split(separator: "\n").map {
            try #require(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])
        }
    }

    @Test func writesMetadataAndOrderedEvents() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        var clock = 10.0
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        let recorder = try SessionRecorder(root: root, metadata: metadata(start), now: start, uptime: { clock })
        recorder.record(SessionEventKind.userSpeechEnded, ["utterance": .number(1)])
        clock = 11.5
        recorder.record(SessionEventKind.assistantReply, ["command_id": .string("cmd_1")], content: ["text": .string("你好")])

        #expect(recorder.directory.lastPathComponent.hasPrefix(SessionRecorder.directoryName(for: start, suffix: "").prefix(15)))
        let events = try lines(recorder.directory.appendingPathComponent("events.jsonl"))
        #expect(events.count == 2)
        #expect(events.map { $0["seq"] as? Int } == [1, 2])
        #expect(events.map { $0["ms"] as? Int } == [0, 1500])
        #expect(events[0]["kind"] as? String == "user.speech.ended")
        #expect(events[0]["utterance"] as? Int == 1)
        #expect(events[0]["content"] == nil)
        #expect((events[1]["content"] as? [String: Any])?["text"] as? String == "你好")
        #expect((events[1]["time"] as? String)?.isEmpty == false)

        let archive = try SessionArchive(directory: recorder.directory)
        #expect(archive.metadata.appVersion == "0.1.1 (3)")
        #expect(archive.metadata.settings["speaking_mode"] == "proactive")
        #expect(archive.events.map(\.kind) == ["user.speech.ended", "assistant.reply"])
        #expect(archive.events[1].content?["text"]?.stringValue == "你好")
    }

    @Test func measuresTimeSinceTheSessionStarted() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        var clock = 10.0
        let recorder = try SessionRecorder(root: root, metadata: metadata(Date()), uptime: { clock })
        clock = 12.345
        #expect(recorder.elapsedMilliseconds == 2345)
    }

    @Test func dropsContentWhenRecordingIsOff() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        var meta = metadata(Date())
        meta.recordsContent = false
        let recorder = try SessionRecorder(root: root, metadata: meta)
        recorder.record(SessionEventKind.assistantReply, ["command_id": .string("cmd_1")], content: ["text": .string("secret")])
        let events = try lines(recorder.directory.appendingPathComponent("events.jsonl"))
        #expect(events[0]["command_id"] as? String == "cmd_1")
        #expect(events[0]["content"] == nil)
        #expect(recorder.mediaURL("audio", "u1.wav") == nil)
    }

    @Test func providesMediaFilesInsideTheSession() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let recorder = try SessionRecorder(root: root, metadata: metadata(Date()))
        let url = try #require(recorder.mediaURL("frames", "f1.jpg"))
        #expect(url.deletingLastPathComponent().lastPathComponent == "frames")
        #expect(url.path.hasPrefix(recorder.directory.path))
        #expect(FileManager.default.fileExists(atPath: url.deletingLastPathComponent().path))
    }

    @Test func writesMediaFilesPrivately() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let recorder = try SessionRecorder(root: root, metadata: metadata(Date()))
        let path = recorder.writeMedia(Data([1, 2, 3]), folder: "audio", name: "u1.wav")
        #expect(path == "audio/u1.wav")
        let url = recorder.directory.appendingPathComponent("audio/u1.wav")
        #expect(try Data(contentsOf: url) == Data([1, 2, 3]))
        let mode = try FileManager.default.attributesOfItem(atPath: url.path)[.posixPermissions] as? NSNumber
        #expect(mode?.intValue == 0o600)

        var meta = metadata(Date())
        meta.recordsContent = false
        let withoutContent = try SessionRecorder(root: root, metadata: meta)
        #expect(withoutContent.writeMedia(Data([1]), folder: "audio", name: "u1.wav") == nil)
    }

    @Test func finishingRecordsTheEndAndKeepsFilesPrivate() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        let recorder = try SessionRecorder(root: root, metadata: metadata(start), now: start)
        recorder.finish(reason: "stopped", now: start.addingTimeInterval(60))
        let archive = try SessionArchive(directory: recorder.directory)
        #expect(archive.metadata.endReason == "stopped")
        #expect(SessionMetadata.read(from: recorder.directory) == archive.metadata)
        #expect(archive.metadata.endedAt == start.addingTimeInterval(60))
        let manager = FileManager.default
        let directoryMode = try manager.attributesOfItem(atPath: recorder.directory.path)[.posixPermissions] as? NSNumber
        let eventsMode = try manager.attributesOfItem(atPath: recorder.directory.appendingPathComponent("events.jsonl").path)[.posixPermissions] as? NSNumber
        #expect(directoryMode?.intValue == 0o700)
        #expect(eventsMode?.intValue == 0o600)
    }

    @Test func eventsAfterFinishAreIgnored() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let recorder = try SessionRecorder(root: root, metadata: metadata(Date()))
        recorder.finish(reason: "stopped")
        recorder.record(SessionEventKind.notice, ["message": .string("late")])
        #expect(try SessionArchive(directory: recorder.directory).events.isEmpty)
    }

    @Test func defaultRootIsInApplicationSupport() {
        #expect(SessionRecorder.defaultRoot.path.hasSuffix("Application Support/OpenDive/sessions"))
    }

    @Test func listsSessionsNewestFirst() throws {
        let root = makeRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let older = try SessionRecorder(root: root, metadata: metadata(Date(timeIntervalSince1970: 1_800_000_000)),
                                        now: Date(timeIntervalSince1970: 1_800_000_000))
        let newer = try SessionRecorder(root: root, metadata: metadata(Date(timeIntervalSince1970: 1_800_000_600)),
                                        now: Date(timeIntervalSince1970: 1_800_000_600))
        try Data("x".utf8).write(to: root.appendingPathComponent("stray.jsonl"))
        #expect(SessionArchive.sessions(in: root) == [newer.directory, older.directory])
    }
}

@Suite("Session retention")
struct SessionRetentionTests {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)
    private let day: TimeInterval = 86_400

    private func entry(_ name: String, daysAgo: Double, megabytes: Int) -> SessionRetention.Entry {
        .init(name: name, startedAt: now.addingTimeInterval(-daysAgo * day), bytes: megabytes * 1_000_000)
    }

    @Test func removesSessionsOlderThanTheMaximumAge() {
        let doomed = SessionRetention.namesToRemove(
            [entry("old", daysAgo: 8, megabytes: 1), entry("new", daysAgo: 1, megabytes: 1)],
            now: now, maximumAge: 7 * day, maximumBytes: 2_000_000_000, keeping: [])
        #expect(doomed == ["old"])
    }

    @Test func removesTheOldestUntilUnderTheSizeLimit() {
        let doomed = SessionRetention.namesToRemove(
            [entry("a", daysAgo: 3, megabytes: 900), entry("b", daysAgo: 2, megabytes: 900), entry("c", daysAgo: 1, megabytes: 900)],
            now: now, maximumAge: 7 * day, maximumBytes: 2_000_000_000, keeping: [])
        #expect(doomed == ["a"])
    }

    @Test func neverRemovesTheActiveSession() {
        let doomed = SessionRetention.namesToRemove(
            [entry("active", daysAgo: 9, megabytes: 3000)],
            now: now, maximumAge: 7 * day, maximumBytes: 2_000_000_000, keeping: ["active"])
        #expect(doomed.isEmpty)
    }
}

@Suite("Session summary")
struct SessionSummaryTests {
    private func event(_ seq: Int, _ ms: Int, _ kind: String, _ meta: [String: LiveJSON] = [:], content: [String: LiveJSON]? = nil) -> SessionEvent {
        SessionEvent(seq: seq, ms: ms, time: "", kind: kind, meta: meta, content: content)
    }

    private var events: [SessionEvent] {
        [
            event(1, 0, SessionEventKind.sessionStarted),
            event(2, 900, SessionEventKind.serverEvent, ["type": .string("session.created")]),
            event(3, 2_000, SessionEventKind.userSpeechEnded, ["utterance": .number(1)]),
            event(4, 4_000, SessionEventKind.serverEvent, ["type": .string("computer.commands")]),
            event(5, 4_000, SessionEventKind.assistantReply, ["command_id": .string("c1")], content: ["text": .string("好的")]),
            event(6, 4_500, SessionEventKind.voiceAudible, ["latency_ms": .number(500)]),
            event(7, 5_000, SessionEventKind.actionFinished, ["command_id": .string("c2"), "action": .string("press"), "status": .string("succeeded")]),
            event(8, 5_200, SessionEventKind.actionFinished, ["command_id": .string("c3"), "action": .string("press"), "status": .string("failed"), "code": .string("opendive_frontmost")]),
            event(9, 9_000, SessionEventKind.userSpeechEnded, ["utterance": .number(2)]),
            event(10, 15_000, SessionEventKind.assistantReply, ["command_id": .string("c4")], content: ["text": .string("在")]),
            event(11, 20_000, SessionEventKind.sessionEnded, ["reason": .string("stopped")]),
        ]
    }

    @Test func countsWhatHappened() {
        let summary = SessionSummary(events: events)
        #expect(summary.durationMilliseconds == 20_000)
        #expect(summary.endReason == "stopped")
        #expect(summary.utterances == 2)
        #expect(summary.replies == 2)
        #expect(summary.actionsByStatus == ["succeeded": 1, "failed": 1])
        #expect(summary.actionsByCode == ["opendive_frontmost": 1])
    }

    @Test func measuresDelaysAfterSpeech() {
        let summary = SessionSummary(events: events)
        #expect(summary.firstServerEvent.values == [2_000])
        #expect(summary.firstReply.values == [2_000, 6_000])
        #expect(summary.voice.values == [500])
        #expect(summary.firstReply.median == 4_000)
        #expect(summary.firstReply.maximum == 6_000)
    }

    @Test func timelineShowsContentOrSaysItWasNotRecorded() {
        let lines = SessionTimeline.lines(events)
        #expect(lines.count == events.count)
        #expect(lines[4].contains("好的"))
        #expect(lines[7].contains("opendive_frontmost"))
        let withoutContent = SessionTimeline.lines([event(1, 1_234, SessionEventKind.assistantReply, ["command_id": .string("c1")])])
        #expect(withoutContent[0].hasPrefix("+00:01.234"))
        #expect(withoutContent[0].contains("not recorded"))
    }

    @Test func timelinePointsToThePictureBehindAnAction() {
        let action = event(1, 0, SessionEventKind.actionFinished, [
            "action": .string("click"), "status": .string("succeeded"), "frame": .string("frames/00004000.jpg"),
        ])
        #expect(SessionTimeline.lines([action])[0].hasSuffix("click → succeeded  frames/00004000.jpg"))
    }

    @Test func timelineNamesTheKeysAnActionUsed() {
        let press = event(1, 0, SessionEventKind.actionFinished, ["action": .string("press"), "key": .string("down"), "status": .string("succeeded")])
        #expect(SessionTimeline.lines([press])[0].hasSuffix("press down → succeeded"))
        let hotkey = event(2, 0, SessionEventKind.actionFinished, ["action": .string("hotkey"), "keys": .string("cmd+space"), "status": .string("succeeded")])
        #expect(SessionTimeline.lines([hotkey])[0].hasSuffix("hotkey cmd+space → succeeded"))
    }

    @Test func timelineSaysWhyATranscriptIsMissing() {
        let failed = event(1, 0, SessionEventKind.userTranscript, ["utterance": .number(1), "error": .string("cancelled")])
        #expect(SessionTimeline.lines([failed])[0].hasSuffix("transcription failed: cancelled"))
        let heard = event(2, 0, SessionEventKind.userTranscript, ["utterance": .number(2)], content: ["text": .string("你好")])
        #expect(SessionTimeline.lines([heard])[0].hasSuffix("你好"))
    }

    @Test func conversationPutsWhatWasSaidWhereItWasSaid() {
        let events = [
            event(1, 1_000, SessionEventKind.userSpeechStarted, ["utterance": .number(1)]),
            event(2, 2_000, SessionEventKind.userSpeechEnded, ["utterance": .number(1)]),
            event(3, 3_000, SessionEventKind.assistantReply, ["command_id": .string("c1")], content: ["text": .string("好的")]),
            event(4, 4_500, SessionEventKind.userTranscript, ["utterance": .number(1)], content: ["text": .string("打开 2048")]),
            event(5, 6_000, SessionEventKind.userSpeechEnded, ["utterance": .number(2)]),
            event(6, 8_000, SessionEventKind.userTranscript, ["utterance": .number(2), "error": .string("cancelled")]),
            event(7, 9_000, SessionEventKind.userSpeechEnded, ["utterance": .number(3)]),
            event(8, 9_500, SessionEventKind.assistantReply, ["command_id": .string("c2")]),
        ]
        #expect(SessionConversation.lines(events) == [
            "+00:02.000  user       打开 2048",
            "+00:03.000  assistant  好的",
            "+00:06.000  user       (transcription failed: cancelled)",
            "+00:09.000  user       (no transcript)",
            "+00:09.500  assistant  (content not recorded)",
        ])
    }

    @Test func countsTranscripts() {
        let summary = SessionSummary(events: [
            event(1, 0, SessionEventKind.userTranscript, ["utterance": .number(1)], content: ["text": .string("a")]),
            event(2, 0, SessionEventKind.userTranscript, ["utterance": .number(2), "error": .string("cancelled")]),
        ])
        #expect(summary.transcripts == 1)
        #expect(summary.transcriptFailures == 1)
    }

    @Test func timelineFiltersByKindPrefix() {
        let lines = SessionTimeline.lines(events, kindPrefix: "action.")
        #expect(lines.count == 2)
    }
}
