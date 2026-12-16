import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Composite geometry")
struct CompositeGeometryTests {
    // A 1512 × 982 pt laptop with a 2560 × 1440 pt display to its left and a portrait display to its right.
    let laptop = (id: UInt32(1), frame: CGRect(x: 0, y: 0, width: 1512, height: 982))
    let left = (id: UInt32(2), frame: CGRect(x: -2560, y: -300, width: 2560, height: 1440))
    let portrait = (id: UInt32(3), frame: CGRect(x: 1512, y: -400, width: 1080, height: 1920))
    let image = CGSize(width: 1280, height: 832)

    private func geometry(_ displays: [(id: UInt32, frame: CGRect)], large: UInt32) throws -> CompositeGeometry {
        try #require(CompositeGeometry(imageSize: image, displays: CompositeDisplay.numbered(displays), large: large))
    }

    @Test func displaysAreNumberedLeftToRight() {
        let numbered = CompositeDisplay.numbered([laptop, portrait, left])
        #expect(numbered.map(\.id) == [2, 1, 3])
        #expect(numbered.map(\.number) == [1, 2, 3])
        #expect(numbered[0].screenFrame == left.frame)
    }

    @Test func displaysInAColumnAreNumberedTopToBottom() {
        let below = (id: UInt32(9), frame: CGRect(x: 0, y: 982, width: 1512, height: 982))
        let numbered = CompositeDisplay.numbered([below, laptop])
        #expect(numbered.map(\.id) == [1, 9])
    }

    @Test func aSingleDisplayFillsThePictureLikeBefore() throws {
        let single = try geometry([laptop], large: 1)
        #expect(single.thumbnails.isEmpty)
        #expect(!single.isComposite)
        #expect(single.main == FrameGeometry(displayID: 1, screenFrame: laptop.frame, imageSize: image))
        #expect(single.target(picture: LivePicturePoint(x: 640, y: 416)) == .screen(CGPoint(x: 756, y: 491)))
    }

    @Test func noLayoutWithoutTheLargeDisplay() {
        let missing = CompositeGeometry(imageSize: image, displays: CompositeDisplay.numbered([laptop]), large: 7)
        #expect(missing == nil)
    }

    @Test func theLargeViewSitsAboveAThumbnailStrip() throws {
        let composite = try geometry([laptop, left, portrait], large: 1)
        #expect(composite.isComposite)
        let rect = composite.main.pictureRect
        let strip = CompositeGeometry.stripHeight(for: image)
        #expect(strip == 166)
        #expect(rect.minY == 0)
        #expect(rect.maxY <= image.height - strip)
        #expect(abs(rect.midX - image.width / 2) <= 0.5, "the large view is centred")
        #expect(abs(rect.width / rect.height - laptop.frame.width / laptop.frame.height) < 0.01, "the large view keeps its aspect")
        #expect(composite.main.displayID == 1)
        #expect(composite.main.imageSize == image)
    }

    @Test func thumbnailsShowTheOtherDisplaysInNumberOrderAlongTheBottom() throws {
        let composite = try geometry([laptop, left, portrait], large: 1)
        #expect(composite.thumbnails.map(\.display.id) == [2, 3])
        #expect(composite.thumbnails.map(\.display.number) == [1, 3])
        let strip = CompositeGeometry.stripHeight(for: image)
        for thumbnail in composite.thumbnails {
            let rect = thumbnail.rect
            #expect(rect.minY >= image.height - strip)
            #expect(rect.maxY <= image.height)
            #expect(rect.minX >= 0 && rect.maxX <= image.width)
            #expect(!rect.intersects(composite.main.pictureRect))
            let aspect = thumbnail.display.screenFrame.width / thumbnail.display.screenFrame.height
            #expect(abs(rect.width / rect.height - aspect) < 0.03)
            #expect(rect == rect.integral, "thumbnails sit on whole pixels")
        }
        let first = composite.thumbnails[0].rect
        let second = composite.thumbnails[1].rect
        #expect(first.maxX < second.minX)
    }

    @Test func manyThumbnailsStillFitTheStrip() throws {
        let displays = (0..<8).map { (id: UInt32($0 + 1), frame: CGRect(x: Double($0) * 1920, y: 0, width: 1920, height: 1080)) }
        let composite = try geometry(displays, large: 4)
        #expect(composite.thumbnails.count == 7)
        #expect(composite.thumbnails.allSatisfy { $0.rect.maxX <= image.width && $0.rect.width > 0 })
        #expect(!composite.thumbnails.contains { $0.display.id == 4 })
    }

