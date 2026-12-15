import Foundation

public struct ChatGPTAuthConfiguration: Sendable, Equatable {
    public static let issuer = URL(string: "https://auth.openai.com")!
    public static let clientID = "app_EMoamEEZ73f0CkXaXp7hrann"
    public static let requestedScopes = "openid profile email offline_access api.connectors.read api.connectors.invoke"
    public static let callbackPath = "/auth/callback"
    public static let redirectPorts: [UInt16] = [1455, 1457]
    public static let originator = "codex_cli_rs"
    public static let authorizationEndpoint = URL(string: "https://auth.openai.com/oauth/authorize")!
    public static let tokenEndpoint = URL(string: "https://auth.openai.com/oauth/token")!
    public static let revocationEndpoint = URL(string: "https://auth.openai.com/oauth/revoke")!

    public let redirectPorts: [UInt16]
    public let storageDirectory: URL

    public init(
        redirectPorts: [UInt16] = Self.redirectPorts,
        storageDirectory: URL? = nil
    ) {
        self.redirectPorts = redirectPorts
        self.storageDirectory = storageDirectory ?? Self.defaultStorageDirectory()
    }

    public static func defaultStorageDirectory() -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("OpenDive/chatgpt", isDirectory: true)
    }
}

public struct ChatGPTAuthError: Error, LocalizedError, Sendable, Equatable {
    public enum Code: String, Sendable {
        case cancelled
        case busy
        case timedOut
        case callbackPortUnavailable
        case browserUnavailable
        case discoveryFailed
        case accessDenied
        case invalidGrant
        case invalidTokenResponse
        case invalidIDToken
        case identityVerificationUnavailable
        case accountMismatch
        case signInRequired
        case reauthenticationRequired
        case revocationFailed
        case storageFailed
        case storageUnsafe
        case network
        case server
    }

    public let code: Code
    public let message: String
    public let retryable: Bool
    public let status: Int?

    public init(code: Code, message: String, retryable: Bool = false, status: Int? = nil) {
        self.code = code
        self.message = message
        self.retryable = retryable
        self.status = status
    }

    public var errorDescription: String? { message }
}

public struct ChatGPTAuthSession: Sendable, Equatable {
    public enum Status: String, Sendable {
        case disconnected
        case connected
        case reauthRequired
    }

    public let status: Status
    public let profileId: String?
    public let label: String?
    public let email: String?
    public let name: String?
    public let planType: String?

    public var isSignedIn: Bool { status == .connected }

    public init(
        status: Status,
        profileId: String? = nil,
        label: String? = nil,
        email: String? = nil,
        name: String? = nil,
        planType: String? = nil
    ) {
        self.status = status
        self.profileId = profileId
        self.label = label
        self.email = email
        self.name = name
        self.planType = planType
    }
}

public typealias ChatGPTBrowserOpener = @Sendable (URL) async throws -> Void
