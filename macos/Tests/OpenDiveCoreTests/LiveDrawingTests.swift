import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live drawing commands")
struct LiveDrawingTests {
    private func command(_ json: String) throws -> LiveCommand {
        let wire = #"{"type":"computer.commands","updates":[{"op":"ready","command_id":"d","command":"# + json + "}]}"
        let event = try LiveServerEvent.decode(Data(wire.utf8))
        return try #require(event.readyCommands.first)
    }

    private func drawing(_ json: String) throws -> LiveDrawCommand? {
        LiveDrawCommand(try command(json))
    }

    @Test func parsesALabelAsTheServiceSendsIt() throws {
        let parsed = try drawing(#"{"at":[222,76],"style":{"color":"red","text_style":"title1"},"type":"computer.label","text":"好的，回复改为红色。"}"#)
        guard case .label(let label) = try #require(parsed) else {
            Issue.record("Expected a label")
            return
        }
        #expect(label.text == "好的，回复改为红色。")
        #expect(label.at == LivePicturePoint(x: 222, y: 76))
        #expect(label.color == .named("red"))
        #expect(label.textStyle == .title1)
        #expect(label.id == nil)
    }

    @Test func labelsDefaultToPrimaryBodyText() throws {
        let parsed = try drawing(#"{"at":[400,575],"style":{"color":"primary"},"type":"computer.label","text":"能听到。","id":"status"}"#)
        guard case .label(let label) = try #require(parsed) else {
            Issue.record("Expected a label")
            return
        }
        #expect(label.color == .primary)
        #expect(label.textStyle == .body)
        #expect(label.id == "status")
    }

    @Test func labelsTakeTheirTextFromBodyAndMayHaveNoPosition() throws {
        let parsed = try drawing(#"{"type":"label","body":"Hello"}"#)
        guard case .label(let label) = try #require(parsed) else {
            Issue.record("Expected a label")
            return
        }
        #expect(label.text == "Hello")
        #expect(label.at == nil)
        #expect(try drawing(#"{"type":"computer.label","at":[1,2]}"#) == nil)
    }

