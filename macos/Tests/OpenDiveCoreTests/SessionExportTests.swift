import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session export")
struct SessionExportTests {
    private func entries(_ zip: URL) throws -> [String] {
        let unzip = Process()
        unzip.executableURL = URL(fileURLWithPath: "/usr/bin/unzip")
        unzip.arguments = ["-Z1", zip.path]
        let pipe = Pipe()
        unzip.standardOutput = pipe
        try unzip.run()
        unzip.waitUntilExit()
        return String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            .split(separator: "\n").map(String.init).sorted()
    }

    @Test func packsASessionWithOrWithoutItsMedia() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("opendive-export-test-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: root) }
        let recorder = try SessionRecorder(root: root, metadata: SessionMetadata(appVersion: "t", osVersion: "27", startedAt: Date()))
        _ = recorder.writeMedia(Data([1]), folder: "audio", name: "u1.wav")
        let name = recorder.directory.lastPathComponent

        let full = root.appendingPathComponent("full.zip")
        try SessionExport.zip(recorder.directory, to: full, withoutMedia: false)
        #expect(try entries(full).contains("\(name)/audio/u1.wav"))
        #expect(try entries(full).contains("\(name)/events.jsonl"))

        let light = root.appendingPathComponent("light.zip")
        try SessionExport.zip(recorder.directory, to: light, withoutMedia: true)
        #expect(try !entries(light).contains { $0.contains("audio") })
        #expect(try entries(light).contains("\(name)/session.json"))
    }
}
