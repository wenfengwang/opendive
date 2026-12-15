import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Tool catalog")
struct ToolCatalogTests {
    static let toolNames = [
        "click", "double_click", "right_click", "move_pointer", "drag", "scroll", "type_text",
        "press_keys", "open_app", "open_url", "point_at", "circle", "clear_marks", "wait",
    ]

    func parse(_ name: String, _ json: String) throws -> ComputerAction {
        try ToolCatalog.parse(name: name, argumentsJSON: json)
    }

    func errorText(_ name: String, _ json: String) -> String {
        do {
            _ = try parse(name, json)
            return ""
        } catch {
            return "\(error)"
        }
    }

    // MARK: Definitions

    @Test func definesEveryToolOnceAsAResponsesFunction() throws {
        let defs = ToolCatalog.definitions
        let names = defs.compactMap { $0["name"] as? String }
        #expect(names.sorted() == Self.toolNames.sorted())
        for def in defs {
            #expect(def["type"] as? String == "function")
            let description = try #require(def["description"] as? String)
            #expect(!description.isEmpty)
            let params = try #require(def["parameters"] as? [String: Any])
            #expect(params["type"] as? String == "object")
            #expect(params["properties"] is [String: Any])
        }
    }

    @Test func definitionsAreValidJSON() throws {
        let data = try JSONSerialization.data(withJSONObject: ToolCatalog.definitions)
        #expect(data.count > 100)
    }

    @Test func coordinateToolsExplainTheGrid() throws {
        let click = try #require(ToolCatalog.definitions.first { $0["name"] as? String == "click" })
        let params = try #require(click["parameters"] as? [String: Any])
        let props = try #require(params["properties"] as? [String: Any])
        let x = try #require(props["x"] as? [String: Any])
        #expect((x["description"] as? String)?.contains("1000") == true)
        #expect(params["required"] as? [String] == ["x", "y"])
    }

    // MARK: Parsing

    @Test func click() throws {
        #expect(try parse("click", #"{"x": 120, "y": 940.5}"#) == .click(x: 120, y: 940.5, button: .left, count: 1))
        #expect(try parse("double_click", #"{"x":1,"y":2}"#) == .click(x: 1, y: 2, button: .left, count: 2))
        #expect(try parse("right_click", #"{"x":1,"y":2}"#) == .click(x: 1, y: 2, button: .right, count: 1))
    }

    @Test func numericStringsAreAccepted() throws {
        #expect(try parse("click", #"{"x": "500", "y": "250"}"#) == .click(x: 500, y: 250, button: .left, count: 1))
    }

    @Test func movePointerAndDrag() throws {
        #expect(try parse("move_pointer", #"{"x":10,"y":20}"#) == .move(x: 10, y: 20))
        #expect(
            try parse("drag", #"{"from_x":10,"from_y":20,"to_x":300,"to_y":400}"#)
                == .drag(fromX: 10, fromY: 20, toX: 300, toY: 400)
        )
    }

    @Test func scrollDirections() throws {
        #expect(try parse("scroll", #"{"x":500,"y":500,"direction":"down"}"#) == .scroll(x: 500, y: 500, dx: 0, dy: 5))
        #expect(try parse("scroll", #"{"x":500,"y":500,"direction":"up","amount":3}"#) == .scroll(x: 500, y: 500, dx: 0, dy: -3))
        #expect(try parse("scroll", #"{"x":1,"y":1,"direction":"right","amount":2}"#) == .scroll(x: 1, y: 1, dx: 2, dy: 0))
        #expect(try parse("scroll", #"{"x":1,"y":1,"direction":"LEFT"}"#) == .scroll(x: 1, y: 1, dx: -5, dy: 0))
    }

    @Test func scrollRejectsUnknownDirection() {
        #expect(errorText("scroll", #"{"x":1,"y":1,"direction":"sideways"}"#).contains("direction"))
    }

    @Test func typeText() throws {
        #expect(try parse("type_text", #"{"text":"héllo 你好\n"}"#) == .typeText("héllo 你好\n"))
        #expect(errorText("type_text", #"{"text":""}"#).contains("text"))
    }

    @Test func pressKeysNormalisesNames() throws {
        #expect(try parse("press_keys", #"{"keys":["cmd","l"]}"#) == .pressKeys(["cmd", "l"]))
        #expect(try parse("press_keys", #"{"keys":["Command","Shift","T"]}"#) == .pressKeys(["cmd", "shift", "t"]))
        #expect(try parse("press_keys", #"{"keys":["enter"]}"#) == .pressKeys(["return"]))
        #expect(try parse("press_keys", #"{"keys":["ctrl","alt","esc"]}"#) == .pressKeys(["ctrl", "option", "escape"]))
        #expect(try parse("press_keys", #"{"keys":"cmd+space"}"#) == .pressKeys(["cmd", "space"]))
    }

