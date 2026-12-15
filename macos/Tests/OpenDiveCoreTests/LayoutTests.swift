import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Layout")
struct LayoutTests {
    // A 1512 × 982 MacBook screen with a 37 pt menu bar (AppKit coordinates, origin bottom-left).
    let visible = CGRect(x: 0, y: 0, width: 1512, height: 945)

    @Test func barIsAQuarterOfTheWindowWide() {
        #expect(Layout.barSize.width == Layout.windowSize.width / 4)
        #expect(Layout.barSize.height < Layout.barSize.width)
    }

    @Test func windowIsCentredHorizontallyAndFullyVisible() {
        let frame = Layout.windowFrame(in: visible)
        #expect(frame.size == Layout.windowSize)
        #expect(abs(frame.midX - visible.midX) < 0.5)
        #expect(visible.contains(frame))
        #expect(frame.midY >= visible.midY, "sits at or slightly above the centre, like a new macOS window")
    }

    @Test func barDefaultsToTheTopCentreBelowTheMenuBar() {
        let frame = Layout.barFrame(in: visible, savedOrigin: nil)
        #expect(frame.size == Layout.barSize)
        #expect(abs(frame.midX - visible.midX) < 0.5)
        #expect(frame.maxY == visible.maxY - Layout.barTopMargin)
    }

    @Test func savedBarPositionIsRestored() {
        let origin = CGPoint(x: 200, y: 600)
        let frame = Layout.barFrame(in: visible, savedOrigin: origin)
        #expect(frame.origin == origin)
    }

    @Test func savedBarPositionIsClampedOntoTheScreen() {
        let frame = Layout.barFrame(in: visible, savedOrigin: CGPoint(x: 5000, y: -300))
        #expect(visible.contains(frame))
    }

    @Test func cornerRadiusNeverExceedsHalfTheHeight() {
        #expect(Layout.cornerRadius(for: CGSize(width: 122, height: 34)) == 17)
        #expect(Layout.cornerRadius(for: Layout.windowSize) == Layout.windowCornerRadius)
    }
}
