import Foundation
import FoundationModels
import Observation
import OpenDiveCore
import OpenDiveResponses

public enum WorkspaceMode: Sendable { case offline, onDevice, openAI }

struct Writer: Sendable {
    let mode: WorkspaceMode
    let make: @Sendable (String) throws -> any DraftModel

    static let offline = Writer(mode: .offline) { _ in TextTools() }
}

@MainActor
@Observable
public final class Workspace {
    public private(set) var drafts: [WorkspaceDraft]
    public private(set) var selected: WorkspaceDraft
    public var mode: WorkspaceMode { writer.mode }
    public var onDeviceAvailable: Bool { SystemLanguageModel.default.isAvailable }
    private var writer: Writer = .offline

    public init() {
        let first = WorkspaceDraft(writer: .offline)
        drafts = [first]
        selected = first
    }

    isolated deinit {
        for draft in drafts { draft.end() }
    }

    public func add() {
        let draft = WorkspaceDraft(writer: writer, number: drafts.count + 1)
        drafts.append(draft)
        selected = draft
    }

    public func select(_ id: UUID) {
        if let draft = drafts.first(where: { $0.id == id }) { selected = draft }
    }

    public func endSession() {
        for draft in drafts { draft.end() }
        writer = .offline
        let first = WorkspaceDraft(writer: writer)
        drafts = [first]
        selected = first
    }

    public func useOffline() { configure(.offline) }

    @discardableResult
    public func useOnDevice() -> Bool {
        guard onDeviceAvailable else { return false }
        configure(Writer(mode: .onDevice) { _ in DeviceWriter() })
        return true
    }

    /// The caller obtains session consent for the destination, model, prior hosted
    /// instruction on this task, retention uncertainty and charges before enabling.
    public func enableOpenAI(endpoint: URL, model: String) throws {
        _ = try ResponsesModel(endpoint: endpoint, model: model, approvedInstructions: [])
        configure(Writer(mode: .openAI) { input in
            try ResponsesModel(endpoint: endpoint, model: model, approvedInstructions: [input])
        })
    }

    func configure(_ writer: Writer) {
        self.writer = writer
        for draft in drafts { draft.configure(writer) }
    }
}

/// A task owns its destination, composer and generation independently of selection.
@MainActor
@Observable
public final class WorkspaceDraft: Identifiable {
    public let id = UUID()
    public var composer = ""
    public private(set) var instruction = ""
    public private(set) var text = ""
    public private(set) var phase: DraftPhase = .ready
    public private(set) var errorMessage: String?

    private let number: Int
    private var name = "New draft"
    public var title: String { String("\(number) · \(name)".prefix(44)) }

    public var canSubmit: Bool {
        [.ready, .running, .paused, .completed, .failed].contains(phase)
            && !composer.allSatisfy(\.isWhitespace)
    }

    private var writer: Writer
    private var pending: (writer: Writer, input: String)?
    private var activeMode: WorkspaceMode?
    private var previousHostedInstruction: String?
    private var beforeTakeover: DraftPhase?
    private var generation: UUID?
    private var received = false
    @ObservationIgnored private(set) var work: Task<Void, Never>?
    @ObservationIgnored private(set) var waiter: CheckedContinuation<Void, Never>?

    fileprivate init(writer: Writer, number: Int = 1) {
        self.writer = writer
        self.number = number
    }

    private static func initialName(_ input: String) -> String {
        var body = input.drop(while: \.isWhitespace)
        if let colon = body.prefix(44).firstIndex(where: { ":：".contains($0) }) {
            let command = body[..<colon].trimmingCharacters(in: .whitespaces).lowercased()
            if ["write", "写", "写入"].contains(command) {
                body = body[body.index(after: colon)...].drop(while: \.isWhitespace)
            }
        }
        let line = body.prefix(44).prefix { !$0.isNewline }.trimmingCharacters(in: .whitespaces)
        return line.isEmpty ? "New draft" : line
    }

    fileprivate func configure(_ writer: Writer) {
        if activeMode == .openAI || pending?.writer.mode == .openAI { stop() }
        previousHostedInstruction = nil
        self.writer = writer
    }

