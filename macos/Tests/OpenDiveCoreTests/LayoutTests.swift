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
        #expect(frame.size == CGSize(width: 329, height: 55))
        #expect(frame.midX == visible.midX)
        #expect(frame.maxY == visible.maxY - 27)
        #expect(Layout.barRadius == frame.height / 2)
    }

    @Test func controlsLineUpWithTheLauncherArtboard() {
        let play = Layout.playFrame
        #expect(play.width == 74 && play.height == 74)
        #expect(play.midX == Layout.windowSize.width / 2)
        #expect(play.midY == 143.5)
        #expect(Layout.hintCenterY == 206)
        #expect(Layout.hintCenterY - play.maxY >= 24)
        #expect(Layout.utilityCenterY(titleHeight: 27) == 51)
        #expect(Layout.utilityCenterY(titleHeight: 30) == 54)
        #expect(Layout.windowRadius == 14)
    }

    @Test func statusAndStopControlsStaySeparate() {
        let stop = Layout.stopFrame
        #expect(Layout.barSize.width - stop.maxX == 16)
        #expect(stop.width == 58 && stop.height == 32)
        #expect(stop.midY == Layout.barSize.height / 2)
        #expect(Layout.waveFrame == CGRect(x: 43, y: 11.5, width: 22, height: 32))
        #expect(Layout.transcriptFrame.minX == Layout.waveFrame.maxX + 8)
        let details = Layout.detailsFrame
        #expect(details.maxX == stop.minX - 4)
        #expect(details.width == 32 && details.midY == stop.midY)
        #expect(Layout.transcriptFrame.maxX == details.minX - 8)
        #expect(Layout.transcriptFrame.width == 138)
        #expect(Layout.transcriptFrame.midY == stop.midY)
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
