import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Hands: pointer paths and scrolling")
struct HandsPointerTests {
    @Test func longMovesTakeAbout120Milliseconds() {
        #expect(PointerPath.duration(distance: 800) == 0.12)
        #expect(PointerPath.duration(distance: 3000) == 0.12)
    }

    @Test func shortMovesAreQuicker() {
        let short = PointerPath.duration(distance: 20)
        #expect(short >= 0.05 && short < 0.06)
        #expect(PointerPath.duration(distance: 0.4) == 0)
    }

    @Test func pathEndsExactlyAtTheTarget() {
        let from = CGPoint(x: 100, y: 100), to = CGPoint(x: 900, y: 500)
        let points = PointerPath.points(from: from, to: to)
        #expect(points.last == to)
        #expect(points.first != from, "the start point is where the pointer already is")
        #expect(points.count == 15) // 120 ms at 120 Hz
    }

    @Test func pathEasesInAndOut() {
        let points = PointerPath.points(from: .zero, to: CGPoint(x: 1000, y: 0))
        let steps = zip([CGPoint.zero] + points, points).map { $1.x - $0.x }
        #expect(steps.allSatisfy { $0 > 0 }, "always moves forward")
        let middle = steps[steps.count / 2]
        #expect(steps.first! < middle && steps.last! < middle, "slow at both ends, fast in the middle")
    }

    @Test func noMoveIsJustTheTarget() {
        let p = CGPoint(x: 5, y: 5)
        #expect(PointerPath.points(from: p, to: p) == [p])
    }

    @Test func easingIsAnchoredAtBothEnds() {
        #expect(PointerPath.easeInOut(0) == 0)
        #expect(PointerPath.easeInOut(1) == 1)
        #expect(abs(PointerPath.easeInOut(0.5) - 0.5) < 1e-9)
    }

    @Test func scrollingDownSendsNegativeWheelLinesOneAtATime() {
        let steps = ScrollPlan.steps(dx: 0, dy: 3)
        #expect(steps == Array(repeating: ScrollPlan.Step(vertical: -1, horizontal: 0), count: 3))
    }

    @Test func scrollingRightAndUp() {
        #expect(ScrollPlan.steps(dx: 2, dy: 0) == Array(repeating: ScrollPlan.Step(vertical: 0, horizontal: -1), count: 2))
        #expect(ScrollPlan.steps(dx: 0, dy: -2) == Array(repeating: ScrollPlan.Step(vertical: 1, horizontal: 0), count: 2))
    }

    @Test func diagonalScrollingInterleavesBothAxes() {
        let steps = ScrollPlan.steps(dx: 1, dy: 3)
        #expect(steps.count == 3)
        #expect(steps.map(\.vertical).reduce(0, +) == -3)
        #expect(steps.map(\.horizontal).reduce(0, +) == -1)
    }

    @Test func fractionalAmountsRoundButNeverVanish() {
        #expect(ScrollPlan.steps(dx: 0, dy: 0.3).count == 1)
        #expect(ScrollPlan.steps(dx: 0, dy: 2.6).count == 3)
        #expect(ScrollPlan.steps(dx: 0, dy: 0).isEmpty)
    }
}
