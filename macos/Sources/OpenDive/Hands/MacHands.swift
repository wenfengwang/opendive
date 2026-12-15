import AppKit
import ApplicationServices
import CoreGraphics
import OpenDiveCore
import os

/// Why OpenDive's hands could not act. The description is written for the model; the engine
/// also uses the case to tell the user what to fix.
enum HandsError: LocalizedError, Equatable {
    case accessibilityPermissionMissing

    var errorDescription: String? {
        switch self {
        case .accessibilityPermissionMissing:
            return "not allowed: OpenDive needs the Accessibility permission to use the mouse and keyboard. "
                + "Ask the user to turn on OpenDive in System Settings > Privacy & Security > Accessibility."
        }
    }
}

/// OpenDive's hands on the Mac: mouse, keyboard, apps, web addresses and on-screen marks.
///
/// Events are posted at the HID level from a private event source stamped with
/// `SyntheticInput.sourceUserData`, so the takeover monitor can tell them from the user's.
/// Between every step it checks for cancellation and for the user taking over, and anything
/// it is holding (a mouse button, a modifier) is released before it returns.
@MainActor
final class MacHands: ComputerHands {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "hands")
    static let pressGap: Duration = .milliseconds(12)
    static let doubleClickGap: Duration = .milliseconds(70)
    static let dragSettle: Duration = .milliseconds(60)
    static let keyGap: Duration = .milliseconds(8)
    static let typingGap: Duration = .milliseconds(6)

    private let takeover: any TakeoverState
    private let marks: MarkOverlay
    private let observedFocus: () -> Focus?
    private let apps = InstalledApps()
    private let source: CGEventSource?

    init(takeover: any TakeoverState, marks: MarkOverlay, observedFocus: @escaping () -> Focus?) {
        self.takeover = takeover
        self.marks = marks
        self.observedFocus = observedFocus
        let source = CGEventSource(stateID: .privateState)
        source?.userData = SyntheticInput.sourceUserData
        // By default the system ignores the user's own input for a moment after a synthetic
        // event. The user must always be able to grab the mouse, so turn that off.
        source?.localEventsSuppressionInterval = 0
        source?.setLocalEventsFilterDuringSuppressionState(
            [.permitLocalMouseEvents, .permitLocalKeyboardEvents, .permitSystemDefinedEvents],
            state: .eventSuppressionStateSuppressionInterval)
        self.source = source
        // The first scan of the application folders takes a few hundred ms; do it before it is needed.
        Task { [apps] in _ = await apps.candidates(refresh: false) }
    }

    /// Whether macOS lets OpenDive post mouse and keyboard events.
    static var hasAccessibilityPermission: Bool { AXIsProcessTrusted() }

    func perform(_ action: ComputerAction, geometry: FrameGeometry?) async throws -> String {
        try Task.checkCancellation()
        let kind = Self.kind(of: action)
        let started = ContinuousClock.now

        if Self.usesHands(action) {
            guard Self.hasAccessibilityPermission else {
                Self.log.error("\(kind, privacy: .public): Accessibility permission is missing")
                throw HandsError.accessibilityPermissionMissing
            }
            if takeover.userIsInControl {
                Self.log.info("\(kind, privacy: .public): paused, the user is in control")
                return SyntheticInput.pausedResult
            }
        }

        do {
            let result = try await act(action, geometry: geometry)
            Self.log.info("\(kind, privacy: .public) done in \(Self.milliseconds(since: started), privacy: .public) ms")
            return result
        } catch is InputFocusChanged {
            Self.log.info("\(kind, privacy: .public): paused, the input target changed")
            return "paused: the input target changed or became unavailable"
        } catch is TakenOver {
            Self.log.info("\(kind, privacy: .public): stopped, the user took over")
            return SyntheticInput.pausedResult
        } catch let error as CancellationError {
            Self.log.info("\(kind, privacy: .public): cancelled")
            throw error
        } catch {
            Self.log.error("\(kind, privacy: .public) failed: \(error.localizedDescription, privacy: .private)")
            throw error
        }
    }

    private func act(_ action: ComputerAction, geometry: FrameGeometry?) async throws -> String {
        switch action {
        case let .click(x, y, button, count):
            let point = try screenPoint(x, y, geometry, tool: Self.toolName(button: button, count: count))
            try await click(at: point, button: button, count: count)
            switch (button, count) {
            case (.right, _): return "right-clicked"
            case (_, 2...): return "double-clicked"
            default: return "clicked"
            }

        case let .move(x, y):
            try await movePointer(to: try screenPoint(x, y, geometry, tool: "move_pointer"),
                                  focus: try Focus(foreground: Self.foreground))
            return "moved the pointer"

        case let .drag(fromX, fromY, toX, toY):
            let from = try screenPoint(fromX, fromY, geometry, tool: "drag")
            let to = try screenPoint(toX, toY, geometry, tool: "drag")
            try await drag(from: from, to: to)
            return "dragged"

        case let .scroll(x, y, dx, dy):
            try await scroll(at: try screenPoint(x, y, geometry, tool: "scroll"), dx: dx, dy: dy)
            return "scrolled"

        case .typeText(let text):
            try await type(text)
            return "typed \(text.count) characters"

        case .pressKeys(let keys):
            try await press(keys)
            return "pressed \(keys.joined(separator: "+"))"

        case .openApp(let name):
            return try await openApp(named: name)

        case .openURL(let url):
            try await open(url)
            return "opened \(url.host ?? "the page") in the browser"

        case let .point(x, y, label):
            guard let geometry else { throw Self.noScreen("point_at") }
            marks.point(at: geometry.screenPoint(gridX: x, gridY: y), label: label)
            return "pointed"

        case let .circle(x, y, width, height, label):
            guard let geometry else { throw Self.noScreen("circle") }
            marks.circle(
                center: geometry.screenPoint(gridX: x, gridY: y),
                size: geometry.screenSize(gridWidth: width, gridHeight: height),
                label: label)
            return "circled"

        case .clearMarks:
            marks.clear()
            return "cleared the marks"

        case .wait(let milliseconds):
            try await Task.sleep(for: .milliseconds(milliseconds))
            return "waited \(milliseconds) ms"
        }
    }

    // MARK: Mouse

    private func click(at point: CGPoint, button: MouseButton, count: Int) async throws {
        let focus = try Self.pointerFocus(at: point)
        try await movePointer(to: point, focus: focus)
        let (down, up, cgButton): (CGEventType, CGEventType, CGMouseButton) = button == .right
            ? (.rightMouseDown, .rightMouseUp, .right)
            : (.leftMouseDown, .leftMouseUp, .left)
        var isDown = false
        defer { if isDown { postMouse(up, at: point, button: cgButton, clickState: 1) } }

        for click in 1...max(1, count) {
            if click > 1 { try await pause(Self.doubleClickGap) }
            try checkTarget(focus)
            postMouse(down, at: point, button: cgButton, clickState: click)
            isDown = true
            try await Task.sleep(for: Self.pressGap)
            postMouse(up, at: point, button: cgButton, clickState: click)
            isDown = false
        }
    }

    private func drag(from: CGPoint, to: CGPoint) async throws {
        let focus = try Self.pointerFocus(at: from)
        try await movePointer(to: from, focus: focus)
        var position = from
        try checkTarget(focus)
        postMouse(.leftMouseDown, at: from, button: .left, clickState: 1)
        defer { postMouse(.leftMouseUp, at: position, button: .left, clickState: 1) }
        try await pause(Self.dragSettle)
        for point in PointerPath.points(from: from, to: to) {
            try checkpoint(focus)
            postMouse(.leftMouseDragged, at: point, button: .left, clickState: 1)
            position = point
            try await Task.sleep(for: .seconds(PointerPath.stepInterval))
        }
        try await pause(Self.dragSettle)
    }

    private func scroll(at point: CGPoint, dx: Double, dy: Double) async throws {
        let focus = try Self.pointerFocus(at: point)
        try await movePointer(to: point, focus: focus)
        // Scrolling itself changes the element under the pointer.
        try checkTarget(focus)
        for step in ScrollPlan.steps(dx: dx, dy: dy) {
            try checkpoint(focus)
            if let event = CGEvent(
                scrollWheelEvent2Source: source, units: .line, wheelCount: 2,
                wheel1: step.vertical, wheel2: step.horizontal, wheel3: 0)
            {
                event.location = point
                post(event)
            }
            try await Task.sleep(for: .seconds(ScrollPlan.stepInterval))
        }
    }

    /// An eased move from wherever the pointer is now, so the user can follow it.
    private func movePointer(to target: CGPoint, focus: Focus) async throws {
        let start = CGEvent(source: nil)?.location ?? target
        for point in PointerPath.points(from: start, to: target) {
            try checkpoint(focus)
            postMouse(.mouseMoved, at: point, button: .left, clickState: 0)
            try await Task.sleep(for: .seconds(PointerPath.stepInterval))
        }
        try checkpoint(focus)
    }

    private func postMouse(_ type: CGEventType, at point: CGPoint, button: CGMouseButton, clickState: Int) {
        guard let event = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: button)
        else { return }
        event.flags = []
        if clickState > 0 { event.setIntegerValueField(.mouseEventClickState, value: Int64(clickState)) }
        post(event)
    }

    // MARK: Keyboard

    private func type(_ text: String) async throws {
        let focus = try keyboardFocus(for: .typeText(text))
        let chunks = TypingPlan.chunks(text)
        try await KeyboardLayout.withPlainTyping {
            for chunk in chunks {
                switch chunk {
                case .text(let run):
                    try checkTarget(focus)
                    postUnicode(run)
                case .key(let name):
                    try await post(try KeyChord([name]), focus: focus)
                }
                try await Task.sleep(for: Self.typingGap)
            }
        }
    }

    private func postUnicode(_ text: String) {
        let units = Array(text.utf16)
        for isDown in [true, false] {
            guard let event = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: isDown) else { continue }
            event.flags = []
            units.withUnsafeBufferPointer { event.keyboardSetUnicodeString(stringLength: $0.count, unicodeString: $0.baseAddress) }
            post(event)
        }
    }

    private func press(_ keys: [String]) async throws {
        let focus = try keyboardFocus(for: .pressKeys(keys))
        let chord = try KeyChord(keys, characterKeyCodes: KeyboardLayout.characterKeyCodes())
        // Input methods ignore shortcuts with cmd or ctrl, so only plain keys need a plain layout.
        let isShortcut = keys.contains { $0 == "cmd" || $0 == "ctrl" }
        if isShortcut {
            try await post(chord, focus: focus)
        } else {
            try await KeyboardLayout.withPlainTyping { try await post(chord, focus: focus) }
        }
    }

    /// Posts a chord; if interrupted half-way, releases whatever is still held.
    private func post(_ chord: KeyChord, focus: Focus) async throws {
        var posted = 0
        defer {
            for stroke in chord.releaseStrokes(afterPosting: posted) { postKey(stroke) }
        }
        for stroke in chord.strokes {
            // The key itself may change focus. Always let releases through.
            if stroke.isDown { try checkTarget(focus) }
            else { try checkpoint() }
            postKey(stroke)
            posted += 1
            try await Task.sleep(for: Self.keyGap)
        }
    }

    private func postKey(_ stroke: KeyChord.Stroke) {
        guard let event = CGEvent(keyboardEventSource: source, virtualKey: stroke.keyCode, keyDown: stroke.isDown) else { return }
        event.flags = stroke.flags
        post(event)
    }

    private func post(_ event: CGEvent) {
        event.setIntegerValueField(.eventSourceUserData, value: SyntheticInput.sourceUserData)
        event.post(tap: .cghidEventTap)
    }

    // MARK: Apps and web

    private func openApp(named name: String) async throws -> String {
        var candidates = await apps.candidates(refresh: false)
        var match = AppNameMatcher.bestMatch(for: name, in: candidates)
        if match == nil {
            // Maybe it was installed a moment ago.
            candidates = await apps.candidates(refresh: true)
            match = AppNameMatcher.bestMatch(for: name, in: candidates)
        }
        guard let match else {
            throw ToolError("open_app: no app called \"\(name)\" is installed; check the name as shown in Finder or the Dock")
        }
        try checkpoint()
        let url = URL(fileURLWithPath: match.path)
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        do {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                NSWorkspace.shared.openApplication(at: url, configuration: configuration) { _, error in
                    if let error { continuation.resume(throwing: error) } else { continuation.resume() }
                }
            }
        } catch {
            throw ToolError("open_app: \(match.names.first ?? name) could not be opened (\(error.localizedDescription))")
        }
        return "opened \(match.names.first ?? name)"
    }

    private func open(_ url: URL) async throws {
        try checkpoint()
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        do {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                NSWorkspace.shared.open(url, configuration: configuration) { _, error in
                    if let error { continuation.resume(throwing: error) } else { continuation.resume() }
                }
            }
        } catch {
            throw ToolError("open_url: the address could not be opened (\(error.localizedDescription))")
        }
    }

    // MARK: Input focus

    struct Element: Equatable {
        let raw: AXUIElement

        static func == (lhs: Element, rhs: Element) -> Bool {
            CFEqual(lhs.raw, rhs.raw)
        }
    }

    typealias Focus = InputFocus<Element>

    private static func foreground() -> Int32? {
        NSWorkspace.shared.frontmostApplication?.processIdentifier
    }

    private static func pointerFocus(at point: CGPoint) throws -> Focus {
        try Focus(foreground: foreground) {
            guard !ActionTarget.hitsOpenDive(point), let hit = ActionTarget.hit(at: point) else { return nil }
            return Element(raw: hit)
        }
    }

    static func observeKeyboardFocus() -> Focus? {
        try? Focus(foreground: foreground) {
            ActionTarget.focusedElement().map(Element.init)
        }
    }

    private func keyboardFocus(for action: ComputerAction) throws -> Focus {
        // Retain this observation through layout switching, modifier keys and text chunks.
        guard let focus = observedFocus(),
              ActionTarget.allowsKeyboard(action, on: try focus.requireTarget().raw) else { throw InputFocusChanged() }
        return focus
    }

    // MARK: Steps

    private struct TakenOver: Error {}

    /// Stops the action when its task is cancelled or the user grabs the mouse or keyboard.
    private func checkpoint(_ focus: Focus? = nil) throws {
        try Task.checkCancellation()
        if takeover.userIsInControl { throw TakenOver() }
        try focus?.requireForeground()
    }

    private func checkTarget(_ focus: Focus) throws {
        try checkpoint()
        try focus.requireTarget()
        // Cancellation or takeover can arrive during a synchronous Accessibility lookup.
        try checkpoint()
    }

    private func pause(_ duration: Duration) async throws {
        try checkpoint()
        try await Task.sleep(for: duration)
        try checkpoint()
    }

    /// The screen point under a grid position, if that point is still on a connected display.
    private func screenPoint(_ x: Double, _ y: Double, _ geometry: FrameGeometry?, tool: String) throws -> CGPoint {
        guard let geometry else { throw Self.noScreen(tool) }
        let point = geometry.screenPoint(gridX: x, gridY: y)
        var count: UInt32 = 0
        guard CGGetDisplaysWithPoint(point, 0, nil, &count) == .success, count > 0 else {
            throw ToolError("\(tool): the screen layout changed; look at the newest screen image and try again")
        }
        return point
    }

    private static func noScreen(_ tool: String) -> ToolError {
        ToolError("\(tool): there is no screen image yet; wait for one and try again")
    }

    private static func usesHands(_ action: ComputerAction) -> Bool {
        switch action {
        case .point, .circle, .clearMarks, .wait: return false
        default: return true
        }
    }

    private static func toolName(button: MouseButton, count: Int) -> String {
        button == .right ? "right_click" : count > 1 ? "double_click" : "click"
    }

    /// The action's name for logs; never includes text, names or labels.
    private static func kind(of action: ComputerAction) -> String {
        switch action {
        case let .click(_, _, button, count): return toolName(button: button, count: count)
        case .move: return "move_pointer"
        case .drag: return "drag"
        case .scroll: return "scroll"
        case .typeText: return "type_text"
        case .pressKeys: return "press_keys"
        case .openApp: return "open_app"
        case .openURL: return "open_url"
        case .point: return "point_at"
        case .circle: return "circle"
        case .clearMarks: return "clear_marks"
        case .wait: return "wait"
        }
    }

    private static func milliseconds(since start: ContinuousClock.Instant) -> Int {
        let elapsed = ContinuousClock.now - start
        return Int(elapsed.components.seconds * 1000 + elapsed.components.attoseconds / 1_000_000_000_000_000)
    }
}
