import Foundation
import Observation
import OpenDiveCore
import OpenDiveSpeech
import OpenDiveWorkspace

@MainActor
@Observable
final class Panel {
    let workspace = Workspace()
    let voice = VoiceInput()
    var draft: WorkspaceDraft { workspace.selected }
    var language = VoiceInput.Language.english
    var pinned = true
    var compact = false
    var showingConnection = false
    var confirmingEnd = false

    var hasContent: Bool {
        workspace.drafts.contains { !$0.text.isEmpty || !$0.composer.isEmpty || $0.canStop }
    }

    func select(_ id: UUID) {
        voice.cancel()
        workspace.select(id)
    }

    func add() {
        voice.cancel()
        workspace.add()
    }

    func submit() {
        guard !voice.isActive, draft.canSubmit else { return }
        draft.submit()
    }

    func stop() {
        voice.cancel()
        draft.stop()
    }

    func takeOver() {
        voice.cancel()
        compact = false
        draft.takeOver()
    }

    func end() {
        voice.cancel()
        showingConnection = false
        confirmingEnd = false
        workspace.endSession()
    }

    func dictate() {
        guard draft.canCompose else { return }
        let target = draft.id
        voice.start(language: language) { [weak self] result in
            self?.receive(result, for: target)
        }
    }

    func receive(_ result: VoiceInput.Result, for target: UUID) {
        guard draft.id == target else { return }
        switch result {
        case .stop: stop()
        case .pause: draft.pause()
        case .text(let text):
            guard draft.canCompose else { return }
            if let last = draft.composer.last, !last.isWhitespace { draft.composer.append(" ") }
            draft.composer.append(text)
        }
    }

    func connect(address: String, model: String, approved: Bool) -> Bool {
        guard approved, let url = URL(string: address, encodingInvalidCharacters: false) else { return false }
        do {
            try workspace.enableOpenAI(endpoint: url, model: model)
            return true
        } catch {
            return false
        }
    }
}

extension WorkspaceDraft {
    var exportData: Data? {
        guard !text.isEmpty, phase != .running, phase != .ended else { return nil }
        return Data(text.utf8)
    }

    var canCompose: Bool {
        switch phase {
        case .ready, .running, .paused, .completed, .failed: true
        case .takenOver, .needsInput, .stopped, .ended: false
        }
    }

    var canStop: Bool {
        switch phase {
        case .running, .paused, .takenOver, .needsInput: true
        default: false
        }
    }
}

extension DraftPhase {
    var label: String {
        switch self {
        case .ready: "Ready"
        case .running: "Writing"
        case .paused: "Paused"
        case .takenOver: "Editing"
        case .needsInput: "Edits protected"
        case .completed: "Done"
        case .stopped: "Stopped"
        case .failed: "Couldn’t finish"
        case .ended: "Ended"
        }
    }
}
