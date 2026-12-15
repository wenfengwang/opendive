import Foundation

/// An installed or running app, with every name it goes by (file name, bundle name, localized name).
public struct AppCandidate: Equatable, Sendable {
    public let names: [String]
    public let path: String

    public init(names: [String], path: String) {
        self.names = names
        self.path = path
    }
}

/// Finds the app the model means by name. Exact names win; otherwise a name that starts with
/// the query, then one that contains it, as long as only one app fits. It never guesses
/// between two equally good apps.
public enum AppNameMatcher {
    static let aliases: [String: String] = [
        "systempreferences": "systemsettings",
        "preferences": "systemsettings",
        "settings": "systemsettings",
        "vscode": "visualstudiocode",
    ]

    /// Lowercased, without accents, spaces or a trailing ".app".
    public static func normalize(_ name: String) -> String {
        var s = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.lowercased().hasSuffix(".app") { s = String(s.dropLast(4)) }
        return s.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
            .filter { !$0.isWhitespace }
    }

    /// Candidates earlier in the list win ties, so put running apps and /Applications first.
    public static func bestMatch(for query: String, in candidates: [AppCandidate]) -> AppCandidate? {
        let q = normalize(query)
        guard q.count >= 2 else { return nil }
        let normalized = candidates.map { ($0, $0.names.map(normalize)) }

        if let exact = normalized.first(where: { $0.1.contains(q) }) { return exact.0 }
        if let alias = aliases[q], let aliased = normalized.first(where: { $0.1.contains(alias) }) {
            return aliased.0
        }

        // Prefix: "note" means Notes rather than Notes Pro, but "microsoft" is either Word or Excel.
        let prefixed = normalized.compactMap { candidate, names -> (AppCandidate, String)? in
            names.filter { $0.hasPrefix(q) }.min { $0.count < $1.count }.map { (candidate, $0) }
        }
        if let shortest = prefixed.min(by: { $0.1.count < $1.1.count }) {
            return prefixed.allSatisfy({ $0.1.hasPrefix(shortest.1) }) ? shortest.0 : nil
        }

        guard q.count >= 3 else { return nil }
        let containing = normalized.filter { $0.1.contains { $0.contains(q) } }
        let paths = Set(containing.map(\.0.path))
        return paths.count == 1 ? containing.first?.0 : nil
    }
}
