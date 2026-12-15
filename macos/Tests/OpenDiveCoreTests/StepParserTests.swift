import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Streaming step protocol")
struct StepParserTests {
    private func parse(_ text: String) -> [StepOutput] {
        var parser = StepParser()
        return parser.append(text) + parser.finish()
    }

    @Test func acceptsThePersonaGrammar() {
        let examples: [(String, SessionCommand)] = [
            ("click 512 88", .action(.click(x: 512, y: 88, button: .left, count: 1))),
            ("double 140 302", .action(.click(x: 140, y: 302, button: .left, count: 2))),
            ("right 400 260", .action(.click(x: 400, y: 260, button: .right, count: 1))),
            ("move 1000 0", .action(.move(x: 1000, y: 0))),
            ("drag 1 2 3 4", .action(.drag(fromX: 1, fromY: 2, toX: 3, toY: 4))),
            ("scroll 500 600 -4 5", .action(.scroll(x: 500, y: 600, dx: -4, dy: 5))),
            (#"type "hi \"there\"\n你好""#, .action(.typeText("hi \"there\"\n你好"))),
            ("press command+shift+z", .action(.pressKeys(["cmd", "shift", "z"]))),
            (#"open "System Settings""#, .action(.openApp("System Settings"))),
            (#"url "https://example.com""#, .action(.openURL(URL(string: "https://example.com")!))),
            (#"point 870 42 "Wi-Fi""#, .action(.point(x: 870, y: 42, label: "Wi-Fi"))),
            (#"circle 500 400 220 80 "Total due""#, .action(.circle(x: 500, y: 400, width: 220, height: 80, label: "Total due"))),
            ("clear", .action(.clearMarks)),
            ("confirm 3000 640 712", .confirm(milliseconds: 3000, x: 640, y: 712)),
            ("confirm cancel", .cancelConfirmation),
            ("wait 80", .action(.wait(milliseconds: 80))),
        ]
        for (line, command) in examples {
            #expect(parse(line) == [.command(command, line)])
            var parser = StepParser()
            let fragments = line.flatMap { parser.append(String($0)) }
            #expect(fragments.isEmpty)
            #expect(parser.append("\n") == [.command(command, line)])
        }
        #expect(parse("wait until 42.5") == [.waitUntil(42.5)])
    }

    @Test func deliversSentencesAndCommandsAsTheyBecomeComplete() {
        var parser = StepParser()
        #expect(parser.append("op").isEmpty)
        #expect(parser.append("en \"Not").isEmpty)
        #expect(parser.append("es\"\r\nHi. How") == [.command(.action(.openApp("Notes")), #"open "Notes""#), .speech("Hi.")])
        #expect(parser.append(" are you?\n\n你好。没") == [.speech("How are you?"), .speech("你好。")])
        #expect(parser.append("问题！\nclick 1").first == .speech("没问题！"))
        #expect(parser.append("0 2").isEmpty)
        #expect(parser.finish() == [.command(.action(.click(x: 10, y: 2, button: .left, count: 1)), "click 10 2")])
        #expect(parser.finish().isEmpty)
        #expect(parse("open the window for me.") == [.speech("open the window for me.")])
    }

    @Test func refusesMalformedCommandsAndDoesNotReadThemOutLoud() {
        for line in [
            "click 3", "click 3 4.", "click 3 4 more", "double -1 10", "right 1001 1",
            "move nan 0", "drag 0 4 4 inf", "scroll 1 1 3 1000", "clear extra",
            "point 2 4 bad", #"circle 2 4 -1 8 "x""#, "press cmd++k", "press cmd+a+d", "press nope",
            #"url "file:///tmp""#, #"url "javascript:void(0)""#, #"url "https://me:secret@example.com""#,
            #"open """#, #"open "Notes" extra"#, #"type "unterminated"#, #"type "hello" "more""#,
            "confirm -1 0 0", "confirm 1 0 0", "confirm 3000 1111 0", "confirm cancel extra",
            "wait 0", "wait 10001", "wait until nan", "wait until -40", "type \"\(String(repeating: "a", count: 5001))\"",
        ] {
            let result = parse(line)
            guard result.count == 1, case .invalid = result.first else {
                Issue.record("Expected exactly one rejection for \(line.prefix(50))")
                continue
            }
        }
    }
}
