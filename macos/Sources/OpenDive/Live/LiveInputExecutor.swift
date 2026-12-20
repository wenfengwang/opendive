import AppKit
import ApplicationServices
import CoreGraphics
import OpenDiveCore
import os

/// Runs a live session's pointer and keyboard commands on the Mac and reports what happened.
///
/// Coordinates are pixels of the captured video frame, mapped through the current composite
/// geometry; a pointer command aimed at a display's thumbnail shows that display in the large view
/// instead. Keyboard input goes to a destination, the frontmost app and its focused element,
/// and stops if that destination changes. Drags and held keys stay down across commands until a
/// release, a stop, or `cancel()`.
@MainActor
final class LiveInputExecutor: LiveActionExecuting {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live-input")
    private static let keyGap: Duration = .milliseconds(8)
    private static let typingGap: Duration = .milliseconds(6)

    private struct Element: Equatable {
        let raw: AXUIElement
        static func == (lhs: Element, rhs: Element) -> Bool { CFEqual(lhs.raw, rhs.raw) }
    }

    private struct DestinationChanged: Error {}

    enum PointerActivity {
        case moved(from: CGPoint, to: CGPoint)
        case clicked(LiveCommandButton, count: Int, at: CGPoint)
        case dragBegan(at: CGPoint)
        case dragEnded
        case scrolled(at: CGPoint)
    }

    var onPointer: ((PointerActivity) -> Void)?

    private let takeover: TakeoverMonitor
    private let geometry: () -> CompositeGeometry?
    private let peek: (UInt32) -> Bool
    private let guardsSensitiveControls: Bool
    private let source: CGEventSource?
    private var heldModifiers: [String] = []
    private var heldKeys: [(name: String, code: UInt16, flags: CGEventFlags)] = []
    private var dragButton: LiveCommandButton?
    private var clickChain = 0
    private var lastClick: (button: LiveCommandButton, point: CGPoint, at: TimeInterval)?

    /// `guardsSensitiveControls` refuses clicks and drags on controls labelled as outward or
    /// destructive actions, for confirmation modes that review those actions.
    init(
        takeover: TakeoverMonitor,
        geometry: @escaping () -> CompositeGeometry?,
        peek: @escaping (UInt32) -> Bool,
        guardsSensitiveControls: Bool
    ) {
        self.takeover = takeover
        self.geometry = geometry
        self.peek = peek
        self.guardsSensitiveControls = guardsSensitiveControls
        let source = CGEventSource(stateID: .privateState)
        source?.userData = SyntheticInput.sourceUserData
        // The user must always be able to grab the mouse, so never suppress their input.
        source?.localEventsSuppressionInterval = 0
        source?.setLocalEventsFilterDuringSuppressionState(
            [.permitLocalMouseEvents, .permitLocalKeyboardEvents, .permitSystemDefinedEvents],
            state: .eventSuppressionStateSuppressionInterval
        )
        self.source = source
    }

    /// Releases any held mouse button, key or modifier and forgets click grouping.
    func cancel() {
        releaseHeld()
    }

    func perform(_ command: LiveComputerCommand) async -> LiveInputResult {
        guard !Task.isCancelled, !takeover.userIsInControl else { return .interrupted }
        guard AXIsProcessTrusted() else { return .blocked(.accessibilityMissing) }
        switch command {
        case let .move(x, y):
            guard let resolved = target(x: x, y: y) else { return .blocked(.noFrame) }
            guard case .screen(let target) = resolved else { return show(resolved) }
            resetClickChain()
            return await movePointer(to: target, dragging: dragButton != nil) ? .done("moved") : .interrupted
        case let .click(button, count, x, y):
            guard let resolved = target(x: x, y: y) else { return .blocked(.noFrame) }
            guard case .screen(let target) = resolved else { return show(resolved) }
            return await click(button: button, count: count, at: target)
        case let .drag(button, x, y):
            guard let resolved = target(x: x, y: y) else { return .blocked(.noFrame) }
            guard case .screen(let target) = resolved else { return show(resolved) }
            return await beginDrag(button: button, at: target)
        case .release:
            releaseHeld()
            return .done("released")
        case let .scroll(dx, dy):
            return await scroll(dx: dx, dy: dy)
        case let .text(text):
            return await type(text)
        case let .hold(key):
            return hold(key)
        case let .press(key, character, modifiers):
            return await press(key: key, character: character, modifiers: modifiers)
        case let .hotkey(keys):
            return await chord(heldModifiers + keys)
        case let .sleep(milliseconds):
            resetClickChain()
            try? await Task.sleep(for: .milliseconds(milliseconds))
            return Task.isCancelled ? .interrupted : .done("waited")
        case .stop, .hangup, .finish:
            releaseHeld()
            return .done("released")
        case .confirm, .cancelConfirmation:
            return .blocked(.unsupported("confirmation"))
        case let .unsupported(type):
            return .blocked(.unsupported(type))
        }
    }

