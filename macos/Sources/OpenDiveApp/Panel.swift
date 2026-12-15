import Foundation
import Observation
import OpenDiveContext
import OpenDiveCore
import OpenDiveDelivery
import OpenDiveSpeech
import OpenDiveWorkspace

@MainActor
@Observable
final class Panel {
    let workspace = Workspace()
    let voice = VoiceInput()
    let window: WindowContext
    private let delivery: TextEditDelivery
    private var deliveryDraftID: UUID?
    private(set) var showingReader = false
    private(set) var review: TextEditDelivery.Review?
    var draft: WorkspaceDraft { workspace.selected }
    var language = VoiceInput.Language.english
    var pinned = true
    var compact = false
    var showingConnection = false
    var confirmingEnd = false

    init(window: WindowContext = WindowContext(), delivery: TextEditDelivery = TextEditDelivery()) {
        self.window = window
        self.delivery = delivery
    }

    var hasContent: Bool {
        workspace.drafts.contains { !$0.text.isEmpty || !$0.composer.isEmpty || $0.canStop }
    }

    func showReader() {
        guard !showingReader, review == nil else { return }
        voice.cancel()
        showingReader = true
    }

    func chooseWindow() {
        guard showingReader, !window.isActive else { return }
        window.choose()
    }

    func closeReader() {
        window.stop()
        showingReader = false
    }

    private var stableDraft: Bool {
        [.completed, .stopped, .needsInput].contains(draft.phase)
    }

    var canReview: Bool {
        !showingReader && stableDraft && delivery.canOpen(draftID: draft.id, text: draft.text)
    }

    func prepareReview() {
        guard canReview else { return }
        voice.cancel()
        review = delivery.prepare(draftID: draft.id, text: draft.text)
    }

    func cancelReview() {
        guard review != nil else { return }
        review = nil
        delivery.cancel()
    }

    func confirmReview(_ item: TextEditDelivery.Review) {
        guard item.id == review?.id else { return }
        guard stableDraft else { return cancelReview() }
        review = nil
        deliveryDraftID = item.draftID
        delivery.confirm(item, draftID: draft.id, text: draft.text)
    }

    var deliveryMessage: String? {
        guard draft.id == deliveryDraftID else { return nil }
        switch delivery.phase {
        case .opening: return "Requesting a new TextEdit document…"
        case .unverified: return "Check TextEdit. OpenDive couldn’t verify the document."
        case .failed(let message): return message
        case .idle, .reviewing: return nil
        }
    }

    private func clearTools() {
        voice.cancel()
        closeReader()
        review = nil
        delivery.cancel()
    }

    func select(_ id: UUID) {
        clearTools()
        workspace.select(id)
    }

    func add() {
        clearTools()
        workspace.add()
    }

    func submit() {
        guard !voice.isActive, !showingReader, review == nil, draft.canSubmit else { return }
        draft.submit()
    }

    func stop() {
        clearTools()
        showingConnection = false
        draft.stop()
    }

    func takeOver() {
        clearTools()
        compact = false
        draft.takeOver()
    }

    func end() {
        clearTools()
        showingConnection = false
        confirmingEnd = false
        deliveryDraftID = nil
        delivery.endSession()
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
