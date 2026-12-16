import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session story")
struct SessionStoryTests {
    private func event(_ ms: Int, _ kind: String, _ meta: [String: LiveJSON] = [:], content: [String: LiveJSON]? = nil) -> SessionEvent {
        SessionEvent(seq: ms, ms: ms, time: "", kind: kind, meta: meta, content: content)
    }

    private func action(_ ms: Int, _ name: String, _ meta: [String: LiveJSON] = [:], status: String = "succeeded",
                        code: String? = nil, content: [String: LiveJSON]? = nil) -> SessionEvent {
        var all = meta
        all["action"] = .string(name)
        all["status"] = .string(status)
        if let code { all["code"] = .string(code) }
        return event(ms, SessionEventKind.actionFinished, all, content: content)
    }

    @Test func tellsTheConversationWithWhatWasSaidWhereItWasSaid() {
        let items = SessionStory.items([
            event(100, SessionEventKind.sessionStarted),
            event(2_000, SessionEventKind.userSpeechEnded, ["utterance": .number(1)]),
            event(3_000, SessionEventKind.assistantReply, content: ["text": .string("好的")]),
            action(3_001, "computer.label"),
            event(4_000, SessionEventKind.userTranscript, ["utterance": .number(1), "audio": .string("audio/u1.wav")],
                  content: ["text": .string("画一只猫")]),
        ])
        #expect(items.map(\.kind) == [
            .user(text: "画一只猫", audio: "audio/u1.wav"),
            .assistant(text: "好的"),
        ])
        #expect(items.map(\.ms) == [2_000, 3_000])
    }

    @Test func saysWhenWhatWasSaidHasNoText() {
        let items = SessionStory.items([
            event(1_000, SessionEventKind.userSpeechEnded, ["utterance": .number(1)]),
            event(2_000, SessionEventKind.userSpeechEnded, ["utterance": .number(2)]),
            event(2_500, SessionEventKind.userTranscript, ["utterance": .number(2), "audio": .string("audio/u2.wav"), "error": .string("cancelled")]),
        ])
        #expect(items.map(\.kind) == [
            .user(text: "(no transcript)", audio: nil),
            .user(text: "(transcription failed)", audio: "audio/u2.wav"),
        ])
    }

    @Test func groupsRepeatedActionsAndShowsTheScreenAfterThem() {
        let items = SessionStory.items([
            action(10_000, "computer.line"),
            action(10_100, "computer.line"),
            action(10_200, "computer.line"),
            action(11_000, "sleep", ["sleep_ms": .number(200)]),
            action(12_000, "computer.clear"),
        ], pictures: [9_000, 10_150, 11_000, 13_000])
        #expect(items.map(\.kind) == [
            .activity(text: "Drew 3 lines", picture: "frames/00011000.jpg", problem: false),
            .activity(text: "Cleared the drawings", picture: nil, problem: false),
        ])
    }

    @Test func namesKeysAndTypedText() {
        let items = SessionStory.items([
            action(1_000, "press", ["key": .string("down")]),
            action(1_100, "press", ["key": .string("left")]),
            action(1_200, "press", ["key": .string("down")]),
            event(1_500, SessionEventKind.assistantReply, content: ["text": .string("继续")]),
            action(2_000, "text", ["characters": .number(5)], content: ["text": .string("hello")]),
            action(3_000, "text", ["characters": .number(8)]),
            action(4_000, "hotkey", ["keys": .string("cmd+space")]),
            action(5_000, "click", ["button": .string("left"), "count": .number(2)]),
        ])
        #expect(items.map(\.text) == [
            "Pressed ↓ ← ↓",
            "继续",
            "Typed “hello”",
            "Typed 8 characters",
            "Pressed cmd+space",
            "Double-clicked",
        ])
    }

    @Test func explainsActionsThatDidNotHappen() {
        let items = SessionStory.items([
            action(1_000, "press", ["key": .string("up")], status: "failed", code: "opendive_frontmost"),
            action(1_100, "press", ["key": .string("up")], status: "failed", code: "opendive_frontmost"),
            action(2_000, "click", status: "skipped", code: "user_input"),
            action(3_000, "unsupported", ["type": .string("computer.circle")], status: "failed", code: "unsupported"),
        ])
        #expect(items.map(\.kind) == [
            .activity(text: "Couldn't press ↑ ↑: OpenDive was in front", picture: nil, problem: true),
            .activity(text: "Couldn't click: you were using the mouse or keyboard", picture: nil, problem: true),
            .activity(text: "Couldn't run computer.circle: OpenDive can't do that yet", picture: nil, problem: true),
        ])
    }

    @Test func mergesRepeatedTakeovers() {
        let items = SessionStory.items([
            event(1_000, SessionEventKind.takeoverBegan),
            event(1_500, SessionEventKind.takeoverEnded),
            event(2_000, SessionEventKind.takeoverBegan),
            event(2_500, SessionEventKind.takeoverEnded),
            event(3_000, SessionEventKind.takeoverBegan),
            event(4_000, SessionEventKind.userSpeechEnded, ["utterance": .number(1)]),
            event(5_000, SessionEventKind.takeoverEnded),
        ])
        #expect(items.map(\.text) == ["You took control 3 times", "(no transcript)", "You let go"])
    }

    @Test func showsSafetyReviewsTakeoversAndTheEnd() {
        let blocked: LiveJSON = .object([
            "type": .string("computer.safety.finished"),
            "outcome": .string("blocked"),
            "explanation": .string("Action: Click Stop.\nReason: Not allowed."),
        ])
        let items = SessionStory.items([
            event(1_000, SessionEventKind.serverEvent, ["type": .string("computer.safety.finished")], content: ["event": blocked]),
            event(2_000, SessionEventKind.takeoverBegan),
            event(3_000, SessionEventKind.takeoverEnded),
            event(4_000, SessionEventKind.sessionEnded, ["reason": .string("failed"), "message": .string("The connection failed.")]),
        ])
        #expect(items.map(\.kind) == [
            .activity(text: "Blocked: Click Stop. Not allowed.", picture: nil, problem: true),
            .note(text: "You took control"),
            .note(text: "Session ended: The connection failed."),
        ])
    }
}
