import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Live keyboard rules")
struct LiveKeyboardRulesTests {
    private func decide(
        typing: Bool = false,
        frontmostIsSelf: Bool = false,
        hasFocusedElement: Bool = true,
        focusedIsSecure: Bool = false
    ) -> LiveKeyboardDecision {
        LiveKeyboardRules.decide(
            typing: typing,
            frontmostIsSelf: frontmostIsSelf,
            hasFocusedElement: hasFocusedElement,
            focusedIsSecure: focusedIsSecure
        )
    }

    @Test func keysWorkWithoutAFocusedElement() {
        #expect(decide(hasFocusedElement: false) == .allow(trackFocusedElement: false))
        #expect(decide(typing: true, hasFocusedElement: false) == .allow(trackFocusedElement: false))
    }

    @Test func aFocusedElementIsTrackedDuringInput() {
        #expect(decide() == .allow(trackFocusedElement: true))
        #expect(decide(typing: true) == .allow(trackFocusedElement: true))
    }

    @Test func neverTypesIntoAPasswordField() {
        #expect(decide(typing: true, focusedIsSecure: true) == .block(.secureField))
    }

    @Test func keysStillWorkInAPasswordField() {
        #expect(decide(focusedIsSecure: true) == .allow(trackFocusedElement: true))
    }

    @Test func neverSendsInputToOpenDiveItself() {
        #expect(decide(frontmostIsSelf: true) == .block(.openDiveIsFrontmost))
        #expect(decide(typing: true, frontmostIsSelf: true) == .block(.openDiveIsFrontmost))
    }
}

@Suite("Key codes for held keys")
struct HeldKeyCodeTests {
    @Test func resolvesNamedKeysWithTheirIntrinsicFlags() throws {
        let up = try #require(KeyCodes.key("up"))
        #expect(up.code == 126)
        #expect(up.flags == [.maskNumericPad, .maskSecondaryFn])
        let space = try #require(KeyCodes.key("space"))
        #expect(space.code == 49)
        #expect(space.flags == [])
    }

    @Test func resolvesCharacterKeysThroughTheLayout() throws {
        #expect(try #require(KeyCodes.key("a")).code == 0)
        #expect(try #require(KeyCodes.key("a", characterKeyCodes: ["a": 12])).code == 12)
    }

    @Test func doesNotResolveModifiersOrUnknownNames() {
        #expect(KeyCodes.key("cmd") == nil)
        #expect(KeyCodes.key("warp") == nil)
    }
}
