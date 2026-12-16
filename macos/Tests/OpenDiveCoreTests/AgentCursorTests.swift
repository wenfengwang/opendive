import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Hands: the visible agent cursor")
struct AgentCursorTests {
    let a = CGPoint(x: 100, y: 100)
    let b = CGPoint(x: 700, y: 100)

    @Test func hiddenUntilTheFirstPointerAction() {
        #expect(AgentCursor().frame(at: 0) == nil)
    }

    @Test func firstMoveAppearsAtTheRealPointerAndGlidesToTheTarget() throws {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 10)
        let start = try #require(cursor.frame(at: 10))
        #expect(start.pointer == a)
        #expect(start.opacity == 0, "fades in")
        let middle = try #require(cursor.frame(at: 10 + AgentCursor.moveDuration(distance: 600) / 2))
        #expect(middle.pointer.x > a.x && middle.pointer.x < b.x)
        #expect(middle.opacity == 1)
        #expect(cursor.frame(at: 11)?.pointer == b)
    }

    @Test func movesTakeBetween150And300Milliseconds() {
        #expect(AgentCursor.moveDuration(distance: 0) == 0.15)
        #expect(AgentCursor.moveDuration(distance: 5000) == 0.3)
        let middle = AgentCursor.moveDuration(distance: 300)
        #expect(middle > 0.15 && middle < 0.3)
    }

    @Test func retargetingStartsFromWhereTheCursorIsDrawn() throws {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        let halfway = try #require(cursor.frame(at: 0.1)).pointer
        cursor.move(from: b, to: CGPoint(x: 100, y: 500), at: 0.1)
        #expect(cursor.frame(at: 0.1)?.pointer == halfway, "no jump to the real pointer")
        #expect(cursor.frame(at: 1)?.pointer == CGPoint(x: 100, y: 500))
    }

    @Test func fadesOutAfterAFewIdleSeconds() throws {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        let settled = 0 + AgentCursor.moveDuration(distance: 600)
        #expect(cursor.frame(at: settled + AgentCursor.idleDelay - 0.01)?.opacity == 1)
        let fading = try #require(cursor.frame(at: settled + AgentCursor.idleDelay + AgentCursor.fadeDuration / 2))
        #expect(fading.opacity > 0 && fading.opacity < 1)
        #expect(cursor.frame(at: settled + AgentCursor.idleDelay + AgentCursor.fadeDuration) == nil)
    }

    @Test func activityKeepsItVisible() {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        cursor.scroll(at: b, time: 3)
        #expect(cursor.frame(at: 5)?.opacity == 1)
    }

    @Test func afterFadingTheNextMoveStartsAtTheRealPointerAgain() {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        let later = CGPoint(x: 300, y: 300)
        cursor.move(from: later, to: a, at: 60)
        #expect(cursor.frame(at: 60)?.pointer == later)
    }

    @Test func hidesImmediatelyWhenTheUserTakesControl() {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        cursor.click(.left, count: 1, at: b, time: 0.3)
        cursor.hide()
        #expect(cursor.frame(at: 0.35) == nil)
    }

    @Test func clickRipplesWaitForTheCursorToArrive() throws {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        cursor.click(.left, count: 1, at: b, time: 0.12)
        let arrival = AgentCursor.moveDuration(distance: 600)
        #expect(cursor.frame(at: arrival - 0.01)?.ripples.isEmpty == true)
        let ripple = try #require(cursor.frame(at: arrival + AgentCursor.rippleDuration / 2)?.ripples.first)
        #expect(ripple.center == b)
        #expect(ripple.button == .left)
        #expect(abs(ripple.progress - 0.5) < 0.001)
        #expect(cursor.frame(at: arrival + AgentCursor.rippleDuration)?.ripples.isEmpty == true)
    }

    @Test func doubleClicksRippleTwice() throws {
        var cursor = AgentCursor()
        cursor.click(.left, count: 2, at: a, time: 0)
        let frame = try #require(cursor.frame(at: AgentCursor.rippleStagger + 0.01))
        #expect(frame.ripples.count == 2)
        #expect(frame.ripples[0].progress > frame.ripples[1].progress)
    }

    @Test func aClickWhileHiddenShowsTheCursorAtThePoint() throws {
        var cursor = AgentCursor()
        cursor.click(.right, count: 1, at: a, time: 0)
        let frame = try #require(cursor.frame(at: 0.1))
        #expect(frame.pointer == a)
        #expect(frame.ripples.first?.button == .right)
    }

    @Test func dragDrawsThePathFollowingTheCursor() throws {
        var cursor = AgentCursor()
        cursor.beginDrag(at: a, time: 0)
        cursor.move(from: a, to: b, at: 0.2)
        let mid = try #require(cursor.frame(at: 0.3))
        #expect(mid.trail.first == a)
        #expect(mid.trail.last == mid.pointer)
        #expect(mid.trailOpacity == 1)
        cursor.move(from: b, to: CGPoint(x: 700, y: 500), at: 1)
        #expect(cursor.frame(at: 2)?.trail == [a, b, CGPoint(x: 700, y: 500)])
    }

    @Test func dragStaysVisiblePastTheIdleDelay() {
        var cursor = AgentCursor()
        cursor.beginDrag(at: a, time: 0)
        #expect(cursor.frame(at: 30)?.opacity == 1)
    }

    @Test func pathFadesAfterTheRelease() throws {
        var cursor = AgentCursor()
        cursor.beginDrag(at: a, time: 0)
        cursor.move(from: a, to: b, at: 0)
        cursor.endDrag(time: 1)
        let fading = try #require(cursor.frame(at: 1 + AgentCursor.trailFadeDuration / 2))
        #expect(fading.trail.count == 2)
        #expect(fading.trailOpacity > 0 && fading.trailOpacity < 1)
        #expect(cursor.frame(at: 1 + AgentCursor.trailFadeDuration)?.trail.isEmpty == true)
    }

    @Test func aSettledCursorProducesTheSameFrame() {
        var cursor = AgentCursor()
        cursor.move(from: a, to: b, at: 0)
        #expect(cursor.frame(at: 1) == cursor.frame(at: 2))
    }
}