    @Test func pressKeysRejectsUnknownKeys() {
        let text = errorText("press_keys", #"{"keys":["cmd","banana"]}"#)
        #expect(text.contains("banana"))
        #expect(errorText("press_keys", #"{"keys":[]}"#).contains("keys"))
    }

    @Test func openApp() throws {
        #expect(try parse("open_app", #"{"name":" Safari "}"#) == .openApp("Safari"))
        #expect(errorText("open_app", #"{}"#).contains("name"))
    }

    @Test func openURL() throws {
        #expect(try parse("open_url", #"{"url":"https://example.com/a?b=1"}"#) == .openURL(URL(string: "https://example.com/a?b=1")!))
        #expect(try parse("open_url", #"{"url":"example.com"}"#) == .openURL(URL(string: "https://example.com")!))
    }

    @Test func openURLRejectsOtherSchemes() {
        #expect(errorText("open_url", #"{"url":"file:///etc/passwd"}"#).contains("http"))
        #expect(errorText("open_url", #"{"url":"javascript:alert(1)"}"#).contains("http"))
    }

    @Test func marks() throws {
        #expect(try parse("point_at", #"{"x":100,"y":200,"label":"here"}"#) == .point(x: 100, y: 200, label: "here"))
        #expect(try parse("point_at", #"{"x":100,"y":200}"#) == .point(x: 100, y: 200, label: nil))
        #expect(try parse("point_at", #"{"x":100,"y":200,"label":"  "}"#) == .point(x: 100, y: 200, label: nil))
        #expect(
            try parse("circle", #"{"x":500,"y":500,"width":200,"height":80,"label":"Save"}"#)
                == .circle(x: 500, y: 500, width: 200, height: 80, label: "Save")
        )
        #expect(try parse("clear_marks", "{}") == .clearMarks)
        #expect(try parse("clear_marks", "") == .clearMarks)
    }

    @Test func circleNeedsAPositiveSize() {
        #expect(errorText("circle", #"{"x":500,"y":500,"width":0,"height":80}"#).contains("width"))
    }

    @Test func wait() throws {
        #expect(try parse("wait", #"{"milliseconds":1500}"#) == .wait(milliseconds: 1500))
        #expect(errorText("wait", #"{"milliseconds":60000}"#).contains("milliseconds"))
    }

    // MARK: Validation

    @Test func rejectsOutOfRangeCoordinates() {
        let text = errorText("click", #"{"x":1200,"y":10}"#)
        #expect(text.contains("x"))
        #expect(text.contains("0") && text.contains("1000"))
        #expect(!errorText("drag", #"{"from_x":10,"from_y":-1,"to_x":3,"to_y":4}"#).isEmpty)
    }

    @Test func rejectsMissingAndNonNumericCoordinates() {
        #expect(errorText("click", #"{"x":10}"#).contains("y"))
        #expect(errorText("click", #"{"x":"left","y":10}"#).contains("x"))
        #expect(errorText("click", #"{"x":true,"y":10}"#).contains("x"))
    }

    @Test func rejectsBadJSONAndUnknownTools() {
        #expect(errorText("click", "{not json").lowercased().contains("json"))
        #expect(errorText("click", "[1,2]").lowercased().contains("object"))
        #expect(errorText("launch_rockets", "{}").contains("launch_rockets"))
    }

    @Test func errorsNameTheTool() {
        #expect(errorText("right_click", #"{"x":5000,"y":1}"#).hasPrefix("right_click"))
    }

    // MARK: Actions

    @Test func onlyRealActionsChangeTheComputer() {
        #expect(ComputerAction.click(x: 1, y: 1, button: .left, count: 1).changesTheComputer)
        #expect(ComputerAction.typeText("a").changesTheComputer)
        #expect(ComputerAction.pressKeys(["cmd", "l"]).changesTheComputer)
        #expect(ComputerAction.openApp("Notes").changesTheComputer)
        #expect(ComputerAction.drag(fromX: 0, fromY: 0, toX: 1, toY: 1).changesTheComputer)
        #expect(ComputerAction.scroll(x: 1, y: 1, dx: 0, dy: 1).changesTheComputer)
        #expect(!ComputerAction.move(x: 1, y: 1).changesTheComputer)
        #expect(!ComputerAction.point(x: 1, y: 1, label: nil).changesTheComputer)
        #expect(!ComputerAction.circle(x: 1, y: 1, width: 1, height: 1, label: nil).changesTheComputer)
        #expect(!ComputerAction.clearMarks.changesTheComputer)
        #expect(!ComputerAction.wait(milliseconds: 10).changesTheComputer)
    }
}
