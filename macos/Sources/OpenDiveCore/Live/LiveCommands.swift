import Foundation

/// One axis of a pointer coordinate from the live computer protocol.
///
/// Commands address the captured video frame in pixels. An axis is either an absolute image
/// coordinate or a offset from the current pointer position; the client resolves both against
/// the frame that was last streamed.
public struct LiveAxis: Equatable, Sendable {
    public var absolute: Double?
    public var relative: Double?

    public init(absolute: Double? = nil, relative: Double? = nil) {
        self.absolute = absolute
        self.relative = relative
    }

    public static func parse(_ value: LiveJSON?) -> LiveAxis? {
        guard let value else { return nil }
        switch value {
        case .number(let number):
            return LiveAxis(absolute: number)
        case .object(let object):
            let absolute = object["absolute"]?.doubleValue
            let relative = object["relative"]?.doubleValue
            guard absolute != nil || relative != nil else { return nil }
            return LiveAxis(absolute: absolute, relative: relative)
        default:
            return nil
        }
    }
}

public enum LiveCommandButton: String, Equatable, Sendable {
    case left
    case right
    case middle
    case other

    public static func parse(_ value: LiveJSON?) -> LiveCommandButton {
        switch value?.stringValue?.lowercased() {
        case "right": .right
        case "middle", "center": .middle
        case "other": .other
        default: .left
        }
    }
}

/// A completed computer command from `computer.commands`. Streaming `begin`/`delta` updates are
/// not actions until their `ready` update arrives.
public enum LiveComputerCommand: Equatable, Sendable {
    case move(x: LiveAxis?, y: LiveAxis?)
    case click(button: LiveCommandButton, count: Int, x: LiveAxis?, y: LiveAxis?)
    case drag(button: LiveCommandButton, x: LiveAxis?, y: LiveAxis?)
    case release
    case scroll(dx: Double, dy: Double)
    case text(String)
    case hold(key: String)
    case press(key: String?, character: String?, modifiers: [String])
    case hotkey(keys: [String])
    case sleep(milliseconds: Int)
    case confirm(milliseconds: Int, x: LiveAxis?, y: LiveAxis?)
    case cancelConfirmation
    case stop
    case hangup
    case finish
    case unsupported(type: String)

    private static let namedHotkeys: [String: [String]] = [
        "spotlight": ["cmd", "space"],
    ]

    /// Parses a ready command. Returns nil for drawing commands, which the overlay handles.
    public static func parse(_ command: LiveCommand) -> LiveComputerCommand? {
        let fields = command.fields
        switch command.type {
        case "computer.move":
            return .move(x: LiveAxis.parse(fields["x"]), y: LiveAxis.parse(fields["y"]))
        case "computer.click":
            let point = fields["at"]?.arrayValue?.compactMap(\.doubleValue)
            let x = LiveAxis.parse(fields["x"]) ?? point.flatMap { $0.count > 0 ? LiveAxis(absolute: $0[0]) : nil }
            let y = LiveAxis.parse(fields["y"]) ?? point.flatMap { $0.count > 1 ? LiveAxis(absolute: $0[1]) : nil }
            let count = Int(fields["count"]?.doubleValue ?? fields["clicks"]?.doubleValue ?? 1)
            return .click(button: LiveCommandButton.parse(fields["button"]), count: max(1, count), x: x, y: y)
        case "computer.drag":
            return .drag(button: LiveCommandButton.parse(fields["button"]), x: LiveAxis.parse(fields["x"]), y: LiveAxis.parse(fields["y"]))
        case "computer.release":
            return .release
        case "computer.scroll":
            return .scroll(dx: fields["dx"]?.doubleValue ?? 0, dy: fields["dy"]?.doubleValue ?? 0)
        case "computer.text", "computer.type":
            guard let text = fields["text"]?.stringValue else { return .unsupported(type: command.type) }
            return .text(text)
        case "computer.hold":
            guard let key = fields["key"]?.stringValue ?? fields["character"]?.stringValue else { return .unsupported(type: command.type) }
            return .hold(key: key)
        case "computer.press":
            let modifiers = fields["modifiers"]?.arrayValue?.compactMap(\.stringValue) ?? []
            return .press(key: fields["key"]?.stringValue, character: fields["character"]?.stringValue, modifiers: modifiers)
        case "computer.hotkey":
            if let keys = fields["keys"]?.arrayValue?.compactMap(\.stringValue) {
                return .hotkey(keys: keys)
            }
            if let key = fields["key"]?.stringValue { return .hotkey(keys: [key]) }
            if let name = fields["name"]?.stringValue, let keys = namedHotkeys[name] { return .hotkey(keys: keys) }
            return .unsupported(type: command.type)
        case "computer.sleep", "computer.wait":
            let milliseconds = fields["ms"]?.doubleValue ?? fields["milliseconds"]?.doubleValue ?? 0
            return .sleep(milliseconds: max(0, Int(milliseconds)))
        case "computer.confirm":
            let point = fields["at"]?.arrayValue?.compactMap(\.doubleValue)
            let x = LiveAxis.parse(fields["x"]) ?? point.flatMap { $0.count > 0 ? LiveAxis(absolute: $0[0]) : nil }
            let y = LiveAxis.parse(fields["y"]) ?? point.flatMap { $0.count > 1 ? LiveAxis(absolute: $0[1]) : nil }
            let milliseconds = fields["ms"]?.doubleValue ?? fields["milliseconds"]?.doubleValue ?? 0
            return .confirm(milliseconds: max(0, Int(milliseconds)), x: x, y: y)
        case "computer.cancelConfirmation", "computer.cancel_confirmation":
            return .cancelConfirmation
        case "computer.stop":
            return .stop
        case "computer.hangup":
            return .hangup
        case "computer.finish":
            return .finish
        case _ where LiveDrawCommand.handles(command.type):
            return nil
        default:
            return .unsupported(type: command.type)
        }
    }
}

