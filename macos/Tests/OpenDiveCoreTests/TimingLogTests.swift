import Foundation
import Testing
@testable import OpenDiveCore

final class TimingFixture {
    let log: TimingLog
    private let directory: URL
    private let file: URL

    init(start: TimeInterval = ProcessInfo.processInfo.systemUptime) throws {
        directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        log = try TimingLog(directory: directory, start: start)
        file = try #require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
    }

    deinit {
        log.finish()
        try? FileManager.default.removeItem(at: directory)
    }

    var rows: [[String: Any]] {
        get throws {
            try String(contentsOf: file, encoding: .utf8).split(separator: "\n").map {
                try #require(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])
            }
        }
    }

    var names: [String] {
        get throws { try rows.compactMap { $0["event"] as? String } }
    }
}

struct TimingLogTests {
    @Test func interruptionEventsCarryOnlyTheCurrentTurnAndSuppliedTime() throws {
        let fixture = try TimingFixture(start: 10)
        fixture.log.record(.speechStarted, at: 10.1)
        fixture.log.record(.playbackMuted, at: 10.223)
        fixture.log.record(.takeover, at: 10.33)
        fixture.log.record(.inputReleased, at: 10.341)
        #expect(try fixture.names == ["speechStarted", "playbackMuted", "takeover", "inputReleased"])
        #expect(try fixture.rows.compactMap { $0["ms"] as? Int } == [100, 223, 330, 341])
        #expect(try fixture.rows.allSatisfy { Set($0.keys) == ["event", "turn", "ms"] && $0["turn"] as? Int == 1 })
    }

    @Test func recordsLastVoicedFrameSeparatelyFromDetectorReceipt() throws {
        let fixture = try TimingFixture(start: 10)
        fixture.log.record(.speechStarted, at: 10.1)
        fixture.log.speechEnded(at: 11.2, receivedAt: 11.712)
        #expect(try fixture.names == ["speechStarted", "speechEnded", "vadCommitted"])
        #expect(try fixture.rows.compactMap { $0["ms"] as? Int } == [100, 1200, 1712])
        #expect(try fixture.rows.compactMap { $0["turn"] as? Int } == [1, 1, 1])
    }

    @Test func separatesRejectionsAndDispatchedResultsWithoutPrivateContent() throws {
        let fixture = try TimingFixture()
        let command = SessionCommand.action(.typeText("private input"))
        fixture.log.actionEnded(command, dispatched: false, result: nil)
        fixture.log.actionEnded(command, dispatched: true, result: "typed private input")
        fixture.log.actionEnded(command, dispatched: true, result: "paused: private reason")
        fixture.log.actionEnded(command, dispatched: true, result: nil)
        fixture.log.actionEnded(.confirm(milliseconds: 1000, x: 123, y: 456), dispatched: false, result: nil)
        #expect(try fixture.names == ["actionBlocked", "actionFinished", "actionFailed", "actionFailed", "actionBlocked"])
        #expect(try fixture.rows.compactMap { $0["action"] as? String } == ["type", "type", "type", "type", "click"])
        for row in try fixture.rows {
            #expect(Set(row.keys) == ["event", "turn", "ms", "action"])
        }
    }
}
