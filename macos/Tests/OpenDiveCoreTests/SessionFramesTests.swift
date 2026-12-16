import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session frames")
struct SessionFramesTests {
    private let start = Date(timeIntervalSince1970: 1_800_000_000)

    private func makeRecorder(recordsContent: Bool = true) throws -> SessionRecorder {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("opendive-frames-\(UUID().uuidString)")
        let metadata = SessionMetadata(appVersion: "test", osVersion: "27", startedAt: start, recordsContent: recordsContent)
        return try SessionRecorder(root: root, metadata: metadata)
    }

    private func cleanUp(_ recorder: SessionRecorder) {
        try? FileManager.default.removeItem(at: recorder.directory.deletingLastPathComponent())
    }

    private func savedFrames(_ recorder: SessionRecorder) -> [String] {
        let folder = recorder.directory.appendingPathComponent("frames")
        return ((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []).sorted()
    }

    /// Offers a frame every half second from `from` to `to` seconds, as the capture would.
    private func offer(_ frames: SessionFrameRecorder, from: Double, to: Double) {
        for tenth in stride(from: Int(from * 10), through: Int(to * 10), by: 5) {
            let seconds = Double(tenth) / 10
            let date = start.addingTimeInterval(seconds)
            if frames.wantsFrame(at: date) {
                frames.add(Data("frame \(seconds)".utf8), at: date, ms: Int(seconds * 1000))
            }
        }
    }

    @Test func keepsAboutTwoFramesASecond() throws {
        let recorder = try makeRecorder()
        defer { cleanUp(recorder) }
        let frames = SessionFrameRecorder(recorder: recorder)
        #expect(frames.wantsFrame(at: start))
        frames.add(Data("a".utf8), at: start, ms: 0)
        #expect(!frames.wantsFrame(at: start.addingTimeInterval(0.2)))
        #expect(frames.wantsFrame(at: start.addingTimeInterval(0.5)))
    }

    @Test func savesAPictureEveryTwoSeconds() throws {
        let recorder = try makeRecorder()
        defer { cleanUp(recorder) }
        let frames = SessionFrameRecorder(recorder: recorder)
        offer(frames, from: 0, to: 4.5)
        #expect(savedFrames(recorder) == ["00000000.jpg", "00002000.jpg", "00004000.jpg"])
        let saved = try Data(contentsOf: recorder.directory.appendingPathComponent("frames/00002000.jpg"))
        #expect(saved == Data("frame 2.0".utf8))
    }

    @Test func savesThePictureClosestToWhenACommandWasDecided() throws {
        let recorder = try makeRecorder()
        defer { cleanUp(recorder) }
        let frames = SessionFrameRecorder(recorder: recorder)
        offer(frames, from: 0, to: 9.5)
        let path = frames.path(closestTo: start.addingTimeInterval(3.3))
        #expect(path == "frames/00003500.jpg")
        #expect(savedFrames(recorder).contains("00003500.jpg"))
        #expect(frames.path(closestTo: start.addingTimeInterval(3.4)) == path)
        #expect(frames.path(closestTo: start.addingTimeInterval(4.1)) == "frames/00004000.jpg")
    }

    @Test func noPictureWhenNoneIsCloseEnough() throws {
        let recorder = try makeRecorder()
        defer { cleanUp(recorder) }
        let frames = SessionFrameRecorder(recorder: recorder)
        #expect(frames.path(closestTo: start) == nil)
        offer(frames, from: 0, to: 2)
        #expect(frames.path(closestTo: start.addingTimeInterval(20)) == nil)
    }

    @Test func keepsPicturesForSlowDecisionsButNotLonger() throws {
        let recorder = try makeRecorder()
        defer { cleanUp(recorder) }
        let frames = SessionFrameRecorder(recorder: recorder)
        offer(frames, from: 0, to: 35)
        #expect(frames.path(closestTo: start.addingTimeInterval(3)) == nil)
        #expect(frames.path(closestTo: start.addingTimeInterval(5.6)) == "frames/00005500.jpg")
    }

    @Test func wantsNothingWhenContentIsOff() throws {
        let recorder = try makeRecorder(recordsContent: false)
        defer { cleanUp(recorder) }
        let frames = SessionFrameRecorder(recorder: recorder)
        #expect(!frames.wantsFrame(at: start))
        frames.add(Data("a".utf8), at: start, ms: 0)
        #expect(frames.path(closestTo: start) == nil)
        #expect(savedFrames(recorder).isEmpty)
    }
}
