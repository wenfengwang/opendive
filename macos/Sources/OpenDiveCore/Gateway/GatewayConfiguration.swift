import Foundation

/// Where and how OpenDive reaches its model: the local Magpie gateway, OpenAI models only.
public struct GatewayConfiguration: Equatable, Sendable {
    public static let defaultBaseURL = URL(string: "http://127.0.0.1:3425/v1")!
    /// The only OpenAI model on the gateway that hears audio as well as seeing images.
    public static let defaultModel = "codex/gpt-6.3-astra"
    /// OpenAI models on the gateway are the ones under this prefix.
    public static let openAIModelPrefix = "codex/"

    public var baseURL: URL
    public var model: String
    /// Optional gateway key, typed by the user in Settings and kept in the Keychain. Never logged.
    public var apiKey: String?
    public var reasoningEffort: String
    /// Accepted by the gateway; it reports `default` back, but the paired measurements in
    /// `GatewayClient` show a lower time to first text with it.
    public var serviceTier: String?
    /// How long the stream may stay silent before the request fails.
    public var idleTimeout: TimeInterval

    public init(
        baseURL: URL = GatewayConfiguration.defaultBaseURL,
        model: String = GatewayConfiguration.defaultModel,
        apiKey: String? = nil,
        reasoningEffort: String = "low",
        serviceTier: String? = "priority",
        idleTimeout: TimeInterval = 30
    ) {
        self.baseURL = baseURL
        self.model = model
        self.apiKey = apiKey
        self.reasoningEffort = reasoningEffort
        self.serviceTier = serviceTier
        self.idleTimeout = idleTimeout
    }

    public var responsesURL: URL { baseURL.appendingPathComponent("responses") }
    public var modelsURL: URL { baseURL.appendingPathComponent("models") }

    /// `Bearer <key>` when a key is set, nil otherwise.
    public var authorizationHeader: String? {
        guard let key = apiKey?.trimmingCharacters(in: .whitespacesAndNewlines), !key.isEmpty else { return nil }
        return "Bearer \(key)"
    }

    /// Hosts OpenDive must never call directly; everything goes through the gateway.
    private static let forbiddenHosts = ["api.openai.com", "googleapis.com", "generativelanguage"]

    /// Throws `GatewayError.configurationRejected` unless this points at a gateway with an OpenAI model.
    public func validate() throws {
        guard let scheme = baseURL.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = baseURL.host?.lowercased(), !host.isEmpty
        else { throw GatewayError.configurationRejected("The gateway address must be an http or https URL.") }
        if Self.forbiddenHosts.contains(where: { host.contains($0) }) {
            throw GatewayError.configurationRejected("OpenDive only talks to models through the local gateway.")
        }
        guard model.hasPrefix(Self.openAIModelPrefix), model.count > Self.openAIModelPrefix.count else {
            throw GatewayError.configurationRejected("Only OpenAI models (\(Self.openAIModelPrefix)…) are supported.")
        }
    }
}

extension GatewayConfiguration: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public var description: String {
        "GatewayConfiguration(\(baseURL.absoluteString), \(model), key: \(authorizationHeader == nil ? "none" : "set"))"
    }

    public var debugDescription: String { description }

    /// Keeps the key out of `dump` and debugger summaries.
    public var customMirror: Mirror {
        Mirror(self, children: [
            "baseURL": baseURL, "model": model, "key": authorizationHeader == nil ? "none" : "set",
            "reasoningEffort": reasoningEffort, "serviceTier": serviceTier as Any, "idleTimeout": idleTimeout,
        ])
    }
}
