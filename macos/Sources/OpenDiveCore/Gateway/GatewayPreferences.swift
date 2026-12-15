import Foundation

public struct GatewayPreferences {
    private static let addressKey = "gateway.address"
    private static let modelKey = "gateway.model"

    public var address: String {
        didSet {
            if address != oldValue {
                model = GatewayConfiguration.defaultModel
                models = [model]
            }
        }
    }
    public var model: String
    public private(set) var models: [String]

    public init(defaults: UserDefaults = .standard) {
        address = defaults.string(forKey: Self.addressKey) ?? GatewayConfiguration.defaultBaseURL.absoluteString
        model = defaults.string(forKey: Self.modelKey) ?? GatewayConfiguration.defaultModel
        models = [model]
    }

    public mutating func updateModels(_ available: [GatewayModel]) throws {
        let matching = available.filter {
            $0.id.hasPrefix(GatewayConfiguration.openAIModelPrefix) && $0.acceptsAudio
                && $0.inputModalities.contains("image") && $0.inputModalities.contains("text")
        }
        let ids = Set(matching.map(\.id)).sorted()
        guard let first = ids.first else {
            throw GatewayError.configurationRejected("The gateway offers no OpenAI model with text, image and audio input.")
        }
        models = ids
        if !ids.contains(model) {
            model = ids.contains(GatewayConfiguration.defaultModel) ? GatewayConfiguration.defaultModel : first
        }
    }

    public func configuration(key: (String) throws -> String?) throws -> GatewayConfiguration {
        guard models.contains(model) else {
            throw GatewayError.configurationRejected("Choose an OpenAI model with text, image and audio input.")
        }
        var result = GatewayConfiguration(baseURL: try baseURL(), model: model)
        try result.validate()
        if let value = try key(result.baseURL.absoluteString), !value.isEmpty {
            let token = value.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !token.isEmpty, token.utf8.allSatisfy({ (33...126).contains($0) }) else {
                throw GatewayError.configurationRejected("The gateway key must be a single token without spaces.")
            }
            result.apiKey = token
        }
        return result
    }

    // A nil edit preserves the existing key. An empty edit explicitly removes it.
    public func save(
        defaults: UserDefaults = .standard, key: String?,
        store: (String, String?) throws -> Void
    ) throws {
        let config = try configuration { _ in key }
        let account = config.baseURL.absoluteString
        if key != nil { try store(account, config.apiKey) }
        defaults.set(account, forKey: Self.addressKey)
        defaults.set(model, forKey: Self.modelKey)
    }

    private func baseURL() throws -> URL {
        let value = address.trimmingCharacters(in: .whitespacesAndNewlines)
        let invalid = GatewayError.configurationRejected("Enter a local gateway URL such as http://127.0.0.1:3425/v1.")
        guard let parts = URLComponents(string: value, encodingInvalidCharacters: false),
              let scheme = parts.scheme?.lowercased(), ["http", "https"].contains(scheme),
              let host = parts.percentEncodedHost?.lowercased(), ["localhost", "127.0.0.1", "[::1]"].contains(host),
              (1...65535).contains(parts.port ?? 80) else { throw invalid }
        let origin = "\(scheme)://\(host)" + (parts.port.map { ":\($0)" } ?? "")
        let base = origin + "/v1"
        guard [origin, origin + "/", base, base + "/"].contains(value.lowercased()),
              let url = URL(string: base) else { throw invalid }
        return url
    }
}
