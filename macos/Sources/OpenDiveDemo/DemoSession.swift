import Observation
import OpenDiveCore

@MainActor
@Observable
final class DemoSession {
    let harness: DraftHarness
    private(set) var state = DraftSnapshot()
    var edits = ""

    init(model: any DraftModel = ScriptedWriter()) {
        harness = DraftHarness(model: model)
    }

    // Stop can reach the core before a new takeover has reached the editor.
    var editorText: String? { state.phase == .takenOver ? edits : nil }

    func observe() async {
        for await update in await harness.updates() {
            guard !Task.isCancelled else { break }
            if update.phase == .takenOver && state.phase != .takenOver {
                edits = update.draft
            }
            if update.phase == .ended { edits = "" }
            state = update
        }
    }

    func reset() async -> DemoSession {
        await harness.endSession()
        return DemoSession()
    }
}

extension DraftHarness {
    /// Commit only a displayed editor buffer, including when the user presses Stop.
    func finishEditing(_ text: String?, stopping: Bool) {
        if let text, snapshot.phase == .takenOver {
            if text != snapshot.draft {
                manualEdit(text)
            } else if !stopping {
                releaseControl()
            }
        }
        if stopping { stop() }
    }
}