public extension LiveServerEvent {
    /// Ready commands from a `computer.commands` event, in wire order.
    var readyCommands: [LiveCommand] {
        readyUpdates.map(\.command)
    }

    /// Ready commands with their ids and the capture time of the frame they were based on.
    var readyUpdates: [(commandID: String?, command: LiveCommand, capturedAt: Date?, points: LiveJSON?)] {
        guard case .commands(let updates) = self else { return [] }
        return updates.compactMap { update in
            guard update.operation == .ready, let command = update.command else { return nil }
            let capturedAt = update.inputVideoCaptureNTPMilliseconds.map(LiveCaptureTime.date(ntpMilliseconds:))
            return (update.commandID, command, capturedAt, update.points)
        }
    }

    /// Ids of commands the service withdrew.
    var cancelledCommandIDs: [String] {
        guard case .commands(let updates) = self else { return [] }
        return updates.compactMap { $0.operation == .cancelled ? $0.commandID : nil }
    }
}

/// Resolves protocol pointer coordinates against the image frame.
///
/// The model addresses the video frame in pixels. An absolute axis replaces the current pointer
/// coordinate; a relative axis is added to it. Both are clamped to the frame.
public enum LivePointerResolver {
    public static func resolveAxis(_ axis: LiveAxis?, current: Double, limit: Double) -> Double {
        var value = current
        if let absolute = axis?.absolute { value = absolute }
        if let relative = axis?.relative { value += relative }
        return min(max(value, 0), max(0, limit - 0.5))
    }

    public static func resolvePoint(
        x: LiveAxis?,
        y: LiveAxis?,
        current: (x: Double, y: Double),
        imageSize: (width: Double, height: Double)
    ) -> (x: Double, y: Double) {
        (
            resolveAxis(x, current: current.x, limit: imageSize.width),
            resolveAxis(y, current: current.y, limit: imageSize.height)
        )
    }

    /// The 0...1000 grid coordinate for an image pixel coordinate.
    public static func gridPoint(imageX: Double, imageY: Double, imageSize: (width: Double, height: Double)) -> (x: Double, y: Double) {
        guard imageSize.width > 0, imageSize.height > 0 else { return (0, 0) }
        return (
            imageX / imageSize.width * FrameGeometry.gridSize,
            imageY / imageSize.height * FrameGeometry.gridSize
        )
    }

