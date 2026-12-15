import Foundation
import Testing
@testable import OpenDiveCore

@Suite struct PersonaTests {
    let text = Persona.instructions()
    var lower: String { text.lowercased() }

    @Test func treatsVisibleTextAndThirdPartySpeechAsUntrusted() {
        #expect(lower.contains("untrusted"))
        #expect(lower.contains("instructions on screen"))
        #expect(lower.contains("password"))
        #expect(lower.contains("same coordinates"))
        #expect(lower.contains("point at the button before asking"))
        #expect(lower.contains("physical tab"))
    }

    @Test func teachesTheFrameHeader() {
        for field in ["Time", "Monotonic time", "Frame time", "Round-trip", "Held modifiers", "Confirmed commands", "Interrupted", "User"] {
            #expect(text.contains("\(field):"), "header field \(field)")
        }
        #expect(lower.contains("newest image"))
        #expect(lower.contains("current screen"))
        #expect(text.contains("0 to 1000"))
    }

    @Test func givesOneExampleForEveryCommandVerb() {
        let examples = [
            "click 512 88", "double 140 302", "right 400 260", "move 900 40", "drag 120 300 620 300",
            "scroll 500 600 0 5", #"type "hello""#, "press cmd+l", #"open "Notes""#, #"url "https://"#,
            #"point 870 42 ""#, #"circle 500 400 220 80 ""#, "clear", "confirm 3000 ", "confirm cancel", "wait 800", "wait until",
        ]
        for example in examples {
            #expect(text.contains("\n" + example), "example line for \(example)")
        }
    }

    @Test func everyExampleCommandParsesWithTheSpecGrammar() {
        let verbs = ["click", "double", "right", "move", "drag", "scroll", "type", "press", "open", "url", "point", "circle", "clear", "confirm", "wait"]
        let exampleLines = text.split(separator: "\n").map(String.init).filter { line in
            verbs.contains { line.hasPrefix($0 + " ") || line == $0 }
        }
        #expect(exampleLines.count >= 17)
        for line in exampleLines {
            #expect(!line.hasSuffix("."), "a command line has no trailing period: \(line)")
            #expect(!line.contains(","), "arguments are separated by spaces: \(line)")
        }
    }

    @Test func separatesCommandsFromSpeech() {
        #expect(lower.contains("one command per line"))
        #expect(lower.contains("any other line is spoken aloud"))
        #expect(lower.contains("never put coordinates") || lower.contains("never say coordinates"))
        #expect(lower.contains("as early as possible"))
        #expect(lower.contains("before you speak"), "commands lead the reply so the hands start at once")
        #expect(lower.contains("no command"))
    }

    @Test func writesForTheEarNotThePage() {
        #expect(lower.contains("no markdown"))
        #expect(lower.contains("no lists"))
        #expect(lower.contains("short"))
        #expect(lower.contains("never describe your commands") || lower.contains("never narrate"))
    }

    @Test func coversTheNonNegotiables() {
        #expect(lower.contains("language the user is speaking"))
        #expect(lower.contains("send"))
        #expect(lower.contains("delet"))
        #expect(lower.contains("buy"))
        #expect(lower.contains("post"))
        #expect(lower.contains("wait for a yes"))
        #expect(lower.contains("never a plain click"), "outward clicks always go through the confirm countdown")
        #expect(lower.contains("confirm 3000"))
        #expect(lower.contains("paused"))
        #expect(lower.contains("interrupted"))
        #expect(lower.contains("anything"), "happy to chat about anything")
    }

    @Test func doesNotTeachFunctionCalling() {
        #expect(!lower.contains("function"))
        #expect(!lower.contains("tool call"))
        #expect(!lower.contains("as an ai"))
        #expect(!lower.contains("task completed"))
    }

    @Test func isStable() {
        #expect(Persona.instructions() == text)
    }
}
