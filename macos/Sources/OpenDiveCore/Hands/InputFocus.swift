/// A lost target can leave an action partially applied. Stop the turn instead of retrying it.
package struct InputFocusChanged: Error {
    package init() {}
}

/// The original foreground application and, for an action that commits input, its target.
/// Keep a local copy for every action so a later observation cannot retarget it mid-input.
@MainActor
package struct InputFocus<Element: Equatable> {
    private let foreground: () -> Int32?
    private let process: Int32
    private let target: (() -> Element?)?
    private let original: Element?

    package init(foreground: @escaping () -> Int32?, target: (() -> Element?)? = nil) throws {
        guard let process = foreground(), process > 0 else { throw InputFocusChanged() }
        self.foreground = foreground
        self.process = process
        self.target = target
        if let target {
            guard let element = target(), foreground() == process else { throw InputFocusChanged() }
            original = element
        } else {
            original = nil
        }
    }

    /// Whether this focus also watches a target element, not just the foreground app.
    package var tracksTarget: Bool { target != nil }

    /// Pointer animation and ongoing scrolling must not block on Accessibility calls.
    package func requireForeground() throws {
        guard foreground() == process else { throw InputFocusChanged() }
    }

    @discardableResult
    package func requireTarget() throws -> Element {
        try Task.checkCancellation()
        try requireForeground()
        guard let original, target?() == original else { throw InputFocusChanged() }
        // Even a bounded Accessibility query may finish after a different app has taken focus.
        try requireForeground()
        try Task.checkCancellation()
        return original
    }
}
