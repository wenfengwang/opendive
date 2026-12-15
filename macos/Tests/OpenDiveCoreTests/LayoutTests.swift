import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Layout")
struct LayoutTests {
    let visible = CGRect(x: 0, y: 0, width: 1512, height: 945)

    @Test func launcherMatchesTheDesignAndCentresOnTheDisplay() {
        let display = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let frame = Layout.windowFrame(in: display)
        #expect(frame.size == CGSize(width: 378, height: 299))
        #expect(frame.midX == display.midX)
        #expect(frame.midY == display.midY)
    }

    @Test func barIsACapsuleBelowTheMenuBar() {
        let frame = Layout.barFrame(in: visible, savedOrigin: nil)
        #expect(frame.size == CGSize(width: 293, height: 55))
        #expect(frame.midX == visible.midX)
        #expect(frame.maxY == visible.maxY - 27)
        #expect(Layout.barRadius == frame.height / 2)
    }

    @Test func savedPositionWorksOnAnotherScreen() {
        let screen = visible.offsetBy(dx: -1512, dy: 400)
        let origin = CGPoint(x: -450, y: 660)
        let frame = Layout.barFrame(in: screen, savedOrigin: origin)
        #expect(frame.origin == origin)
    }

    @Test func savedBarPositionIsClampedOntoTheScreen() {
        let frame = Layout.barFrame(in: visible, savedOrigin: CGPoint(x: 5000, y: -300))
        #expect(visible.contains(frame))
    }

    @Test func aCorruptSavedPositionUsesTheDefault() {
        let frame = Layout.barFrame(in: visible, savedOrigin: CGPoint(x: CGFloat.nan, y: 100))
        #expect(frame == Layout.barFrame(in: visible, savedOrigin: nil))
    }
}