    @Test func pointsInTheLargeViewMapToItsDisplay() throws {
        let composite = try geometry([laptop, left], large: 2)
        let rect = composite.main.pictureRect
        let centre = composite.target(picture: LivePicturePoint(x: rect.midX, y: rect.midY))
        #expect(centre == .screen(CGPoint(x: -1280, y: 420)))
        let corner = composite.target(picture: LivePicturePoint(x: rect.minX, y: rect.minY))
        #expect(corner == .screen(CGPoint(x: -2560, y: -300)))
    }

    @Test func aPointOnAThumbnailPeeksAtThatDisplay() throws {
        let composite = try geometry([laptop, left, portrait], large: 1)
        let thumbnail = composite.thumbnails[1]
        let target = composite.target(picture: LivePicturePoint(x: thumbnail.rect.midX, y: thumbnail.rect.midY))
        #expect(target == .peek(thumbnail.display))
    }

    @Test func pointsOffTheLargeViewAndThumbnailsClampOntoTheLargeDisplay() throws {
        let composite = try geometry([laptop, left], large: 1)
        let gap = composite.target(picture: LivePicturePoint(x: image.width - 1, y: image.height - 1))
        guard case .screen(let point) = gap else {
            Issue.record("Expected a screen point")
            return
        }
        #expect(laptop.frame.contains(point))
    }

    @Test func thePointerOnTheLargeDisplayMapsIntoTheLargeView() throws {
        let composite = try geometry([laptop, left], large: 1)
        let p = composite.main.picturePoint(screen: CGPoint(x: 756, y: 491))
        #expect(abs(p.x - composite.main.pictureRect.midX) < 0.01)
        #expect(abs(p.y - composite.main.pictureRect.midY) < 0.01)
    }
}

@Suite("Composite focus")
struct CompositeFocusTests {
    let all: Set<UInt32> = [1, 2, 3]

    @Test func theLargeViewFollowsThePointerAcrossDisplays() {
        var focus = CompositeFocus()
        let changed1 = focus.update(pointer: 1, displays: all)
        #expect(changed1)
        #expect(focus.large == 1)
        let changed2 = focus.update(pointer: 1, displays: all)
        #expect(!changed2)
        let changed3 = focus.update(pointer: 2, displays: all)
        #expect(changed3)
        #expect(focus.large == 2)
    }

    @Test func aPeekStaysUntilThePointerChangesDisplay() {
        var focus = CompositeFocus()
        focus.update(pointer: 1, displays: all)
        let changed4 = focus.peek(3)
        #expect(changed4)
        #expect(focus.large == 3)
        let changed5 = focus.update(pointer: 1, displays: all)
        #expect(!changed5, "the pointer staying on its display keeps the peek")
        #expect(focus.large == 3)
        let changed6 = focus.update(pointer: 2, displays: all)
        #expect(changed6)
        #expect(focus.large == 2)
    }

    @Test func peekingAtTheLargeDisplayChangesNothing() {
        var focus = CompositeFocus()
        focus.update(pointer: 1, displays: all)
        let changed7 = focus.peek(1)
        #expect(!changed7)
    }

    @Test func movingThePointerOntoThePeekedDisplayKeepsIt() {
        var focus = CompositeFocus()
        focus.update(pointer: 1, displays: all)
        focus.peek(3)
        let changed8 = focus.update(pointer: 3, displays: all)
        #expect(!changed8)
        #expect(focus.large == 3)
    }

    @Test func aRemovedLargeDisplayFallsBackToThePointer() {
        var focus = CompositeFocus()
        focus.update(pointer: 1, displays: all)
        focus.peek(3)
        let changed9 = focus.update(pointer: 1, displays: [1, 2])
        #expect(changed9)
        #expect(focus.large == 1)
    }

    @Test func peekingAtAnUnknownDisplayIsIgnoredOnceDisplaysAreKnown() {
        var focus = CompositeFocus()
        focus.update(pointer: 1, displays: all)
        let changed10 = focus.peek(9)
        #expect(!changed10)
        #expect(focus.large == 1)
    }
}
