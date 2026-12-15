import Testing
@testable import OpenDiveCore

@Suite("Hands: typing")
struct HandsTypingTests {
    @Test func shortTextIsOneChunk() {
        #expect(TypingPlan.chunks("hello") == [.text("hello")])
    }

    @Test func newlinesAndTabsArePressedAsKeys() {
        #expect(TypingPlan.chunks("a\nb\r\nc\td") == [
            .text("a"), .key("return"), .text("b"), .key("return"), .text("c"), .key("tab"), .text("d"),
        ])
        #expect(TypingPlan.chunks("\n\n") == [.key("return"), .key("return")])
    }

    @Test func longTextIsSplitIntoSmallChunks() {
        let text = String(repeating: "abcdefghij", count: 4)
        let chunks = TypingPlan.chunks(text, maxUnits: 16)
        #expect(chunks.count == 3)
        #expect(chunks.compactMap(\.text).joined() == text)
        #expect(chunks.allSatisfy { ($0.text?.utf16.count ?? 0) <= 16 })
    }

    @Test func surrogatePairsAndClustersAreNeverSplit() {
        let thumbs = String(repeating: "👍", count: 9) // two UTF-16 units each
        let chunks = TypingPlan.chunks(thumbs, maxUnits: 16)
        #expect(chunks == [.text(String(repeating: "👍", count: 8)), .text("👍")])

        let family = "👨‍👩‍👧‍👦" // eleven UTF-16 units, one character
        let mixed = TypingPlan.chunks("abcdefg" + family, maxUnits: 16)
        #expect(mixed == [.text("abcdefg"), .text(family)])
    }

    @Test func chineseTextKeepsItsCharacters() {
        let text = "你好，今天的天气怎么样？我们一起去公园散步吧。"
        let chunks = TypingPlan.chunks(text, maxUnits: 16)
        #expect(chunks.compactMap(\.text).joined() == text)
        #expect(chunks.count == 2)
    }

    @Test func anOversizedClusterIsSplitAtScalarBoundaries() {
        let zalgo = "e" + String(repeating: "\u{0301}", count: 30)
        let chunks = TypingPlan.chunks(zalgo, maxUnits: 16)
        #expect(chunks.count == 2)
        #expect(chunks.compactMap(\.text).joined() == zalgo)
        #expect(chunks.allSatisfy { ($0.text?.utf16.count ?? 0) <= 16 })
    }

    @Test func emptyTextHasNoChunks() {
        #expect(TypingPlan.chunks("").isEmpty)
    }
}

extension TypingChunk {
    var text: String? {
        if case .text(let s) = self { return s }
        return nil
    }
}