    // MARK: - Coordinates

    private func target(x: LiveAxis?, y: LiveAxis?) -> CompositeGeometry.Target? {
        guard let geometry = geometry() else { return nil }
        let size = (Double(geometry.imageSize.width), Double(geometry.imageSize.height))
        guard size.0 > 0, size.1 > 0 else { return nil }
        let pointer = geometry.main.picturePoint(screen: currentPointer())
        let resolved = LivePointerResolver.resolvePoint(x: x, y: y, current: (pointer.x, pointer.y), imageSize: size)
        return geometry.target(picture: LivePicturePoint(x: resolved.x, y: resolved.y))
    }

    private func show(_ target: CompositeGeometry.Target) -> LiveInputResult {
        guard case .peek(let display) = target else { return .blocked(.noFrame) }
        resetClickChain()
        guard peek(display.id) else { return .blocked(.noFrame) }
        Self.log.info("Peeked at display \(display.number)")
        return .done("showed display \(display.number) in the large view")
    }

    private func currentPointer() -> CGPoint {
        CGEvent(source: nil)?.location ?? .zero
    }

    // MARK: - Pointer

    private func movePointer(to target: CGPoint, dragging: Bool) async -> Bool {
        let start = currentPointer()
        onPointer?(.moved(from: start, to: target))
        let path = PointerPath.points(from: start, to: target)
        let flags = modifierFlags
        for (index, point) in path.enumerated() {
            guard !Task.isCancelled, !takeover.userIsInControl else { return false }
            if let button = dragButton, dragging {
                let types = mouseTypes(for: button)
                post(mouseEvent(types.dragged, at: point, button: types.cgButton, flags: flags, clickState: 1))
            } else {
                post(mouseEvent(.mouseMoved, at: point, button: .left, flags: [], clickState: 0))
            }
            if index < path.count - 1 {
                try? await Task.sleep(for: .seconds(PointerPath.stepInterval))
            }
        }
        return !Task.isCancelled && !takeover.userIsInControl
    }

    private func refusal(at point: CGPoint) -> LiveInputBlock? {
        if ActionTarget.hitsOpenDive(point) { return .ownWindow }
        if guardsSensitiveControls, ActionTarget.isSensitive(at: point) { return .sensitiveControl }
        return nil
    }

    private func click(button: LiveCommandButton, count: Int, at point: CGPoint) async -> LiveInputResult {
        if let refusal = refusal(at: point) { return .blocked(refusal) }
        if hypot(currentPointer().x - point.x, currentPointer().y - point.y) > 1 {
            guard await movePointer(to: point, dragging: false) else { return .interrupted }
            if let refusal = refusal(at: point) { return .blocked(refusal) }
        }
        let now = ProcessInfo.processInfo.systemUptime
        let total = max(1, count)
        var chain = 1
        if total == 1, let lastClick, lastClick.button == button, now - lastClick.at < 0.5,
           hypot(lastClick.point.x - point.x, lastClick.point.y - point.y) < 3 {
            chain = min(clickChain + 1, 3)
        }
        let types = mouseTypes(for: button)
        let flags = modifierFlags
        onPointer?(.clicked(button, count: total, at: point))
        for index in 0..<total {
            if index > 0 { try? await Task.sleep(for: .milliseconds(70)) }
            guard !Task.isCancelled, !takeover.userIsInControl else { return .interrupted }
            let state = total > 1 ? min(index + 1, 3) : chain
            post(mouseEvent(types.down, at: point, button: types.cgButton, flags: flags, clickState: state))
            try? await Task.sleep(for: .milliseconds(12))
            post(mouseEvent(types.up, at: point, button: types.cgButton, flags: flags, clickState: state))
        }
        if !Task.isCancelled {
            clickChain = total > 1 ? min(total, 3) : chain
            lastClick = (button, point, ProcessInfo.processInfo.systemUptime)
        }
        return .done("clicked \(button.rawValue) x\(total > 1 ? total : chain)")
    }

    private func beginDrag(button: LiveCommandButton, at point: CGPoint) async -> LiveInputResult {
        if let refusal = refusal(at: point) { return .blocked(refusal) }
        if dragButton != nil { releaseHeld() }
        if hypot(currentPointer().x - point.x, currentPointer().y - point.y) > 1 {
            guard await movePointer(to: point, dragging: false) else { return .interrupted }
        }
        guard !Task.isCancelled, !takeover.userIsInControl else { return .interrupted }
        let types = mouseTypes(for: button)
        post(mouseEvent(types.down, at: point, button: types.cgButton, flags: modifierFlags, clickState: 1))
        dragButton = button
        onPointer?(.dragBegan(at: point))
        resetClickChain()
        return .done("began drag with \(button.rawValue)")
    }