    @Test func parsesARectAsTheServiceSendsIt() throws {
        let parsed = try drawing(#"{"style":{"fill":"white"},"type":"computer.rect","from":[95,250],"to":[550,320]}"#)
        #expect(parsed == .shape(LiveDrawShape(
            id: nil, from: LivePicturePoint(x: 95, y: 250), to: LivePicturePoint(x: 550, y: 320),
            fill: .named("white"), stroke: nil
        )))
    }

    @Test func parsesAFillAsTheServiceSendsIt() throws {
        let parsed = try drawing(#"{"type":"computer.fill","from":[1,2],"to":[3,4],"style":{"fill":"black"}}"#)
        #expect(parsed == .shape(LiveDrawShape(
            id: nil, from: LivePicturePoint(x: 1, y: 2), to: LivePicturePoint(x: 3, y: 4),
            fill: .named("black"), stroke: nil
        )))
    }

    @Test func rectsWithoutAFillAreOutlines() throws {
        let parsed = try drawing(#"{"type":"computer.rect","from":[10,20],"to":[30,40]}"#)
        guard case .shape(let shape) = try #require(parsed) else {
            Issue.record("Expected a shape")
            return
        }
        #expect(shape.fill == nil)
        #expect(shape.stroke == .primary)
    }

    @Test func fillsWithoutAColorUsePrimary() throws {
        let parsed = try drawing(#"{"type":"computer.fill","from":[10,20],"to":[30,40]}"#)
        guard case .shape(let shape) = try #require(parsed) else {
            Issue.record("Expected a shape")
            return
        }
        #expect(shape.fill == .primary)
    }

    @Test func shapesNeedBothCorners() throws {
        #expect(try drawing(#"{"type":"computer.rect","from":[10,20]}"#) == nil)
        #expect(try drawing(#"{"type":"computer.fill","to":[10,20]}"#) == nil)
    }

    @Test func parsesALineAsTheServiceSendsIt() throws {
        let parsed = try drawing(#"{"from":[970,637],"style":{"stroke":"blue","width":4},"to":[954,661],"type":"computer.line"}"#)
        #expect(parsed == .line(LiveDrawLine(
            id: nil, from: LivePicturePoint(x: 970, y: 637), to: LivePicturePoint(x: 954, y: 661),
            color: .named("blue"), width: 4
        )))
    }

    @Test func linesDefaultToAThinPrimaryStroke() throws {
        let plain = try drawing(#"{"type":"computer.line","from":[1,2],"to":[3,4]}"#)
        #expect(plain == .line(LiveDrawLine(
            id: nil, from: LivePicturePoint(x: 1, y: 2), to: LivePicturePoint(x: 3, y: 4),
            color: .primary, width: LiveDrawLine.defaultWidth
        )))
        guard case .line(let colored) = try #require(try drawing(#"{"type":"computer.line","from":[1,2],"to":[3,4],"style":{"color":"red","width":0}}"#)) else {
            Issue.record("Expected a line")
            return
        }
        #expect(colored.color == .named("red"))
        #expect(colored.width == LiveDrawLine.defaultWidth)
    }

    @Test func linesNeedBothEnds() throws {
        #expect(try drawing(#"{"type":"computer.line","from":[10,20]}"#) == nil)
        #expect(try drawing(#"{"type":"computer.line","to":[10,20]}"#) == nil)
    }

    @Test func parsesClear() throws {
        #expect(try drawing(#"{"type":"computer.clear"}"#) == .clear)
    }

    @Test func parsesACircleFromItsCenterAndRadius() throws {
        let parsed = try drawing(#"{"type":"computer.circle","center":[100,50],"radius":20,"style":{"stroke":"red","width":3}}"#)
        #expect(parsed == .shape(LiveDrawShape(
            id: nil, from: LivePicturePoint(x: 80, y: 30), to: LivePicturePoint(x: 120, y: 70),
            fill: nil, stroke: .named("red"), kind: .ellipse, width: 3
        )))
        let fromAt = try drawing(#"{"type":"computer.circle","at":[100,50],"r":20,"style":{"fill":"blue"}}"#)
        #expect(fromAt == .shape(LiveDrawShape(
            id: nil, from: LivePicturePoint(x: 80, y: 30), to: LivePicturePoint(x: 120, y: 70),
            fill: .named("blue"), stroke: nil, kind: .ellipse
        )))
    }

    @Test func parsesACircleFromItsBoundingBox() throws {
        let parsed = try drawing(#"{"type":"computer.ellipse","from":[10,20],"to":[30,60],"id":"ring"}"#)
        #expect(parsed == .shape(LiveDrawShape(
            id: "ring", from: LivePicturePoint(x: 10, y: 20), to: LivePicturePoint(x: 30, y: 60),
            fill: nil, stroke: .primary, kind: .ellipse
        )))
    }

    @Test func circlesNeedAPlaceAndAPositiveRadius() throws {
        #expect(try drawing(#"{"type":"computer.circle","radius":20}"#) == nil)
        #expect(try drawing(#"{"type":"computer.circle","center":[1,2]}"#) == nil)
        #expect(try drawing(#"{"type":"computer.circle","center":[1,2],"radius":0}"#) == nil)
        #expect(try drawing(#"{"type":"computer.circle","center":[1,2],"radius":"big"}"#) == nil)
    }

    @Test func parsesAPlatterAsARoundedBackground() throws {
        let plain = try drawing(#"{"type":"computer.platter","from":[10,20],"to":[300,120]}"#)
        #expect(plain == .shape(LiveDrawShape(
            id: nil, from: LivePicturePoint(x: 10, y: 20), to: LivePicturePoint(x: 300, y: 120),
            fill: nil, stroke: nil, kind: .platter
        )))
        guard case .shape(let tinted) = try #require(try drawing(##"{"type":"computer.platter","from":[1,2],"to":[3,4],"style":{"fill":"#00000080"}}"##)) else {
            Issue.record("Expected a shape")
            return
        }
        #expect(tinted.fill == LiveDrawColor.parse("#00000080"))
        #expect(try drawing(#"{"type":"computer.platter","from":[1,2]}"#) == nil)
    }

    @Test func parsesAPolylineThroughItsPoints() throws {
        let parsed = try drawing(#"{"type":"computer.polyline","points":[[1,2],[3,4],{"x":5,"y":6}],"style":{"stroke":"green","width":5}}"#)
        #expect(parsed == .path(LiveDrawPath(
            id: nil,
            strokes: [[LivePicturePoint(x: 1, y: 2), LivePicturePoint(x: 3, y: 4), LivePicturePoint(x: 5, y: 6)]],
            color: .named("green"), width: 5
        )))
    }

    @Test func parsesInkWithOneOrSeveralStrokes() throws {
        let single = try drawing(#"{"type":"computer.ink","points":[[0,0],[10,10]],"style":{"color":"red"}}"#)
        #expect(single == .path(LiveDrawPath(
            id: nil, strokes: [[LivePicturePoint(x: 0, y: 0), LivePicturePoint(x: 10, y: 10)]],
            color: .named("red"), width: LiveDrawLine.defaultWidth
        )))
        let several = try drawing(#"{"type":"computer.ink","strokes":[[[0,0],[1,1]],[[5,5]],[[7,7],[8,8]]]}"#)
        guard case .path(let path) = try #require(several) else {
            Issue.record("Expected a path")
            return
        }
        #expect(path.strokes.count == 2)
        #expect(path.color == .primary)
    }

    @Test func inkCanTakeItsPointsFromTheUpdate() throws {
        let wire = #"{"type":"computer.commands","updates":[{"op":"ready","command_id":"d","points":[[0,0],[4,4]],"command":{"type":"computer.ink"}}]}"#
        let update = try #require(try LiveServerEvent.decode(Data(wire.utf8)).readyUpdates.first)
        #expect(LiveDrawCommand(update.command) == nil)
        #expect(LiveDrawCommand(update.command, updatePoints: update.points) == .path(LiveDrawPath(
            id: nil, strokes: [[LivePicturePoint(x: 0, y: 0), LivePicturePoint(x: 4, y: 4)]],
            color: .primary, width: LiveDrawLine.defaultWidth
        )))
    }

    @Test func pathsNeedAtLeastTwoPoints() throws {
        #expect(try drawing(#"{"type":"computer.polyline","points":[[1,2]]}"#) == nil)
        #expect(try drawing(#"{"type":"computer.polyline"}"#) == nil)
        #expect(try drawing(#"{"type":"computer.ink","points":"scribble"}"#) == nil)
    }

    @Test func parsesAnArcAsAPathAlongTheCircle() throws {
        let parsed = try drawing(#"{"type":"computer.arc","center":[100,100],"radius":50,"start_angle":0,"end_angle":90,"style":{"stroke":"orange","width":4}}"#)
        guard case .path(let path) = try #require(parsed) else {
            Issue.record("Expected a path")
            return
        }
        #expect(path.color == .named("orange"))
        #expect(path.width == 4)
        let points = try #require(path.strokes.first)
        #expect(points.count > 2)
        let first = try #require(points.first), last = try #require(points.last)
        #expect(abs(first.x - 150) < 0.001 && abs(first.y - 100) < 0.001)
        #expect(abs(last.x - 100) < 0.001 && abs(last.y - 150) < 0.001)
        #expect(points.allSatisfy { abs(hypot($0.x - 100, $0.y - 100) - 50) < 0.001 })
    }

    @Test func arcsAcceptShortAngleNamesAndDefaultToAFullCircle() throws {
        let short = try drawing(#"{"type":"computer.arc","at":[0,0],"r":10,"start":180,"end":270}"#)
        guard case .path(let quarter) = try #require(short), let end = quarter.strokes.first?.last else {
            Issue.record("Expected a path")
            return
        }
        #expect(abs(end.x) < 0.001 && abs(end.y + 10) < 0.001)
        let full = try drawing(#"{"type":"computer.arc","center":[0,0],"radius":10}"#)
        guard case .path(let circle) = try #require(full), let points = circle.strokes.first,
              let first = points.first, let last = points.last else {
            Issue.record("Expected a path")
            return
        }
        #expect(abs(first.x - last.x) < 0.001 && abs(first.y - last.y) < 0.001)
        #expect(try drawing(#"{"type":"computer.arc","radius":10,"start":0,"end":90}"#) == nil)
    }

    @Test func knowsWhichCommandsAreDrawings() {
        for type in ["computer.label", "label", "computer.rect", "computer.fill", "computer.line", "computer.clear",
                     "computer.circle", "computer.ellipse", "computer.arc", "computer.polyline", "computer.ink", "computer.platter"] {
            #expect(LiveDrawCommand.handles(type), "\(type)")
        }
        for type in ["computer.move", "computer.confirm", "computer.teleport", "computer.canvas"] {
            #expect(!LiveDrawCommand.handles(type), "\(type)")
        }
    }

    @Test func drawingsAreNotInputCommands() throws {
        #expect(LiveComputerCommand.parse(try command(#"{"type":"computer.rect","from":[1,2],"to":[3,4]}"#)) == nil)
        #expect(LiveComputerCommand.parse(try command(#"{"type":"computer.line","from":[1,2],"to":[3,4]}"#)) == nil)
        #expect(LiveComputerCommand.parse(try command(#"{"type":"computer.teleport","to":[3,4]}"#)) == .unsupported(type: "computer.teleport"))
    }
}

