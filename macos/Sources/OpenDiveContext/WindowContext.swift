import Foundation
import Observation

enum WindowEvent: Sendable {
    case selected, text(String), cancelled, failed
}

@MainActor
protocol WindowSource: AnyObject {
    func choose(_ notify: @escaping @MainActor @Sendable (WindowEvent) -> Void)
    func stop()
}

/// A local, read-only preview. Each new selection invalidates the previous reader.
@MainActor
@Observable
public final class WindowContext {
    public enum Phase: Equatable, Sendable {
        case idle, choosing, observing, failed(String)
    }

    public private(set) var phase: Phase = .idle
    public private(set) var text = ""
    public var isActive: Bool { phase == .choosing || phase == .observing }

    private let makeSource: () -> any WindowSource
    private var source: (any WindowSource)?
    private var scope: UUID?

    public convenience init() { self.init(makeSource: { WindowReader() }) }

    init(makeSource: @escaping () -> any WindowSource) { self.makeSource = makeSource }

    isolated deinit { source?.stop() }

    /// Call only from the user's Choose Window action.
    public func choose() {
        guard phase != .choosing else { return }
        stop()
        let id = UUID()
        scope = id
        phase = .choosing
        let reader = makeSource()
        source = reader
        reader.choose { [weak self] event in
            guard let self, self.scope == id else { return }
            switch event {
            case .selected where self.phase == .choosing:
                self.phase = .observing
            case .text(let value):
                if self.phase == .observing { self.text = value }
            case .cancelled:
                self.stop()
            case .selected, .failed:
                self.stop()
                self.phase = .failed("Window preview ended. Choose a single window to try again.")
            }
        }
    }

    public func stop() {
        scope = nil
        text = ""
        phase = .idle
        source?.stop()
        source = nil
    }

    public func matchingLines(_ query: String) -> [String] {
        let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return text.split(whereSeparator: \.isNewline)
            .filter { term.isEmpty || $0.localizedCaseInsensitiveContains(term) }
            .map(String.init)
    }
}