    private func scroll(dx: Double, dy: Double) async -> LiveInputResult {
        resetClickChain()
        let point = currentPointer()
        onPointer?(.scrolled(at: point))
        // Protocol deltas are negative for content moving down or right; ScrollPlan uses the
        // opposite sign.
        for step in ScrollPlan.steps(dx: -dx, dy: -dy) {
            guard !Task.isCancelled, !takeover.userIsInControl else { return .interrupted }
            guard let event = CGEvent(
                scrollWheelEvent2Source: source, units: .line, wheelCount: 2,
                wheel1: step.vertical, wheel2: step.horizontal, wheel3: 0
            ) else { continue }
            event.location = point
            event.flags = modifierFlags
            post(event)
            try? await Task.sleep(for: .seconds(ScrollPlan.stepInterval))
        }
        return .done("scrolled")
    }

    // MARK: - Keyboard

    private func destination(typing: Bool) -> Result<InputFocus<Element>, LiveInputBlock> {
        let frontmost = NSWorkspace.shared.frontmostApplication?.processIdentifier
        let focused = ActionTarget.focusedElement()
        let decision = LiveKeyboardRules.decide(
            typing: typing,
            frontmostIsSelf: frontmost == getpid() || NSApp.isActive,
            hasFocusedElement: focused != nil,
            focusedIsSecure: focused.map(ActionTarget.isSecureField) ?? false
        )
        guard case .allow(let track) = decision else {
            if case .block(let reason) = decision { return .failure(reason) }
            return .failure(.destinationChanged)
        }
        let foreground = { NSWorkspace.shared.frontmostApplication?.processIdentifier }
        do {
            if track {
                return .success(try InputFocus(foreground: foreground) { ActionTarget.focusedElement().map(Element.init) })
            }
            return .success(try InputFocus<Element>(foreground: foreground))
        } catch {
            return .failure(.destinationChanged)
        }
    }

    private func check(_ focus: InputFocus<Element>) throws {
        try Task.checkCancellation()
        if takeover.userIsInControl { throw HeldInput<PreparedInput>.Interrupted() }
        do {
            try focus.requireForeground()
            if focus.tracksTarget { try focus.requireTarget() }
        } catch is InputFocusChanged {
            throw DestinationChanged()
        }
    }

    private func hold(_ raw: String) -> LiveInputResult {
        guard let name = KeyNames.canonical(raw) else { return .blocked(.unknownKey(raw)) }
        if KeyCodes.modifiers[name] != nil {
            if !heldModifiers.contains(name) { heldModifiers.append(name) }
            return .done("holding \(name)")
        }
        guard let key = KeyCodes.key(name, characterKeyCodes: KeyboardLayout.characterKeyCodes()) else {
            return .blocked(.unknownKey(raw))
        }
        guard !heldKeys.contains(where: { $0.name == name }) else { return .done("holding \(name)") }
        let flags = key.flags.union(modifierFlags)
        post(keyEvent(key.code, down: true, flags: flags))
        heldKeys.append((name, key.code, flags))
        return .done("holding \(name)")
    }

    private func press(key: String?, character: String?, modifiers: [String]) async -> LiveInputResult {
        var keys = heldModifiers
        for modifier in modifiers {
            if let name = KeyNames.canonical(modifier), KeyCodes.modifiers[name] != nil, !keys.contains(name) {
                keys.append(name)
            }
        }
        if let key {
            keys.append(key)
        } else if let character {
            if keys.isEmpty, KeyNames.canonical(character) == nil { return await type(character) }
            keys.append(character)
        } else {
            return .blocked(.unknownKey(""))
        }
        return await chord(keys)
    }

    private func chord(_ names: [String]) async -> LiveInputResult {
        resetClickChain()
        let chord: KeyChord
        do {
            chord = try KeyChord(names, characterKeyCodes: KeyboardLayout.characterKeyCodes())
        } catch {
            return .blocked(.unknownKey(names.joined(separator: "+")))
        }
        let focus: InputFocus<Element>
        switch destination(typing: false) {
        case .success(let value): focus = value
        case .failure(let reason): return .blocked(reason)
        }
        let isShortcut = names.contains { ["cmd", "ctrl"].contains(KeyNames.canonical($0)) }
        do {
            let send = { [self] in
                try await takeover.withHeldInput { held in try await post(chord, focus: focus, held: held) }
            }
            // Input methods ignore shortcuts with cmd or ctrl, so only plain keys need a plain layout.
            if isShortcut { try await send() } else { try await KeyboardLayout.withPlainTyping(send) }
            return .done("pressed \(names.joined(separator: "+"))")
        } catch is DestinationChanged {
            return .blocked(.destinationChanged)
        } catch {
            return .interrupted
        }
    }

