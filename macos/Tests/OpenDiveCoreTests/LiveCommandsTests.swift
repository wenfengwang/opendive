import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live computer commands")
struct LiveCommandsTests {
    private func commands(_ json: String) throws -> [LiveComputerCommand] {
        let event = try LiveServerEvent.decode(Data(json.utf8))
        return event.readyCommands.compactMap(LiveComputerCommand.parse)
    }

    @Test func parsesPointerCommandsFromTheWire() throws {
        let parsed = try commands(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"a","command":{"type":"computer.move","x":{"absolute":500},"y":{"absolute":240}}},
          {"op":"ready","command_id":"b","command":{"type":"computer.click","button":"left"}},
          {"op":"ready","command_id":"c","command":{"type":"computer.click","button":"right"}},
          {"op":"ready","command_id":"d","command":{"type":"computer.scroll","dy":-120,"dx":0}}
        ]}
        """#)
        #expect(parsed == [
            .move(x: LiveAxis(absolute: 500), y: LiveAxis(absolute: 240)),
            .click(button: .left, count: 1, x: nil, y: nil),
            .click(button: .right, count: 1, x: nil, y: nil),
            .scroll(dx: 0, dy: -120),
        ])
    }

    @Test func parsesDragAndKeyboardCommands() throws {
        let parsed = try commands(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"a","command":{"type":"computer.move","x":{"absolute":300},"y":{"absolute":300}}},
          {"op":"ready","command_id":"b","command":{"type":"computer.drag","button":"left"}},
          {"op":"ready","command_id":"c","command":{"type":"computer.move","x":{"absolute":500},"y":{"relative":100}}},
          {"op":"ready","command_id":"d","command":{"type":"computer.release"}},
          {"op":"ready","command_id":"e","command":{"type":"computer.hold","key":"cmd"}},
          {"op":"ready","command_id":"f","command":{"type":"computer.press","character":"c"}},
          {"op":"ready","command_id":"g","command":{"type":"computer.release"}},
          {"op":"ready","command_id":"h","command":{"type":"computer.press","key":"enter"}}
        ]}
        """#)
        #expect(parsed == [
            .move(x: LiveAxis(absolute: 300), y: LiveAxis(absolute: 300)),
            .drag(button: .left, x: nil, y: nil),
            .move(x: LiveAxis(absolute: 500), y: LiveAxis(relative: 100)),
            .release,
            .hold(key: "cmd"),
            .press(key: nil, character: "c", modifiers: []),
            .release,
            .press(key: "enter", character: nil, modifiers: []),
        ])
    }

    @Test func parsesTextAndSleepAsCompletedCommands() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"computer.commands","updates":[
          {"op":"begin","command_id":"t","command_type":"computer.text"},
          {"op":"delta","command_id":"t","field":"text","append":"hel"},
          {"op":"ready","command_id":"t","command":{"type":"computer.text","text":"hello"}},
          {"op":"ready","command_id":"s","command":{"type":"computer.sleep","ms":2000.0}}
        ]}
        """#.utf8))
        let parsed = event.readyCommands.compactMap(LiveComputerCommand.parse)
        #expect(parsed == [.text("hello"), .sleep(milliseconds: 2000)])
        // Begin/delta updates are not executed twice.
        #expect(event.readyCommands.count == 2)
    }

    @Test func ignoresDisplayCommandsAndKeepsUnknownsVisible() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"l","command":{"type":"computer.label","at":[10,20],"text":"Hi"}},
          {"op":"ready","command_id":"c","command":{"type":"computer.clear"}},
          {"op":"ready","command_id":"f","command":{"type":"computer.fill","from":[1,2],"to":[3,4]}},
          {"op":"ready","command_id":"x","command":{"type":"computer.activate","name":"Safari"}}
        ]}
        """#.utf8))
        let parsed = event.readyCommands.compactMap(LiveComputerCommand.parse)
        #expect(parsed == [.unsupported(type: "computer.activate")])
        #expect(event.readyCommands.count == 4)
    }

    @Test func resolvesConfirmAndExplicitClickTargets() throws {
        let parsed = try commands(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"c","command":{"type":"computer.confirm","ms":3000,"x":{"absolute":10},"y":{"absolute":20}}},
          {"op":"ready","command_id":"x","command":{"type":"computer.click","button":"left","count":2,"at":[30,40]}},
          {"op":"ready","command_id":"cancel","command":{"type":"computer.cancelConfirmation"}}
        ]}
        """#)
        #expect(parsed == [
            .confirm(milliseconds: 3000, x: LiveAxis(absolute: 10), y: LiveAxis(absolute: 20)),
            .click(button: .left, count: 2, x: LiveAxis(absolute: 30), y: LiveAxis(absolute: 40)),
            .cancelConfirmation,
        ])
    }
}

@Suite("Live pointer coordinates")
struct LivePointerResolverTests {
    @Test func resolvesAbsoluteRelativeAndMixedAxes() {
        let size = (width: 640.0, height: 360.0)
        let absolute = LivePointerResolver.resolvePoint(
            x: LiveAxis(absolute: 500), y: LiveAxis(absolute: 240),
            current: (50, 60), imageSize: size
        )
        #expect(absolute.x == 500)
        #expect(absolute.y == 240)

        let relative = LivePointerResolver.resolvePoint(
            x: LiveAxis(relative: 50), y: LiveAxis(relative: -20),
            current: (50, 60), imageSize: size
        )
        #expect(relative.x == 100)
        #expect(relative.y == 40)

        let mixed = LivePointerResolver.resolvePoint(
            x: LiveAxis(absolute: 500), y: LiveAxis(relative: 100),
            current: (300, 300), imageSize: (width: 640, height: 720)
        )
        #expect(mixed.x == 500)
        #expect(mixed.y == 400)
    }

    @Test func resolvesUnspecifiedAxisToCurrentAndClampsToFrame() {
        let size = (width: 640.0, height: 360.0)
        let partial = LivePointerResolver.resolvePoint(x: nil, y: LiveAxis(relative: 10), current: (300, 200), imageSize: size)
        #expect(partial.x == 300)
        #expect(partial.y == 210)

        let clamped = LivePointerResolver.resolvePoint(
            x: LiveAxis(absolute: 900), y: LiveAxis(relative: -1000),
            current: (300, 200), imageSize: size
        )
        #expect(clamped.x == 639.5)
        #expect(clamped.y == 0)
    }

    @Test func convertsBetweenImagePixelsAndGrid() {
        let size = (width: 640.0, height: 360.0)
        let grid = LivePointerResolver.gridPoint(imageX: 320, imageY: 180, imageSize: size)
        #expect(grid.x == 500)
        #expect(grid.y == 500)
        let image = LivePointerResolver.imagePoint(gridX: 500, gridY: 500, imageSize: size)
        #expect(image.x == 320)
        #expect(image.y == 180)
    }
}

@Suite("Named live hotkeys")
struct LiveNamedHotkeyTests {
    private func parse(_ fields: String) throws -> LiveComputerCommand? {
        let json = #"{"type":"computer.commands","updates":[{"op":"ready","command_id":"h","command":{"type":"computer.hotkey",\#(fields)}}]}"#
        guard case .commands(let updates) = try LiveServerEvent.decode(Data(json.utf8)),
              let command = updates.first?.command else { return nil }
        return LiveComputerCommand.parse(command)
    }

    @Test func mapsSpotlightToCommandSpace() throws {
        #expect(try parse(#""name":"spotlight""#) == .hotkey(keys: ["cmd", "space"]))
    }

    @Test func keepsExplicitKeysAheadOfName() throws {
        #expect(try parse(#""name":"spotlight","keys":["cmd","tab"]"#) == .hotkey(keys: ["cmd", "tab"]))
    }

    @Test func leavesUnknownNamesUnsupported() throws {
        #expect(try parse(#""name":"warp_drive""#) == .unsupported(type: "computer.hotkey"))
    }
}
