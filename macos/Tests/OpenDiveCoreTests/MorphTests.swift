import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Morph")
struct MorphTests {
    let visible = CGRect(x: 0, y: 0, width: 1512, height: 945)
    var window: CGRect { Layout.windowFrame(in: visible) }
    var bar: CGRect { Layout.barFrame(in: visible, savedOrigin: nil) }

    func samples(_ morph: Morph, count: Int = 200) -> [MorphState] {
        (0...count).map { morph.state(at: morph.duration * Double($0) / Double(count)) }
    }

    @Test func openStartsAtTheWindowAndEndsExactlyAtTheBar() {
        let morph = Morph.open(from: .window(window), to: bar)
        #expect(morph.state(at: 0) == .window(window))
        #expect(morph.state(at: morph.duration) == .bar(bar))
        #expect(morph.state(at: morph.duration + 1) == .bar(bar))
    }

    @Test func closeStartsAtTheBarAndEndsExactlyAtTheWindow() {
        let morph = Morph.close(from: .bar(bar), to: window)
        #expect(morph.state(at: 0) == .bar(bar))
        #expect(morph.state(at: morph.duration) == .window(window))
    }

    @Test func openHoldsStillBrieflyToAcknowledgeTheClick() {
        let morph = Morph.open(from: .window(window), to: bar)
        #expect(morph.state(at: 0.05).frame == window)
    }

    @Test func animationStaysWithinHalfASecond() {
        #expect(Morph.open(from: .window(window), to: bar).duration <= 0.55)
        #expect(Morph.close(from: .bar(bar), to: window).duration <= 0.55)
    }

    @Test func windowAndBarContentNeverShowAtTheSameTime() {
        for morph in [Morph.open(from: .window(window), to: bar), Morph.close(from: .bar(bar), to: window)] {
            for s in samples(morph) {
                #expect(s.windowContent + s.barContent <= 1.0001)
                #expect((0...1).contains(s.windowContent))
                #expect((0...1).contains(s.barContent))
            }
        }
    }

    @Test func shapeStaysARoundedRectangleThroughout() {
        for s in samples(Morph.open(from: .window(window), to: bar)) {
            #expect(s.cornerRadius <= s.frame.height / 2 + 0.001)
            #expect(s.frame.width >= Layout.barSize.width * 0.9)
            #expect(s.frame.height >= Layout.barSize.height * 0.9)
        }
    }

    @Test func overshootIsSubtle() {
        let morph = Morph.close(from: .bar(bar), to: window)
        for s in samples(morph) {
            #expect(s.frame.width <= window.width * 1.03)
        }
    }

    @Test func aMorphCanStartFromAnInterruptedState() {
        let open = Morph.open(from: .window(window), to: bar)
        let midway = open.state(at: 0.25)
        let back = Morph.close(from: midway, to: window)
        #expect(back.state(at: 0) == midway)
        #expect(back.state(at: back.duration) == .window(window))
    }
}
