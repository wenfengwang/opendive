import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Hands: key chords")
struct HandsKeyChordTests {
    typealias Stroke = KeyChord.Stroke

    @Test func shortcutHoldsTheModifierAroundTheKey() throws {
        let chord = try KeyChord(["cmd", "l"])
        #expect(chord.strokes == [
            Stroke(keyCode: 55, isDown: true, flags: .maskCommand),
            Stroke(keyCode: 37, isDown: true, flags: .maskCommand),
            Stroke(keyCode: 37, isDown: false, flags: .maskCommand),
            Stroke(keyCode: 55, isDown: false, flags: []),
        ])
    }

    @Test func modifiersArePressedInOrderAndReleasedInReverse() throws {
        let chord = try KeyChord(["shift", "cmd", "t"])
        let both: CGEventFlags = [.maskShift, .maskCommand]
        #expect(chord.strokes == [
            Stroke(keyCode: 56, isDown: true, flags: .maskShift),
            Stroke(keyCode: 55, isDown: true, flags: both),
            Stroke(keyCode: 17, isDown: true, flags: both),
            Stroke(keyCode: 17, isDown: false, flags: both),
            Stroke(keyCode: 55, isDown: false, flags: .maskShift),
            Stroke(keyCode: 56, isDown: false, flags: []),
        ])
    }

    @Test func namedKeysUseTheirVirtualKeyCodes() throws {
        let expected: [String: UInt16] = [
            "return": 36, "tab": 48, "space": 49, "delete": 51, "escape": 53, "forward_delete": 117,
            "home": 115, "end": 119, "page_up": 116, "page_down": 121,
            "left": 123, "right": 124, "down": 125, "up": 126,
            "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
            "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
        ]
        for (name, code) in expected {
            #expect(try KeyChord([name]).strokes.first?.keyCode == code, "\(name)")
        }
        #expect(Set(expected.keys) == KeyNames.named, "every named key has a key code")
    }

    @Test func everyCharacterKeyHasAUSKeyCode() throws {
        for name in KeyNames.characters {
            #expect(KeyCodes.usCharacters[name] != nil, "\(name)")
        }
        #expect(try KeyChord(["a"]).strokes.first?.keyCode == 0)
        #expect(try KeyChord(["z"]).strokes.first?.keyCode == 6)
        #expect(try KeyChord(["1"]).strokes.first?.keyCode == 18)
        #expect(try KeyChord(["/"]).strokes.first?.keyCode == 44)
    }

    @Test func arrowsCarryTheFlagsAHardwareKeyboardSends() throws {
        let chord = try KeyChord(["option", "left"])
        let arrow: CGEventFlags = [.maskAlternate, .maskNumericPad, .maskSecondaryFn]
        #expect(chord.strokes[1] == Stroke(keyCode: 123, isDown: true, flags: arrow))
        #expect(chord.strokes.last == Stroke(keyCode: 58, isDown: false, flags: []))
        #expect(try KeyChord(["f5"]).strokes.first?.flags == .maskSecondaryFn)
    }

    @Test func aModifierAloneIsPressedAndReleased() throws {
        #expect(try KeyChord(["fn"]).strokes == [
            Stroke(keyCode: 63, isDown: true, flags: .maskSecondaryFn),
            Stroke(keyCode: 63, isDown: false, flags: []),
        ])
    }

    @Test func synonymsAndDuplicatesAreAccepted() throws {
        #expect(try KeyChord(["Command", "cmd", "Enter"]) == KeyChord(["cmd", "return"]))
    }

    @Test func theCurrentKeyboardLayoutDecidesCharacterKeys() throws {
        // On a French AZERTY layout the "z" key sits where US has "w".
        var layout = KeyCodes.usCharacters
        layout["z"] = 13
        layout["w"] = 6
        let undo = try KeyChord(["cmd", "z"], characterKeyCodes: layout)
        #expect(undo.strokes[1].keyCode == 13)
    }

    @Test func charactersMissingFromTheLayoutFallBackToUS() throws {
        let chord = try KeyChord(["cmd", "z"], characterKeyCodes: ["a": 0])
        #expect(chord.strokes[1].keyCode == 6)
    }

    @Test func unknownOrEmptyKeysAreRejected() {
        #expect(throws: ToolError.self) { try KeyChord(["hyper"]) }
        #expect(throws: ToolError.self) { try KeyChord([]) }
    }

    @Test func releaseStrokesUndoEverythingHeld() throws {
        let chord = try KeyChord(["cmd", "shift", "t"])
        // Cancelled after the first three strokes: cmd, shift and t are down.
        let release = chord.releaseStrokes(afterPosting: 3)
        #expect(release.map(\.keyCode) == [17, 56, 55])
        #expect(release.allSatisfy { !$0.isDown })
        #expect(release.last?.flags == [])
        #expect(chord.releaseStrokes(afterPosting: chord.strokes.count).isEmpty)
        #expect(chord.releaseStrokes(afterPosting: 0).isEmpty)
    }
}
