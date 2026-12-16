import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session event tail")
struct SessionEventTailTests {
    private func line(_ seq: Int, _ kind: String) -> String {
        #"{"kind":"\#(kind)","ms":\#(seq * 10),"seq":\#(seq),"time":"t"}"# + "\n"
    }

    @Test func readsOnlyWhatWasAddedSinceLastTime() throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("tail-\(UUID().uuidString).jsonl")
        defer { try? FileManager.default.removeItem(at: file) }
        var tail = SessionEventTail(file: file)
        #expect(tail.readNew().isEmpty)

        try Data((line(1, "session.started") + line(2, "notice")).utf8).write(to: file)
        #expect(tail.readNew().map(\.seq) == [1, 2])
        #expect(tail.readNew().isEmpty)

        let handle = try FileHandle(forWritingTo: file)
        try handle.seekToEnd()
        let third = line(3, "assistant.reply")
        try handle.write(contentsOf: Data(third.prefix(10).utf8))
        #expect(tail.readNew().isEmpty)
        try handle.write(contentsOf: Data(third.dropFirst(10).utf8))
        try handle.close()
        #expect(tail.readNew().map(\.kind) == ["assistant.reply"])
    }
}
