import Foundation

public struct UtteranceTranscript: Sendable {
    public private(set) var text = ""
    private var finalThrough: TimeInterval?

    public init() {}

    public mutating func update(_ value: String?, isFinal: Bool, failed: Bool, through time: TimeInterval?) {
        finalThrough = nil
        guard !failed, let value, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        text = value
        if isFinal { finalThrough = time }
    }

    // Recognition may finish before the user adds a correction to the same utterance.
    public func isFinal(at speechEnd: TimeInterval) -> Bool {
        guard let finalThrough else { return false }
        return finalThrough >= speechEnd
    }
}