@Suite("Live drawing styles")
struct LiveDrawingStyleTests {
    @Test func parsesNamedAndHexColors() {
        #expect(LiveDrawColor.parse("primary") == .primary)
        #expect(LiveDrawColor.parse("secondary") == .secondary)
        #expect(LiveDrawColor.parse("Red") == .named("red"))
        #expect(LiveDrawColor.parse("grey") == .named("gray"))
        #expect(LiveDrawColor.parse("#00ff00") == .rgba(red: 0, green: 1, blue: 0, alpha: 1))
        guard case .rgba(let red, let green, let blue, let alpha)? = LiveDrawColor.parse("#FF000080") else {
            Issue.record("Expected a hex color")
            return
        }
        #expect(red == 1 && green == 0 && blue == 0)
        #expect(abs(alpha - 128.0 / 255) < 0.0001)
    }

    @Test func rejectsUnknownColors() {
        #expect(LiveDrawColor.parse("chartreuse") == nil)
        #expect(LiveDrawColor.parse("#12") == nil)
        #expect(LiveDrawColor.parse("#GG0000") == nil)
        #expect(LiveDrawColor.parse(nil) == nil)
    }

    @Test func parsesTextStyleNames() {
        #expect(LiveTextStyle.parse("largetitle") == .largeTitle)
        #expect(LiveTextStyle.parse("large_title") == .largeTitle)
        #expect(LiveTextStyle.parse("largeTitle") == .largeTitle)
        #expect(LiveTextStyle.parse("title") == .title1)
        #expect(LiveTextStyle.parse("title1") == .title1)
        #expect(LiveTextStyle.parse("caption") == .caption1)
        #expect(LiveTextStyle.parse("headline") == .headline)
        #expect(LiveTextStyle.parse("enormous") == nil)
    }

