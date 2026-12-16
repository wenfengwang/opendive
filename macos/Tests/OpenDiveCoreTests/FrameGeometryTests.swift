import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Frame geometry")
struct FrameGeometryTests {
    // A 1512 × 982 pt Retina MacBook screen, captured and encoded at 1280 × 831 px.
    let laptop = FrameGeometry(
        displayID: 1,
        screenFrame: CGRect(x: 0, y: 0, width: 1512, height: 982),
        imageSize: CGSize(width: 1280, height: 831)
    )
    // A 2560 × 1440 pt external display to the left of the laptop and slightly higher.
    let external = FrameGeometry(
        displayID: 2,
        screenFrame: CGRect(x: -2560, y: -300, width: 2560, height: 1440),
        imageSize: CGSize(width: 1280, height: 720)
    )

    @Test func gridCornersMapToScreenCorners() {
        #expect(laptop.screenPoint(gridX: 0, gridY: 0) == CGPoint(x: 0, y: 0))
        let centre = laptop.screenPoint(gridX: 500, gridY: 500)
        #expect(centre == CGPoint(x: 756, y: 491))
    }

    @Test func farEdgeStaysOnTheDisplay() {
        let p = laptop.screenPoint(gridX: 1000, gridY: 1000)
        #expect(laptop.screenFrame.contains(p), "a click at the far edge must land on this display, not the next one")
        #expect(p.x > 1510 && p.y > 980)
    }

    @Test func secondaryDisplayWithNegativeOriginMapsIntoItsOwnBounds() {
        #expect(external.screenPoint(gridX: 0, gridY: 0) == CGPoint(x: -2560, y: -300))
        #expect(external.screenPoint(gridX: 500, gridY: 500) == CGPoint(x: -1280, y: 420))
        #expect(external.screenFrame.contains(external.screenPoint(gridX: 1000, gridY: 1000)))
    }

    @Test func mappingIsIndependentOfImagePixels() {
        // Retina: the same screen encoded at different pixel sizes maps the grid identically.
        var hiRes = laptop
        hiRes.imageSize = CGSize(width: 3024, height: 1964)
        #expect(hiRes.screenPoint(gridX: 250, gridY: 750) == laptop.screenPoint(gridX: 250, gridY: 750))
    }

    @Test func outOfRangeGridIsClampedInsideTheScreen() {
        let low = external.screenPoint(gridX: -50, gridY: -1)
        #expect(low == CGPoint(x: -2560, y: -300))
        let high = external.screenPoint(gridX: 5000, gridY: 1200)
        #expect(external.screenFrame.contains(high))
    }

    @Test func gridPointIsTheInverse() {
        let p = external.screenPoint(gridX: 123, gridY: 877)
        let g = external.gridPoint(screen: p)
        #expect(abs(g.x - 123) < 0.001)
        #expect(abs(g.y - 877) < 0.001)
    }

    @Test func gridPointOfAPointOnAnotherDisplayIsOutsideTheGrid() {
        let g = laptop.gridPoint(screen: CGPoint(x: -100, y: 100))
        #expect(g.x < 0)
    }

    @Test func gridSizeConvertsToPoints() {
        let size = laptop.screenSize(gridWidth: 100, gridHeight: 50)
        #expect(abs(size.width - 151.2) < 0.001)
        #expect(abs(size.height - 49.1) < 0.001)
    }

    @Test func pictureRectDefaultsToTheWholeFrame() {
        #expect(laptop.pictureRect == CGRect(x: 0, y: 0, width: 1280, height: 831))
    }

    @Test func picturePointsMapThroughThePictureRect() {
        // The external display drawn into the top 640 × 360 px of a 1280 × 831 px picture, offset by 320 px.
        let inset = FrameGeometry(
            displayID: 2,
            screenFrame: external.screenFrame,
            imageSize: CGSize(width: 1280, height: 831),
            pictureRect: CGRect(x: 320, y: 0, width: 640, height: 360)
        )
        #expect(inset.screenPoint(picture: LivePicturePoint(x: 320, y: 0)) == CGPoint(x: -2560, y: -300))
        #expect(inset.screenPoint(picture: LivePicturePoint(x: 640, y: 180)) == CGPoint(x: -1280, y: 420))
        let outside = inset.screenPoint(picture: LivePicturePoint(x: 1200, y: 800))
        #expect(inset.screenFrame.contains(outside), "points outside the rect clamp onto the display")
    }

    @Test func picturePointIsTheInverseOfScreenPoint() {
        let inset = FrameGeometry(
            displayID: 2,
            screenFrame: external.screenFrame,
            imageSize: CGSize(width: 1280, height: 831),
            pictureRect: CGRect(x: 320, y: 10, width: 640, height: 360)
        )
        let p = inset.picturePoint(screen: CGPoint(x: -1280, y: 420))
        #expect(abs(p.x - 640) < 0.001)
        #expect(abs(p.y - 190) < 0.001)
        let full = laptop.picturePoint(screen: CGPoint(x: 756, y: 491))
        #expect(abs(full.x - 640) < 0.001)
        #expect(abs(full.y - 415.5) < 0.001)
    }
}
