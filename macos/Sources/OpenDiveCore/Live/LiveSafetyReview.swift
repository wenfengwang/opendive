import Foundation

/// What the user sees when the service's safety review finishes a check on a proposed action.
public enum LiveSafetyReview {
    /// The notice for a finished check, or nil when the action was allowed.
    public static func notice(outcome: String?, explanation: String?) -> String? {
        switch outcome {
        case "allowed":
            return nil
        case "blocked":
            guard let detail = detail(explanation) else { return "Blocked by the safety review." }
            return "Blocked: " + detail
        case "cancelled":
            return "The safety review cancelled the action."
        case "unavailable":
            return "The safety review was unavailable, so the action did not run."
        default:
            return "Safety review: \(outcome ?? "unknown")."
        }
    }

    private static func detail(_ explanation: String?) -> String? {
        guard let text = explanation?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
        var parts: [String] = []
        for line in text.split(whereSeparator: \.isNewline) {
            let line = line.trimmingCharacters(in: .whitespaces)
            if let range = line.range(of: ":"), ["action", "reason"].contains(line[..<range.lowerBound].lowercased()) {
                parts.append(line[range.upperBound...].trimmingCharacters(in: .whitespaces))
            } else {
                parts.append(line)
            }
        }
        return parts.filter { !$0.isEmpty }.joined(separator: " ")
    }
}