    @Test func textStylesShrinkFromLargeTitleToCaption() {
        let sizes = [LiveTextStyle.largeTitle, .title1, .title2, .title3, .body, .callout, .subheadline, .footnote, .caption1, .caption2]
            .map(\.pointSize)
        #expect(zip(sizes, sizes.dropFirst()).allSatisfy { $0 > $1 })
        #expect(LiveTextStyle.headline.pointSize == LiveTextStyle.body.pointSize)
        #expect(LiveTextStyle.headline.isBold)
        #expect(!LiveTextStyle.body.isBold)
    }

    @Test func labelsCanSetAnExplicitSize() throws {
        let wire = #"{"type":"computer.commands","updates":[{"op":"ready","command_id":"d","command":{"type":"computer.label","at":[1,2],"text":"x","style":{"size":48}}}]}"#
        let command = try #require(try LiveServerEvent.decode(Data(wire.utf8)).readyCommands.first)
        guard case .label(let label) = try #require(LiveDrawCommand(command)) else {
            Issue.record("Expected a label")
            return
        }
        #expect(label.pointSize == 48)
        #expect(label.textStyle == .body)
    }
}

@Suite("Live overlay scene")
struct LiveOverlaySceneTests {
    private let geometry = FrameGeometry(displayID: 1, screenFrame: CGRect(x: 0, y: 0, width: 1000, height: 500), imageSize: CGSize(width: 1000, height: 500))

    private func label(_ text: String, id: String? = nil, at: LivePicturePoint? = LivePicturePoint(x: 10, y: 10)) -> LiveDrawCommand {
        .label(LiveDrawLabel(id: id, text: text, at: at, color: .primary, textStyle: .body, size: nil))
    }

    private let shape = LiveDrawCommand.shape(LiveDrawShape(
        id: nil, from: LivePicturePoint(x: 0, y: 0), to: LivePicturePoint(x: 5, y: 5), fill: .primary, stroke: nil
    ))

    private func text(_ item: LiveOverlayScene.Item) -> String? {
        if case .label(let label) = item.drawing { label.text } else { nil }
    }

    @Test func keepsDrawingsWithTheirGeometryUntilCleared() {
        var scene = LiveOverlayScene()
        let labelShown = scene.apply(label("a"), geometry: geometry)
        let shapeShown = scene.apply(shape, geometry: geometry)
        #expect(labelShown && shapeShown)
        #expect(scene.items.count == 2)
        #expect(scene.items.allSatisfy { $0.geometry == geometry })
        let cleared = scene.apply(.clear, geometry: nil)
        #expect(cleared)
        #expect(scene.items.isEmpty)
    }

