import Testing
@testable import OpenDiveCore

@Suite("Sentence splitter")
struct VoiceSentenceSplitterTests {
    /// Feeds the deltas one by one and returns every sentence, including the final flush.
    private func split(_ deltas: [String], softLimit: Int = 1_000) -> [String] {
        var splitter = SentenceSplitter(softLimit: softLimit)
        var sentences: [String] = []
        for delta in deltas { sentences += splitter.append(delta) }
        return sentences + splitter.finish()
    }

    /// Feeds the text one character at a time, the worst case for streaming.
    private func splitByCharacter(_ text: String) -> [String] {
        split(text.map { String($0) })
    }

    @Test func splitsEnglishSentences() {
        let text = "Sure, opening Safari now. Want me to search for it? Done!"
        let expected = ["Sure, opening Safari now.", "Want me to search for it?", "Done!"]
        #expect(split([text]) == expected)
        #expect(splitByCharacter(text) == expected)
    }

    @Test func splitsChineseSentencesWithoutSpaces() {
        let text = "好的，我来打开邮件。你要发给谁？找到了！先确认一下；可以吗…"
        let expected = ["好的，我来打开邮件。", "你要发给谁？", "找到了！", "先确认一下；", "可以吗…"]
        #expect(split([text]) == expected)
        #expect(splitByCharacter(text) == expected)
    }

    @Test func emitsASentenceAsSoonAsItIsComplete() {
        var splitter = SentenceSplitter()
        #expect(splitter.append("Opening it").isEmpty)
        #expect(splitter.append(" now.").isEmpty)           // a period at the end may still be "3." of "3.5"
        #expect(splitter.append(" Then") == ["Opening it now."])
        #expect(splitter.append(" I'll").isEmpty)
        #expect(splitter.finish() == ["Then I'll"])
    }

    @Test func chineseTerminatorWaitsOnlyForClosingMarks() {
        var splitter = SentenceSplitter()
        #expect(splitter.append("他说：“好的。").isEmpty)
        #expect(splitter.append("”然后") == ["他说：“好的。”"])
        #expect(splitter.finish() == ["然后"])
    }

    @Test func neverSplitsInsideNumbers() {
        #expect(splitByCharacter("It costs 3.5 dollars. Version 2.0.1 is out.")
            == ["It costs 3.5 dollars.", "Version 2.0.1 is out."])
        #expect(split(["价格是3", ".5元。好"]) == ["价格是3.5元。", "好"])
    }

    @Test func neverSplitsAfterAbbreviations() {
        #expect(splitByCharacter("Use a browser, e.g. Safari or Chrome. Then sign in.")
            == ["Use a browser, e.g. Safari or Chrome.", "Then sign in."])
        #expect(splitByCharacter("That is, i.e. the first one. Ask Dr. Smith at 5 p.m. tomorrow.")
            == ["That is, i.e. the first one.", "Ask Dr. Smith at 5 p.m. tomorrow."])
        #expect(splitByCharacter("Mr. J. Smith vs. the U.S. team won.") == ["Mr. J. Smith vs. the U.S. team won."])
    }

    @Test func listNumbersStayWithTheirItem() {
        #expect(split(["1. Open Mail.\n2. Click Compose."]) == ["1. Open Mail.", "2. Click Compose."])
    }

    @Test func lineBreaksEndSentences() {
        #expect(split(["First line\nSecond line\n\n", "Third"]) == ["First line", "Second line", "Third"])
    }

    @Test func runsOfTerminatorsAndClosingQuotesStayTogether() {
        #expect(splitByCharacter("Really?! Wait... \"Yes.\" (Okay.) Fine") == ["Really?!", "Wait...", "\"Yes.\"", "(Okay.)", "Fine"])
        #expect(split(["真的吗？！", "好……", "行"]) == ["真的吗？！", "好……", "行"])
    }

    @Test func urlsAndFileNamesAreNotSplit() {
        #expect(splitByCharacter("Go to example.com/a.html now. Thanks") == ["Go to example.com/a.html now.", "Thanks"])
    }

    @Test func dropsFragmentsWithNothingToSay() {
        #expect(split(["Hello.", " ... ", "\n", "。"]) == ["Hello."])
        #expect(split(["   "]).isEmpty)
        #expect(split([]).isEmpty)
    }

    @Test func stripsMarkdownThatShouldNotBeSpoken() {
        #expect(split(["**Done.** Here is `ls`.\n- First item\n## Title\n* Second"])
            == ["Done.", "Here is ls.", "First item", "Title", "Second"])
    }

    @Test func longRunOnTextBreaksAtAComma() {
        let text = "我先打开浏览器，然后搜索你说的那家餐厅，再看看评价和营业时间，最后告诉你结果"
        let sentences = split([text], softLimit: 20)
        #expect(sentences.count > 1)
        #expect(sentences.joined() == text)
        #expect(sentences.dropLast().allSatisfy { $0.hasSuffix("，") })
    }

    @Test func resetDropsPendingText() {
        var splitter = SentenceSplitter()
        _ = splitter.append("Half a sent")
        splitter.reset()
        #expect(splitter.finish().isEmpty)
        #expect(splitter.append("New. ") == ["New."])
    }
}
