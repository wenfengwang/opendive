import AppKit
import ApplicationServices
import CoreGraphics
import OpenDiveCore
import os

/// Executes computer commands streamed by a live session.
///
/// Coordinates arrive as pixel positions in the captured video frame. The executor maps them
/// through the current display geometry, follows the user's takeover state, and keeps a drag or
/// modifier hold consistent until the matching release arrives.
@MainActor
final class LiveHands {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live-hands")

    private let takeover: TakeoverMonitor
    private let keyboard: MacHands
    private let geometry: () -> FrameGeometry?
    private let source: CGEventSource?
    private var heldModifiers: [String] = []
    private var dragButton: LiveCommandButton?
    private var clickChain = 0
    private var lastClick: (button: LiveCommandButton, point: CGPoint, at: TimeInterval)?

    init(takeover: TakeoverMonitor, keyboard: MacHands, geometry: @escaping () -> FrameGeometry?) {
        self.takeover = takeover
        self.keyboard = keyboard
        self.geometry = geometry
        let source = CGEventSource(stateID: .privateState)
        source?.userData = SyntheticInput.sourceUserData
        source?.localEventsSuppressionInterval = 0
        source?.setLocalEventsFilterDuringSuppressionState(
            [.permitLocalMouseEvents, .permitLocalKeyboardEvents, .permitSystemDefinedEvents],
            state: .eventSuppressionStateSuppressionInterval
        )
        self.source = source
    }

    /// Releases any mouse button or modifier and forgets click grouping.
    func cancel() {
        releaseHeld()
        resetClickChain()
    }

    func perform(_ command: LiveComputerCommand) async {
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        guard AXIsProcessTrusted() else {
            Self.log.error("Skipped action without Accessibility permission")
            return
        }
        switch command {
        case let .move(x, y):
            guard let target = screenPoint(x: x, y: y) else { return }
            resetClickChain()
            await movePointer(to: target, dragging: dragButton != nil)
        case let .click(button, count, x, y):
            guard let target = screenPoint(x: x, y: y) else { return }
            await click(button: button, count: count, at: target)
        case let .drag(button, x, y):
            guard let target = screenPoint(x: x, y: y) else { return }
            await beginDrag(button: button, at: target)
        case .release:
            releaseHeld()
        case let .scroll(dx, dy):
            await scroll(dx: dx, dy: dy)
        case let .text(text):
            await type(text)
        case let .hold(key):
            hold(key)
        case let .press(key, character, modifiers):
            await press(key: key, character: character, modifiers: modifiers)
        case let .hotkey(keys):
            await hotkey(keys)
        case let .sleep(milliseconds):
            resetClickChain()
            try? await Task.sleep(for: .milliseconds(milliseconds))
        case let .confirm(milliseconds, _, _):
            Self.log.notice("Confirmation request (\(milliseconds, privacy: .public) ms) is not wired to a countdown yet")
        case .cancelConfirmation:
            break
        case .stop, .hangup, .finish:
            releaseHeld()
        case let .unsupported(type):
            Self.log.info("Ignoring unsupported live command \(type, privacy: .public)")
        }
    }

    // MARK: - Coordinates

    private func screenPoint(x: LiveAxis?, y: LiveAxis?) -> CGPoint? {
        guard let geometry = geometry() else { return nil }
        let size = geometry.imageSize
        guard size.width > 0, size.height > 0 else { return nil }
        let current = currentImagePoint(in: geometry)
        let resolved = LivePointerResolver.resolvePoint(
            x: x,
            y: y,
            current: current,
            imageSize: (Double(size.width), Double(size.height))
        )
        let grid = LivePointerResolver.gridPoint(
            imageX: resolved.x,
            imageY: resolved.y,
            imageSize: (Double(size.width), Double(size.height))
        )
        return geometry.screenPoint(gridX: grid.x, gridY: grid.y)
    }