    @Test func keepsLinesUntilCleared() {
        var scene = LiveOverlayScene()
        let line = LiveDrawLine(id: nil, from: LivePicturePoint(x: 0, y: 0), to: LivePicturePoint(x: 9, y: 9), color: .named("blue"), width: 4)
        let shown = scene.apply(.line(line), geometry: geometry)
        #expect(shown)
        #expect(scene.items == [LiveOverlayScene.Item(drawing: .line(line), geometry: geometry)])
        let shownWithoutADisplay = scene.apply(.line(line), geometry: nil)
        #expect(!shownWithoutADisplay)
        scene.apply(.clear, geometry: nil)
        #expect(scene.items.isEmpty)
    }

    @Test func keepsPathsUntilCleared() {
        var scene = LiveOverlayScene()
        let path = LiveDrawPath(id: "ink", strokes: [[LivePicturePoint(x: 0, y: 0), LivePicturePoint(x: 9, y: 9)]], color: .primary, width: 2)
        let shown = scene.apply(.path(path), geometry: geometry)
        #expect(shown)
        #expect(scene.items == [LiveOverlayScene.Item(drawing: .path(path), geometry: geometry)])
        scene.apply(.clear, geometry: nil)
        #expect(scene.items.isEmpty)
    }

    @Test func aDrawingWithAnExistingIDReplacesIt() {
        var scene = LiveOverlayScene()
        scene.apply(label("first", id: "status"), geometry: geometry)
        scene.apply(label("other"), geometry: geometry)
        scene.apply(label("second", id: "status"), geometry: geometry)
        #expect(scene.items.compactMap(text) == ["second", "other"])
    }

    @Test func aLabelUpdateChangesTheLabelWithThatID() throws {
        var scene = LiveOverlayScene()
        scene.apply(label("Working…", id: "status"), geometry: geometry)
        scene.apply(label("other"), geometry: geometry)
        let event = try LiveServerEvent.decode(Data(#"{"type":"computer.label.updated","label_id":"status","text":"Done","style":{"color":"green"}}"#.utf8))
        guard case .labelUpdated(let update) = event else {
            Issue.record("Expected a label update")
            return
        }
        let updated = scene.update(update)
        #expect(updated)
        guard case .label(let changed) = try #require(scene.items.first).drawing else {
            Issue.record("Expected a label")
            return
        }
        #expect(changed.text == "Done")
        #expect(changed.color == .named("green"))
        #expect(changed.at == LivePicturePoint(x: 10, y: 10))
        #expect(changed.textStyle == .body)
        #expect(scene.items.compactMap(text) == ["Done", "other"])
    }

    @Test func aLabelUpdateForAnUnknownLabelChangesNothing() {
        var scene = LiveOverlayScene()
        scene.apply(label("a", id: "status"), geometry: geometry)
        let before = scene
        let missing = scene.update(LiveLabelUpdate(raw: ["label_id": .string("gone"), "text": .string("b")]))
        let withoutID = scene.update(LiveLabelUpdate(raw: ["label": .string("b")]))
        #expect(!missing && !withoutID)
        #expect(scene == before)
    }

    @Test func labelsWithoutAPositionAreNotDrawn() {
        var scene = LiveOverlayScene()
        let shown = scene.apply(label("spoken only", at: nil), geometry: geometry)
        #expect(!shown)
        #expect(scene.items.isEmpty)
    }

    @Test func nothingIsDrawnWithoutACapturedDisplay() {
        var scene = LiveOverlayScene()
        let labelShown = scene.apply(label("a"), geometry: nil)
        let shapeShown = scene.apply(shape, geometry: nil)
        #expect(!labelShown && !shapeShown)
        #expect(scene.items.isEmpty)
    }

    @Test func dropsTheOldestDrawingsBeyondTheLimit() {
        var scene = LiveOverlayScene()
        for index in 0..<(LiveOverlayScene.maximumItems + 6) {
            scene.apply(label("\(index)"), geometry: geometry)
        }
        #expect(scene.items.count == LiveOverlayScene.maximumItems)
        #expect(scene.items.first.flatMap(text) == "6")
    }

    @Test func mapsPicturePixelsToScreenPoints() {
        let frame = FrameGeometry(displayID: 2, screenFrame: CGRect(x: 100, y: 50, width: 1000, height: 500), imageSize: CGSize(width: 2000, height: 1000))
        #expect(frame.screenPoint(picture: LivePicturePoint(x: 1000, y: 500)) == CGPoint(x: 600, y: 300))
        #expect(frame.screenPoint(picture: LivePicturePoint(x: 0, y: 0)) == CGPoint(x: 100, y: 50))
    }
}