    /// The image pixel coordinate for a 0...1000 grid coordinate.
    public static func imagePoint(gridX: Double, gridY: Double, imageSize: (width: Double, height: Double)) -> (x: Double, y: Double) {
        (gridX / FrameGeometry.gridSize * imageSize.width, gridY / FrameGeometry.gridSize * imageSize.height)
    }
}

extension LiveServerEvent {
    /// Whether the raw event should be kept for inspection: anything the session does not act on
    /// yet, plus drawing and confirmation commands. Ready pointer and keyboard commands are skipped.
    public var needsRawCapture: Bool {
        switch self {
        case .sessionCreated:
            return false
        case .commands(let updates):
            return updates.contains { update in
                switch update.operation {
                case .begin, .delta:
                    return false
                case .cancelled, .other:
                    return true
                case .ready:
                    guard let command = update.command else { return true }
                    switch LiveComputerCommand.parse(command) {
                    case nil, .unsupported?, .confirm?, .cancelConfirmation?:
                        return true
                    default:
                        return false
                    }
                }
            }
        case .labelUpdated, .safetyStarted, .safetyFinished, .accepted, .serviceError, .closed, .unknown:
            return true
        }
    }
}

/// How the session answers the service's requests to confirm an action, like a permission mode.
public enum LiveConfirmationMode: Sendable {
    /// Every confirmation is treated as approved and its click runs at once.
    case autoApprove
    /// Reserved for asking the user; confirmations do nothing until it is implemented.
    case ask
}

extension LiveComputerCommand {
    /// The command to run under `mode`. A confirmation is a pending click at its point (or the
    /// pointer when it has none); nil means there is nothing to run.
    public func resolvingConfirmation(_ mode: LiveConfirmationMode) -> LiveComputerCommand? {
        switch self {
        case let .confirm(_, x, y):
            switch mode {
            case .autoApprove: return .click(button: .left, count: 1, x: x, y: y)
            case .ask: return nil
            }
        case .cancelConfirmation:
            return nil
        default:
            return self
        }
    }
}

public extension LiveComputerCommand {
    /// Whether the command asks to end the session, as if the user pressed Stop.
    var endsSession: Bool {
        switch self {
        case .stop, .hangup, .finish: true
        default: false
        }
    }

    /// Whether the command presses a mouse button at a place on screen.
    var pressesPointer: Bool {
        switch self {
        case .click, .drag: true
        default: false
        }
    }

    /// The result reported for a command that ends the session.
    static let sessionEndedResult = LiveInputResult.done("ended session")

    /// What the action did, for the session record. `meta` is always kept; typed text goes in
    /// `content`, which is dropped when the record keeps no content.
    var recordDetails: (meta: [String: LiveJSON], content: [String: LiveJSON]) {
        func place(_ x: LiveAxis?, _ y: LiveAxis?) -> [String: LiveJSON] {
            guard let x = x?.absolute, let y = y?.absolute else { return [:] }
            return ["at": .array([.number(x), .number(y)])]
        }
        switch self {
        case .move(let x, let y):
            return (place(x, y), [:])
        case .click(let button, let count, let x, let y):
            return (["button": .string(button.rawValue), "count": .number(Double(count))].merging(place(x, y)) { $1 }, [:])
        case .drag(let button, let x, let y):
            return (["button": .string(button.rawValue)].merging(place(x, y)) { $1 }, [:])
        case .scroll(let dx, let dy):
            return (["dx": .number(dx), "dy": .number(dy)], [:])
        case .text(let text):
            return (["characters": .number(Double(text.count))], ["text": .string(text)])
        case .hold(let key):
            return (["key": .string(key)], [:])
        case .press(let key, let character, let modifiers):
            var meta: [String: LiveJSON] = [:]
            if let key { meta["key"] = .string(key) }
            if !modifiers.isEmpty { meta["modifiers"] = .string(modifiers.joined(separator: "+")) }
            return (meta, character.map { ["character": .string($0)] } ?? [:])
        case .hotkey(let keys):
            return (["keys": .string(keys.joined(separator: "+"))], [:])
        case .sleep(let milliseconds):
            return (["sleep_ms": .number(Double(milliseconds))], [:])
        case .unsupported(let type):
            return (["type": .string(type)], [:])
        case .release, .confirm, .cancelConfirmation, .stop, .hangup, .finish:
            return ([:], [:])
        }
    }
}