    private func currentImagePoint(in geometry: FrameGeometry) -> (x: Double, y: Double) {
        let location = currentPointer()
        let grid = geometry.gridPoint(screen: location)
        return LivePointerResolver.imagePoint(
            gridX: grid.x,
            gridY: grid.y,
            imageSize: (Double(geometry.imageSize.width), Double(geometry.imageSize.height))
        )
    }

    private func currentPointer() -> CGPoint {
        CGEvent(source: nil)?.location ?? .zero
    }

    // MARK: - Pointer

    @discardableResult
    private func movePointer(to target: CGPoint, dragging: Bool) async -> Bool {
        guard !takeover.userIsInControl else { return false }
        let start = currentPointer()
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

    private func click(button: LiveCommandButton, count: Int, at point: CGPoint) async {
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        guard !ActionTarget.hitsOpenDive(point) else {
            Self.log.info("Skipped a click on OpenDive's own window")
            return
        }
        guard !ActionTarget.isSensitive(at: point) else {
            Self.log.notice("Skipped a click on a sensitive control")
            return
        }
        if hypot(currentPointer().x - point.x, currentPointer().y - point.y) > 1 {
            guard await movePointer(to: point, dragging: false) else { return }
        }
        guard !takeover.userIsInControl, !ActionTarget.hitsOpenDive(point), !ActionTarget.isSensitive(at: point) else {
            return
        }

        let now = ProcessInfo.processInfo.systemUptime
        let total = max(1, count)
        var chain = 1
        if total == 1,
           let lastClick,
           lastClick.button == button,
           now - lastClick.at < 0.5,
           hypot(lastClick.point.x - point.x, lastClick.point.y - point.y) < 3 {
            chain = min(clickChain + 1, 3)
        }
        let types = mouseTypes(for: button)
        let flags = modifierFlags
        let repetitions = total > 1 ? total : 1
        for index in 0..<repetitions {
            if index > 0 { try? await Task.sleep(for: .milliseconds(70)) }
            guard !Task.isCancelled, !takeover.userIsInControl else { break }
            let state = total > 1 ? min(index + 1, 3) : chain
            post(mouseEvent(types.down, at: point, button: types.cgButton, flags: flags, clickState: state))
            try? await Task.sleep(for: .milliseconds(12))
            post(mouseEvent(types.up, at: point, button: types.cgButton, flags: flags, clickState: state))
        }
        clickChain = total > 1 ? min(total, 3) : chain
        lastClick = (button, point, ProcessInfo.processInfo.systemUptime)
        Self.log.info("Clicked \(button.rawValue, privacy: .public) x\(chain, privacy: .public)")
    }

    private func beginDrag(button: LiveCommandButton, at point: CGPoint) async {
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        guard !ActionTarget.hitsOpenDive(point), !ActionTarget.isSensitive(at: point) else {
            Self.log.notice("Skipped a drag starting on a protected target")
            return
        }
        if dragButton != nil { releaseHeld() }
        if hypot(currentPointer().x - point.x, currentPointer().y - point.y) > 1 {
            guard await movePointer(to: point, dragging: false) else { return }
        }
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        let types = mouseTypes(for: button)
        post(mouseEvent(types.down, at: point, button: types.cgButton, flags: modifierFlags, clickState: 1))
        dragButton = button
        resetClickChain()
        Self.log.info("Began drag with \(button.rawValue, privacy: .public)")
    }

    private func releaseHeld() {
        if let button = dragButton {
            let types = mouseTypes(for: button)
            let point = currentPointer()
            post(mouseEvent(types.up, at: point, button: types.cgButton, flags: modifierFlags, clickState: 1))
            dragButton = nil
            Self.log.info("Released drag")
        }
        heldModifiers.removeAll()
        resetClickChain()
    }

    private func scroll(dx: Double, dy: Double) async {
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        resetClickChain()
        let point = currentPointer()
        // Protocol deltas are negative for content movement down/right; ScrollPlan uses the
        // opposite sign (positive scrolls down/right).
        for step in ScrollPlan.steps(dx: -dx, dy: -dy) {
            guard !Task.isCancelled, !takeover.userIsInControl else { return }
            guard let event = CGEvent(
                scrollWheelEvent2Source: source, units: .line, wheelCount: 2,
                wheel1: step.vertical, wheel2: step.horizontal, wheel3: 0
            ) else { continue }
            event.location = point
            event.flags = modifierFlags
            post(event)
            try? await Task.sleep(for: .seconds(ScrollPlan.stepInterval))
        }
    }

    // MARK: - Keyboard

    private func hold(_ rawKey: String) {
        guard let key = KeyNames.canonical(rawKey), KeyCodes.modifiers[key] != nil else {
            Self.log.info("Ignoring non-modifier hold \(rawKey, privacy: .public)")
            return
        }
        if !heldModifiers.contains(key) { heldModifiers.append(key) }
    }

    private func press(key: String?, character: String?, modifiers: [String]) async {
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        resetClickChain()
        var keys = heldModifiers
        for modifier in modifiers {
            if let canonical = KeyNames.canonical(modifier), KeyCodes.modifiers[canonical] != nil, !keys.contains(canonical) {
                keys.append(canonical)
            }
        }
        if let key, let canonical = KeyNames.canonical(key) {
            keys.append(canonical)
        } else if let character, let canonical = KeyNames.canonical(character) {
            keys.append(canonical)
        } else if let character {
            if keys.isEmpty { await type(character) }
            return
        } else {
            return
        }
        await pressChord(keys)
    }

    private func hotkey(_ keys: [String]) async {
        guard !Task.isCancelled, !takeover.userIsInControl else { return }
        resetClickChain()
        await pressChord(heldModifiers + keys)
    }

    private func pressChord(_ keys: [String]) async {
        guard !keys.isEmpty, !takeover.userIsInControl else { return }
        do {
            let result = try await keyboard.perform(.pressKeys(keys), geometry: geometry())
            Self.log.info("Pressed keys: \(result, privacy: .public)")
        } catch {
            Self.log.error("Key press failed: \(error.localizedDescription, privacy: .public)")
        }
    }

    private func type(_ text: String) async {
        guard !text.isEmpty, !Task.isCancelled, !takeover.userIsInControl else { return }
        resetClickChain()
        guard NSWorkspace.shared.frontmostApplication?.processIdentifier != getpid() else {
            Self.log.info("Skipped typing while OpenDive is frontmost")
            return
        }
        do {
            let result = try await keyboard.perform(.typeText(text), geometry: geometry())
            Self.log.info("Typed \(text.count) characters: \(result, privacy: .public)")
        } catch {
            Self.log.error("Typing failed: \(error.localizedDescription, privacy: .public)")
        }
    }

    // MARK: - Events

    private var modifierFlags: CGEventFlags {
        heldModifiers.reduce(into: CGEventFlags()) { flags, key in
            if let modifier = KeyCodes.modifiers[key] { flags.insert(modifier.flag) }
        }
    }

    private func resetClickChain() {
        clickChain = 0
        lastClick = nil
    }

    private func mouseTypes(for button: LiveCommandButton) -> (down: CGEventType, up: CGEventType, dragged: CGEventType, cgButton: CGMouseButton) {
        switch button {
        case .left:
            return (.leftMouseDown, .leftMouseUp, .leftMouseDragged, .left)
        case .right:
            return (.rightMouseDown, .rightMouseUp, .rightMouseDragged, .right)
        case .middle, .other:
            return (.otherMouseDown, .otherMouseUp, .otherMouseDragged, .center)
        }
    }

    private func mouseEvent(
        _ type: CGEventType,
        at point: CGPoint,
        button: CGMouseButton,
        flags: CGEventFlags,
        clickState: Int
    ) -> CGEvent? {
        guard let event = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: button) else {
            return nil
        }
        event.flags = flags
        if clickState > 0 {
            event.setIntegerValueField(.mouseEventClickState, value: Int64(clickState))
        }
        return event
    }

    private func post(_ event: CGEvent?) {
        guard let event else { return }
        PreparedInput(event).post()
    }
}