    private func type(_ text: String) async -> LiveInputResult {
        guard !text.isEmpty else { return .done("typed nothing") }
        resetClickChain()
        if !heldKeys.isEmpty || !heldModifiers.isEmpty {
            Self.log.info("Released held input before typing")
            releaseHeld()
        }
        let focus: InputFocus<Element>
        switch destination(typing: true) {
        case .success(let value): focus = value
        case .failure(let reason): return .blocked(reason)
        }
        do {
            try await KeyboardLayout.withPlainTyping {
                try await takeover.withHeldInput { held in
                    for chunk in TypingPlan.chunks(text) {
                        switch chunk {
                        case .text(let run):
                            try check(focus)
                            try held.press(unicode(run, down: true), release: unicode(run, down: false))
                            try held.lift()
                        case .key(let name):
                            try await post(try KeyChord([name]), focus: focus, held: held)
                        }
                        try await Task.sleep(for: Self.typingGap)
                    }
                }
            }
            return .done("typed \(text.count) characters")
        } catch is DestinationChanged {
            return .blocked(.destinationChanged)
        } catch {
            return .interrupted
        }
    }

    /// Posts a chord; if interrupted half-way, the held input releases whatever is still down.
    private func post(_ chord: KeyChord, focus: InputFocus<Element>, held: HeldInput<PreparedInput>) async throws {
        for (index, stroke) in chord.strokes.enumerated() {
            if stroke.isDown {
                try check(focus)
                // KeyChord releases in reverse order. Prepare the matching up before the down.
                let up = chord.strokes[chord.strokes.count - 1 - index]
                try held.press(try prepared(keyEvent(stroke.keyCode, down: true, flags: stroke.flags)),
                               release: try prepared(keyEvent(up.keyCode, down: false, flags: up.flags)))
            } else {
                try held.lift()
            }
            try await Task.sleep(for: Self.keyGap)
        }
    }

    private func unicode(_ text: String, down: Bool) throws -> PreparedInput {
        let event = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down)
        event?.flags = []
        let units = Array(text.utf16)
        units.withUnsafeBufferPointer { event?.keyboardSetUnicodeString(stringLength: $0.count, unicodeString: $0.baseAddress) }
        return try prepared(event)
    }

    private func prepared(_ event: CGEvent?) throws -> PreparedInput {
        guard let event else { throw ToolError("could not prepare an input event") }
        return PreparedInput(event)
    }

    // MARK: - Held input

    private func releaseHeld() {
        if let button = dragButton {
            let types = mouseTypes(for: button)
            post(mouseEvent(types.up, at: currentPointer(), button: types.cgButton, flags: modifierFlags, clickState: 1))
            dragButton = nil
            onPointer?(.dragEnded)
        }
        for key in heldKeys.reversed() {
            post(keyEvent(key.code, down: false, flags: key.flags))
        }
        heldKeys.removeAll()
        heldModifiers.removeAll()
        resetClickChain()
    }

    private var modifierFlags: CGEventFlags {
        heldModifiers.reduce(into: CGEventFlags()) { flags, key in
            if let modifier = KeyCodes.modifiers[key] { flags.insert(modifier.flag) }
        }
    }

    private func resetClickChain() {
        clickChain = 0
        lastClick = nil
    }

    // MARK: - Events

    private func mouseTypes(for button: LiveCommandButton) -> (down: CGEventType, up: CGEventType, dragged: CGEventType, cgButton: CGMouseButton) {
        switch button {
        case .left: (.leftMouseDown, .leftMouseUp, .leftMouseDragged, .left)
        case .right: (.rightMouseDown, .rightMouseUp, .rightMouseDragged, .right)
        case .middle, .other: (.otherMouseDown, .otherMouseUp, .otherMouseDragged, .center)
        }
    }

    private func mouseEvent(_ type: CGEventType, at point: CGPoint, button: CGMouseButton, flags: CGEventFlags, clickState: Int) -> CGEvent? {
        guard let event = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: button) else {
            return nil
        }
        event.flags = flags
        if clickState > 0 { event.setIntegerValueField(.mouseEventClickState, value: Int64(clickState)) }
        return event
    }

    private func keyEvent(_ code: UInt16, down: Bool, flags: CGEventFlags) -> CGEvent? {
        let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
        event?.flags = flags
        return event
    }

    private func post(_ event: CGEvent?) {
        guard let event else { return }
        PreparedInput(event).post()
    }
}
