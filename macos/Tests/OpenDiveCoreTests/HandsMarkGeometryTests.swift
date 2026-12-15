import CoreGraphics
import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Hands: mark geometry")
struct HandsMarkGeometryTests {
    let center = CGPoint(x: 400, y: 300)
    let size = CGSize(width: 200, height: 100)

    @Test func ellipseSurroundsTheArea() {
        let points = MarkGeometry.handDrawnEllipse(center: center, size: size, seed: 7)
        let radii = MarkGeometry.ellipseRadii(for: size)
        #expect(radii.width > size.width / 2 && radii.height > size.height / 2)
        for p in points {
            let nx = (p.x - center.x) / radii.width, ny = (p.y - center.y) / radii.height
            let r = (nx * nx + ny * ny).squareRoot()
            #expect(r > 0.88 && r < 1.12, "stays close to the ellipse: \(r)")
        }
    }

    @Test func strokeGoesAllTheWayRoundAndOvershoots() {
        let points = MarkGeometry.handDrawnEllipse(center: center, size: size, seed: 7)
        var swept = 0.0
        for (a, b) in zip(points, points.dropFirst()) {
            var d = atan2(b.y - center.y, b.x - center.x) - atan2(a.y - center.y, a.x - center.x)
            if d > .pi { d -= 2 * .pi }
            if d < -.pi { d += 2 * .pi }
            swept += d
        }
        #expect(abs(swept) > 2 * .pi && abs(swept) < 2.4 * .pi)
    }

    @Test func sameSeedSameStroke() {
        let a = MarkGeometry.handDrawnEllipse(center: center, size: size, seed: 3)
        #expect(a == MarkGeometry.handDrawnEllipse(center: center, size: size, seed: 3))
        #expect(a != MarkGeometry.handDrawnEllipse(center: center, size: size, seed: 4))
    }

    @Test func tinyAreasStillGetAVisibleCircle() {
        let radii = MarkGeometry.ellipseRadii(for: CGSize(width: 1, height: 1))
        #expect(radii.width >= MarkGeometry.minimumRadius && radii.height >= MarkGeometry.minimumRadius)
    }

    let bounds = CGRect(x: 0, y: 0, width: 1000, height: 800)
    let label = CGSize(width: 120, height: 26)

    @Test func labelSitsCentredBelowTheMark() {
        let anchor = CGRect(x: 440, y: 300, width: 20, height: 20)
        let origin = MarkGeometry.labelOrigin(labelSize: label, below: anchor, in: bounds)
        #expect(origin == CGPoint(x: 390, y: 320 + MarkGeometry.labelGap))
    }

    @Test func labelFlipsAboveNearTheBottom() {
        let anchor = CGRect(x: 440, y: 770, width: 20, height: 20)
        let origin = MarkGeometry.labelOrigin(labelSize: label, below: anchor, in: bounds)
        #expect(origin.y == 770 - MarkGeometry.labelGap - label.height)
    }

    @Test func labelStaysOnScreenSideways() {
        let left = MarkGeometry.labelOrigin(labelSize: label, below: CGRect(x: 0, y: 100, width: 10, height: 10), in: bounds)
        #expect(left.x == MarkGeometry.screenMargin)
        let right = MarkGeometry.labelOrigin(labelSize: label, below: CGRect(x: 995, y: 100, width: 5, height: 5), in: bounds)
        #expect(right.x == 1000 - MarkGeometry.screenMargin - label.width)
    }
}