    public func submit() {
        guard canSubmit else { return }
        var input = composer
        if writer.mode == .openAI {
            if let previousHostedInstruction {
                input = "Previous instruction:\n\(previousHostedInstruction)\n\nLatest instruction:\n\(composer)"
            }
            guard input.utf8.count <= 4096 else {
                errorMessage = "The request is too long. Shorten it or start a new draft."
                return
            }
        }
        invalidate()
        errorMessage = nil
        if instruction.isEmpty { name = Self.initialName(composer) }
        instruction = composer
        composer = ""
        if phase == .paused {
            pending = (writer, input)
        } else {
            run(writer, input: input)
        }
    }

    public func pause() {
        if phase == .running { phase = .paused }
    }

    public func resume() {
        guard phase == .paused else { return }
        if let pending {
            self.pending = nil
            run(pending.writer, input: pending.input)
        } else {
            phase = .running
            releaseWaiter()
        }
    }

    public func takeOver() {
        guard [.running, .paused, .completed, .failed].contains(phase) else { return }
        beforeTakeover = phase
        phase = .takenOver
    }

    public func edit(_ text: String) {
        guard phase == .takenOver, self.text != text else { return }
        invalidate()
        beforeTakeover = .needsInput
        errorMessage = nil
        self.text = text
    }

    public func handBack() {
        guard phase == .takenOver, let beforeTakeover else { return }
        phase = beforeTakeover
        self.beforeTakeover = nil
        if phase == .running { releaseWaiter() }
    }

    public func stop() {
        guard [.running, .paused, .takenOver, .needsInput].contains(phase) else { return }
        invalidate()
        beforeTakeover = nil
        phase = .stopped
    }

    fileprivate func end() {
        invalidate()
        writer = .offline
        previousHostedInstruction = nil
        errorMessage = nil
        composer = ""
        instruction = ""
        name = "New draft"
        text = ""
        phase = .ended
    }

    private func invalidate() {
        generation = nil
        work?.cancel()
        work = nil
        activeMode = nil
        pending = nil
        releaseWaiter()
    }

    private func releaseWaiter() {
        waiter?.resume()
        waiter = nil
    }

    // Pausing the consumer preserves a single in-flight request. The provider
    // may still be generating. Stop and revocation cancel the producer as well.
    private func waitIfPaused(_ id: UUID) async {
        while generation == id && (phase == .paused || phase == .takenOver) {
            await withCheckedContinuation { waiter = $0 }
        }
    }

    private func run(_ writer: Writer, input: String) {
        let hosted = writer.mode == .openAI
        let model: any DraftModel
        do {
            model = try writer.make(input)
        } catch {
            phase = .failed
            errorMessage = "Check the selected model and gateway."
            return
        }

        previousHostedInstruction = hosted ? instruction : nil
        let request = DraftRequest(instruction: input, draft: hosted ? "" : text)
        let id = UUID()
        generation = id
        received = false
        phase = .running
        activeMode = writer.mode
        work = Task.detached { [weak self] in
            do {
                try Task.checkCancellation()
                try await model.generate(request) { [weak self] chunk in
                    await self?.receive(chunk, id: id)
                }
                await self?.finish(id, success: true)
            } catch {
                await self?.finish(id, success: false)
            }
        }
    }

    private func receive(_ chunk: String, id: UUID) async {
        await waitIfPaused(id)
        guard generation == id, phase == .running, !chunk.isEmpty else { return }
        if !received { text = "" }
        received = true
        text.append(chunk)
    }

    private func finish(_ id: UUID, success: Bool) async {
        await waitIfPaused(id)
        guard generation == id, phase == .running else { return }
        if success && received {
            phase = .completed
        } else {
            phase = .failed
            switch activeMode {
            case .offline: errorMessage = "Add some text before using this command."
            case .onDevice: errorMessage = "On-device writing failed. Check model availability and language."
            case .openAI, nil: errorMessage = "No complete response. Check your gateway or start a new draft."
            }
        }
        generation = nil
        activeMode = nil
        work = nil
    }
}
