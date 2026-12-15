import CryptoKit
import Foundation
import Security

public actor ChatGPTAuth {
    public let configuration: ChatGPTAuthConfiguration
    private let transport: any ChatGPTHTTPTransport
    private let openBrowser: ChatGPTBrowserOpener
    private let store: ChatGPTAuthStore
    private let now: @Sendable () -> Date
    private let verifier = ChatGPTIDTokenVerifier()

    private static let refreshWindow: TimeInterval = 300
    private static let signInTimeout: UInt64 = 600_000_000_000

    private var discoveryCache: OAuthDiscovery?
    private var jwksCache: (keys: [JWK], fetchedAt: Date)?
    private var signingIn = false
    private var activeListener: ChatGPTLoopbackServer?
    private var refreshTask: Task<String, Error>?

    public init(
        configuration: ChatGPTAuthConfiguration = ChatGPTAuthConfiguration(),
        transport: any ChatGPTHTTPTransport = ChatGPTURLSessionTransport(),
        openBrowser: @escaping ChatGPTBrowserOpener = { try await ChatGPTBrowser.openSystemBrowser($0) }
    ) {
        self.init(configuration: configuration, transport: transport, openBrowser: openBrowser, now: { Date() })
    }

    init(
        configuration: ChatGPTAuthConfiguration,
        transport: any ChatGPTHTTPTransport,
        openBrowser: @escaping ChatGPTBrowserOpener,
        now: @escaping @Sendable () -> Date
    ) {
        self.configuration = configuration
        self.transport = transport
        self.openBrowser = openBrowser
        self.store = ChatGPTAuthStore(directory: configuration.storageDirectory)
        self.now = now
    }

    public func session() async throws -> ChatGPTAuthSession {
        guard let state = try store.loadState(), let profile = state.activeProfile else {
            return ChatGPTAuthSession(status: .disconnected)
        }
        return Self.session(for: profile)
    }

    public func signIn() async throws -> ChatGPTAuthSession {
        guard !signingIn else {
            throw ChatGPTAuthError(code: .busy, message: "A ChatGPT sign-in is already in progress.")
        }
        signingIn = true
        defer {
            signingIn = false
            activeListener = nil
        }
        let stateValue = try Self.randomValue()
        let pkce = try Self.generatePKCE()
        let listener = try makeListener(expectedState: stateValue)
        activeListener = listener
        let redirectURI = listener.redirectURI
        guard let authorizationURL = Self.authorizationURL(redirectURI: redirectURI, state: stateValue, pkce: pkce) else {
            listener.cancel()
            activeListener = nil
            throw ChatGPTAuthError(code: .discoveryFailed, message: "ChatGPT sign-in configuration could not be verified.")
        }
        do {
            try await openBrowser(authorizationURL)
            let callback = try await waitForCallback(listener)
            activeListener = nil
            if let error = callback.error {
                if error == "access_denied" {
                    throw ChatGPTAuthError(code: .accessDenied, message: "ChatGPT sign-in was declined.")
                }
                throw ChatGPTAuthError(code: .accessDenied, message: callback.errorDescription ?? "ChatGPT sign-in did not complete (\(error)).")
            }
            guard let code = callback.code, !code.isEmpty, !callback.duplicateCode else {
                throw ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT did not return a usable sign-in code. Please try again.")
            }
            let tokens = try await exchangeCode(code: code, verifier: pkce.verifier, redirectURI: redirectURI)
            guard let idToken = tokens.idToken else {
                throw ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT did not return a verifiable identity. Please try signing in again.")
            }
            let identity = try await verifyIDToken(idToken)
            if let accessSubject = tokens.accessSubject, accessSubject != identity.subject {
                throw ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT returned mismatched credentials. Please sign in again.")
            }
            let state = try store.loadState() ?? StoredState()
            let existing = state.activeProfile
            if let previousSubject = existing?.subject, previousSubject != identity.subject {
                throw ChatGPTAuthError(code: .accountMismatch, message: "This sign-in returned a different ChatGPT account. Sign in with the original account or add a separate profile.")
            }
            let profile = StoredProfile(
                id: existing?.id ?? UUID().uuidString.lowercased(),
                label: Self.profileLabel(existing: existing?.label, identity: identity),
                clientId: ChatGPTAuthConfiguration.clientID,
                status: .connected,
                scopes: tokens.scopes,
                savedAt: Self.timestamp(now()),
                subject: identity.subject,
                identity: StoredIdentity(name: identity.name, email: identity.email),
                planType: identity.planType,
                idToken: idToken,
                credentials: tokens.credentials,
                pendingRefresh: nil
            )
            try saveConnectedProfile(profile)
            return Self.session(for: profile)
        } catch {
            activeListener = nil
            listener.cancel()
            throw error
        }
    }

    public func cancelSignIn() {
        activeListener?.cancel()
    }

    public func signOut() async throws {
        guard !signingIn else {
            throw ChatGPTAuthError(code: .busy, message: "A ChatGPT sign-in is already in progress.")
        }
        guard var state = try store.loadState(),
              let index = state.profiles.firstIndex(where: { $0.id == state.activeProfileId }) else {
            return
        }
        let profile = state.profiles[index]
        let pending = profile.pendingRefresh
        let refreshToken = pending?.credentials.refreshToken ?? profile.credentials?.refreshToken
        let accessToken = pending?.credentials.accessToken ?? profile.credentials?.accessToken
        var revocationFailed = false
        if let refreshToken, !refreshToken.isEmpty {
            do {
                try await revoke(token: refreshToken, typeHint: "refresh_token", clientID: ChatGPTAuthConfiguration.clientID)
            } catch {
                revocationFailed = true
            }
        } else if let accessToken, !accessToken.isEmpty {
            do {
                try await revoke(token: accessToken, typeHint: "access_token", clientID: nil)
            } catch {
                revocationFailed = true
            }
        }
        var cleared = profile
        cleared.credentials = nil
        cleared.pendingRefresh = nil
        cleared.idToken = nil
        cleared.scopes = []
        cleared.status = .disconnected
        cleared.savedAt = Self.timestamp(now())
        state.profiles[index] = cleared
        try store.saveState(state)
        if revocationFailed {
            throw ChatGPTAuthError(code: .revocationFailed, message: "Local ChatGPT credentials were removed, but remote disconnection could not be confirmed. Disconnect the app in ChatGPT Settings.", retryable: true)
        }
    }

    /// Returns a usable access token. `forceRefresh` renews even when the current token has not
    /// reached the proactive refresh window, for example after the session service rejected it.
    public func accessToken(forceRefresh: Bool = false) async throws -> String {
        guard !signingIn else {
            throw ChatGPTAuthError(code: .busy, message: "A ChatGPT sign-in is already in progress.")
        }
        guard let state = try store.loadState(), let profile = state.activeProfile else {
            throw ChatGPTAuthError(code: .signInRequired, message: "Sign in with ChatGPT to continue.")
        }
        guard profile.status == .connected, let credentials = profile.credentials else {
            if profile.status == .reauthRequired {
                throw ChatGPTAuthError(code: .reauthenticationRequired, message: "Your ChatGPT connection expired. Sign in again.")
            }
            throw ChatGPTAuthError(code: .signInRequired, message: "Sign in with ChatGPT to continue.")
        }
        if !forceRefresh, profile.pendingRefresh == nil, credentials.expiresAt > now().timeIntervalSince1970 + Self.refreshWindow {
            return credentials.accessToken
        }
        if let task = refreshTask {
            return try await task.value
        }
        let task = Task { try await self.refreshAccessToken(force: forceRefresh) }
        refreshTask = task
        defer { refreshTask = nil }
        return try await task.value
    }

    private func refreshAccessToken(force: Bool = false) async throws -> String {
        var state = try store.loadState() ?? StoredState()
        guard let index = state.profiles.firstIndex(where: { $0.id == state.activeProfileId }) else {
            throw ChatGPTAuthError(code: .signInRequired, message: "Sign in with ChatGPT to continue.")
        }
        var profile = state.profiles[index]
        guard profile.status == .connected, profile.credentials != nil else {
            if profile.status == .reauthRequired {
                throw ChatGPTAuthError(code: .reauthenticationRequired, message: "Your ChatGPT connection expired. Sign in again.")
            }
            throw ChatGPTAuthError(code: .signInRequired, message: "Sign in with ChatGPT to continue.")
        }
        if let pending = profile.pendingRefresh {
            try await promotePending(pending, profile: profile, state: &state, index: index)
            profile = state.profiles[index]
            guard let promoted = profile.credentials else {
                throw ChatGPTAuthError(code: .signInRequired, message: "Sign in with ChatGPT to continue.")
            }
            if promoted.expiresAt > now().timeIntervalSince1970 + 5 {
                return promoted.accessToken
            }
        }
        guard let current = profile.credentials, let refreshToken = current.refreshToken, !refreshToken.isEmpty else {
            try markReauthenticationRequired(&state, index: index)
            throw ChatGPTAuthError(code: .reauthenticationRequired, message: "Your ChatGPT connection expired. Sign in again.")
        }
        if !force, current.expiresAt > now().timeIntervalSince1970 + Self.refreshWindow {
            return current.accessToken
        }
        let response = try await postJSON(ChatGPTAuthConfiguration.tokenEndpoint, object: [
            "grant_type": "refresh_token",
            "client_id": ChatGPTAuthConfiguration.clientID,
            "refresh_token": refreshToken,
            "refresh_reason": "proactive_expiry",
        ])
        guard response.status == 200 else {
            let info = Self.oauthError(from: response)
            if Self.isPermanentRefreshFailure(code: info.code, status: response.status) {
                try markReauthenticationRequired(&state, index: index)
                throw ChatGPTAuthError(code: .reauthenticationRequired, message: "Your ChatGPT connection expired. Sign in again.", status: response.status)
            }
            throw ChatGPTAuthError(code: .server, message: info.message ?? "ChatGPT could not renew your session. Try again shortly.", retryable: response.status >= 500 || response.status == 429, status: response.status)
        }
        let tokens = try validateRefreshTokens(response.body, profile: profile)
        profile.credentials = tokens.credentials
        profile.scopes = tokens.scopes
        profile.savedAt = Self.timestamp(now())
        let pending = PendingRefresh(
            credentials: tokens.credentials,
            scopes: tokens.scopes,
            idToken: tokens.idToken,
            receivedAt: now().timeIntervalSince1970
        )
        profile.pendingRefresh = pending
        state.profiles[index] = profile
        try store.saveState(state)
        try await promotePending(pending, profile: profile, state: &state, index: index)
        guard let refreshed = state.profiles[index].credentials else {
            throw ChatGPTAuthError(code: .signInRequired, message: "Sign in with ChatGPT to continue.")
        }
        return refreshed.accessToken
    }

    private func promotePending(_ pending: PendingRefresh, profile: StoredProfile, state: inout StoredState, index: Int) async throws {
        do {
            try await verifyRefreshIdentity(pending, profile: profile)
        } catch let error as ChatGPTAuthError where error.code == .identityVerificationUnavailable {
            throw error
        } catch {
            try markReauthenticationRequired(&state, index: index)
            throw ChatGPTAuthError(code: .reauthenticationRequired, message: "Your ChatGPT connection expired. Sign in again.")
        }
        var updated = state.profiles[index]
        updated.credentials = pending.credentials
        updated.scopes = pending.scopes
        if let idToken = pending.idToken { updated.idToken = idToken }
        updated.pendingRefresh = nil
        updated.savedAt = Self.timestamp(now())
        state.profiles[index] = updated
        try store.saveState(state)
    }

    private func verifyRefreshIdentity(_ pending: PendingRefresh, profile: StoredProfile) async throws {
        if let idToken = pending.idToken {
            let identity = try await verifyIDToken(idToken)
            guard identity.subject == profile.subject else {
                throw ChatGPTAuthError(code: .accountMismatch, message: "The refreshed ChatGPT identity does not match this profile. Sign in to the original account again.")
            }
        }
        let claims = try Self.accessTokenClaims(pending.credentials.accessToken)
        if let actual = claims.subject {
            guard let expected = profile.subject, actual == expected else {
                throw ChatGPTAuthError(code: .accountMismatch, message: "The refreshed ChatGPT identity does not match this profile. Sign in to the original account again.")
            }
        } else if pending.idToken == nil {
            throw ChatGPTAuthError(code: .invalidIDToken, message: "The refreshed ChatGPT identity could not be verified. Sign in again.")
        }
    }

    private func markReauthenticationRequired(_ state: inout StoredState, index: Int) throws {
        var profile = state.profiles[index]
        profile.credentials = nil
        profile.pendingRefresh = nil
        profile.idToken = nil
        profile.scopes = []
        profile.status = .reauthRequired
        profile.savedAt = Self.timestamp(now())
        state.profiles[index] = profile
        try store.saveState(state)
    }

    private func saveConnectedProfile(_ profile: StoredProfile) throws {
        var state = try store.loadState() ?? StoredState()
        state.profiles.removeAll { $0.id == profile.id }
        state.profiles.append(profile)
        state.activeProfileId = profile.id
        try store.saveState(state)
    }

    private func makeListener(expectedState: String) throws -> ChatGPTLoopbackServer {
        var lastError: ChatGPTAuthError?
        for port in configuration.redirectPorts {
            do {
                return try ChatGPTLoopbackServer(port: port, expectedState: expectedState)
            } catch let error as ChatGPTAuthError {
                lastError = error
                if error.code != .callbackPortUnavailable { throw error }
            }
        }
        if configuration.redirectPorts.isEmpty, let lastError {
            throw lastError
        }
        let ports = configuration.redirectPorts.map(String.init).joined(separator: " or ")
        throw ChatGPTAuthError(code: .callbackPortUnavailable, message: ports.isEmpty ? "No local ChatGPT sign-in port is configured." : "The local ChatGPT sign-in port (\(ports)) is unavailable. Close another copy of the app or sign-in attempt and try again.")
    }

    private static func authorizationURL(redirectURI: String, state: String, pkce: (verifier: String, challenge: String)) -> URL? {
        var components = URLComponents(url: ChatGPTAuthConfiguration.authorizationEndpoint, resolvingAgainstBaseURL: false)
        components?.queryItems = [
            URLQueryItem(name: "response_type", value: "code"),
            URLQueryItem(name: "client_id", value: ChatGPTAuthConfiguration.clientID),
            URLQueryItem(name: "redirect_uri", value: redirectURI),
            URLQueryItem(name: "scope", value: ChatGPTAuthConfiguration.requestedScopes),
            URLQueryItem(name: "state", value: state),
            URLQueryItem(name: "code_challenge_method", value: "S256"),
            URLQueryItem(name: "code_challenge", value: pkce.challenge),
            URLQueryItem(name: "id_token_add_organizations", value: "true"),
            URLQueryItem(name: "codex_cli_simplified_flow", value: "true"),
            URLQueryItem(name: "originator", value: ChatGPTAuthConfiguration.originator),
        ]
        return components?.url
    }

    private func waitForCallback(_ listener: ChatGPTLoopbackServer) async throws -> ChatGPTCallback {
        enum WaitResult: Sendable {
            case callback(ChatGPTCallback)
            case timeout
        }
        let result: WaitResult = try await withThrowingTaskGroup(of: WaitResult.self) { group in
            group.addTask { .callback(try await listener.wait()) }
            group.addTask {
                try await Task.sleep(nanoseconds: Self.signInTimeout)
                return .timeout
            }
            let first = try await group.next()!
            group.cancelAll()
            listener.cancel()
            return first
        }
        switch result {
        case .callback(let callback):
            return callback
        case .timeout:
            throw ChatGPTAuthError(code: .timedOut, message: "ChatGPT sign-in timed out. Try again.")
        }
    }

    private func exchangeCode(code: String, verifier: String, redirectURI: String) async throws -> ValidatedTokens {
        let response = try await postForm(ChatGPTAuthConfiguration.tokenEndpoint, fields: [
            ("grant_type", "authorization_code"),
            ("client_id", ChatGPTAuthConfiguration.clientID),
            ("code", code),
            ("code_verifier", verifier),
            ("redirect_uri", redirectURI),
        ])
        guard response.status == 200 else {
            let info = Self.oauthError(from: response)
            if info.code == "invalid_grant" {
                throw ChatGPTAuthError(code: .invalidGrant, message: "ChatGPT sign-in code expired. Please try again.", retryable: true, status: response.status)
            }
            throw ChatGPTAuthError(code: .accessDenied, message: info.message ?? "ChatGPT sign-in was not accepted.", retryable: response.status >= 500 || response.status == 429, status: response.status)
        }
        return try validateSignInTokens(response.body)
    }

    private struct TokenResponse: Decodable {
        let accessToken: String?
        let refreshToken: String?
        let idToken: String?
        let tokenType: String?
        let expiresIn: Double?
        let scope: String?

        enum CodingKeys: String, CodingKey {
            case accessToken = "access_token"
            case refreshToken = "refresh_token"
            case idToken = "id_token"
            case tokenType = "token_type"
            case expiresIn = "expires_in"
            case scope
        }
    }

    private struct AccessTokenClaims: Sendable {
        let subject: String?
        let expiresAt: Double
        let scopes: [String]
    }

    private struct ValidatedTokens: Sendable {
        let credentials: StoredCredentials
        let scopes: [String]
        let idToken: String?
        let accessSubject: String?
    }

    private func validateSignInTokens(_ data: Data) throws -> ValidatedTokens {
        let invalid = ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT returned incomplete credentials. Please sign in again.")
        guard let response = try? JSONDecoder().decode(TokenResponse.self, from: data),
              let accessToken = response.accessToken, !accessToken.isEmpty,
              let refreshToken = response.refreshToken, !refreshToken.isEmpty,
              let idToken = response.idToken, !idToken.isEmpty else {
            throw invalid
        }
        try validateTokenType(response.tokenType)
        let claims = try Self.accessTokenClaims(accessToken)
        let fallback = Self.splitScopes(ChatGPTAuthConfiguration.requestedScopes)
        let scopes = Self.mergeScopes(response: response, accessClaims: claims, fallback: fallback)
        guard !scopes.isEmpty else { throw invalid }
        let expiresAt = claims.expiresAt
        return ValidatedTokens(
            credentials: StoredCredentials(accessToken: accessToken, refreshToken: refreshToken, expiresAt: expiresAt),
            scopes: scopes,
            idToken: idToken,
            accessSubject: claims.subject
        )
    }

    private func validateRefreshTokens(_ data: Data, profile: StoredProfile) throws -> ValidatedTokens {
        let invalid = ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT returned incomplete credentials. Please try again.")
        guard let response = try? JSONDecoder().decode(TokenResponse.self, from: data),
              let accessToken = response.accessToken, !accessToken.isEmpty else {
            throw invalid
        }
        try validateTokenType(response.tokenType)
        let claims = try Self.accessTokenClaims(accessToken)
        let refreshToken = response.refreshToken.flatMap { $0.isEmpty ? nil : $0 } ?? profile.credentials?.refreshToken
        guard let refreshToken, !refreshToken.isEmpty else { throw invalid }
        let scopes = Self.mergeScopes(response: response, accessClaims: claims, fallback: profile.scopes)
        guard !scopes.isEmpty else { throw invalid }
        let idToken = response.idToken.flatMap { $0.isEmpty ? nil : $0 }
        return ValidatedTokens(
            credentials: StoredCredentials(accessToken: accessToken, refreshToken: refreshToken, expiresAt: claims.expiresAt),
            scopes: scopes,
            idToken: idToken,
            accessSubject: claims.subject
        )
    }

    private func validateTokenType(_ tokenType: String?) throws {
        if let tokenType, tokenType.caseInsensitiveCompare("bearer") != .orderedSame {
            throw ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT returned incomplete credentials. Please sign in again.")
        }
    }

    private static func mergeScopes(response: TokenResponse, accessClaims: AccessTokenClaims, fallback: [String]) -> [String] {
        if let scope = response.scope, !scope.isEmpty {
            let scopes = splitScopes(scope)
            if !scopes.isEmpty { return scopes }
        }
        if !accessClaims.scopes.isEmpty { return accessClaims.scopes }
        return fallback
    }

    private static func accessTokenClaims(_ token: String) throws -> AccessTokenClaims {
        let invalid = ChatGPTAuthError(code: .invalidTokenResponse, message: "ChatGPT returned incomplete credentials. Please sign in again.")
        guard let payload = decodeJWTPayload(token) else { throw invalid }
        if let clientID = payload["client_id"] as? String, clientID != ChatGPTAuthConfiguration.clientID {
            throw invalid
        }
        guard let exp = number(payload["exp"]), exp.isFinite, exp > 0 else { throw invalid }
        var scopes: [String] = []
        if let values = payload["scp"] as? [String] {
            scopes = values
        } else if let value = payload["scp"] as? String {
            scopes = splitScopes(value)
        } else if let value = payload["scope"] as? String {
            scopes = splitScopes(value)
        }
        return AccessTokenClaims(subject: payload["sub"] as? String, expiresAt: exp, scopes: scopes)
    }

    private static func decodeJWTPayload(_ token: String) -> [String: Any]? {
        let parts = token.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 3,
              let data = ChatGPTIDTokenVerifier.decodeBase64URL(String(parts[1])),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        return object
    }

    private static func number(_ value: Any?) -> Double? {
        if let value = value as? Double { return value }
        if let value = value as? NSNumber { return value.doubleValue }
        if let value = value as? String { return Double(value) }
        return nil
    }

    private static func splitScopes(_ value: String) -> [String] {
        value.split(whereSeparator: \.isWhitespace).map(String.init)
    }

    private var discoveryTask: Task<OAuthDiscovery, Error>?

    private func discovery(force: Bool = false) async throws -> OAuthDiscovery {
        if !force, let cached = discoveryCache { return cached }
        if !force, let task = discoveryTask {
            return try await task.value
        }
        let task = Task { try await self.fetchDiscovery() }
        discoveryTask = task
        defer { discoveryTask = nil }
        let value = try await task.value
        discoveryCache = value
        return value
    }

    private func fetchDiscovery() async throws -> OAuthDiscovery {
        let url = ChatGPTAuthConfiguration.issuer.appendingPathComponent(".well-known/openid-configuration")
        let request = ChatGPTHTTPRequest(method: "GET", url: url, headers: ["Accept": "application/json", "User-Agent": Self.userAgent])
        let response: ChatGPTHTTPResponse
        do {
            response = try await transport.send(request)
        } catch {
            throw ChatGPTAuthError(code: .discoveryFailed, message: "Could not reach ChatGPT sign-in. Check your connection and try again.", retryable: true)
        }
        guard response.status == 200,
              let discovery = try? JSONDecoder().decode(OAuthDiscovery.self, from: response.body),
              discovery.issuer == ChatGPTAuthConfiguration.issuer.absoluteString,
              let jwksURL = URL(string: discovery.jwksURI),
              Self.sameOrigin(jwksURL, ChatGPTAuthConfiguration.issuer) else {
            throw ChatGPTAuthError(code: .discoveryFailed, message: "ChatGPT sign-in configuration could not be verified.")
        }
        return discovery
    }

    private func jwks(force: Bool = false) async throws -> [JWK] {
        if !force, let cache = jwksCache, now().timeIntervalSince(cache.fetchedAt) < 3600, !cache.keys.isEmpty {
            return cache.keys
        }
        let discovery = try await discovery()
        guard let url = URL(string: discovery.jwksURI) else {
            throw ChatGPTAuthError(code: .identityVerificationUnavailable, message: "ChatGPT identity verification is temporarily unavailable. Your connection has been preserved. Try again shortly.", retryable: true)
        }
        let request = ChatGPTHTTPRequest(method: "GET", url: url, headers: ["Accept": "application/json", "User-Agent": Self.userAgent])
        let response: ChatGPTHTTPResponse
        do {
            response = try await transport.send(request)
        } catch {
            throw ChatGPTAuthError(code: .identityVerificationUnavailable, message: "ChatGPT identity verification is temporarily unavailable. Your connection has been preserved. Try again shortly.", retryable: true)
        }
        guard response.status == 200,
              let set = try? JSONDecoder().decode(JWKSet.self, from: response.body),
              !set.keys.isEmpty else {
            throw ChatGPTAuthError(code: .identityVerificationUnavailable, message: "ChatGPT identity verification is temporarily unavailable. Your connection has been preserved. Try again shortly.", retryable: true)
        }
        jwksCache = (set.keys, now())
        return set.keys
    }

    private func verifyIDToken(_ idToken: String) async throws -> VerifiedChatGPTIdentity {
        let discovery = try await discovery()
        let issuer = discovery.issuer
        do {
            let keys = try await jwks()
            return try verifier.verify(idToken: idToken, expectedAudience: ChatGPTAuthConfiguration.clientID, expectedIssuer: issuer, expectedNonce: nil, keys: keys, now: now())
        } catch let error as ChatGPTAuthError where error.code == .identityVerificationUnavailable {
            let keys = try await jwks(force: true)
            return try verifier.verify(idToken: idToken, expectedAudience: ChatGPTAuthConfiguration.clientID, expectedIssuer: issuer, expectedNonce: nil, keys: keys, now: now())
        }
    }

    private func revoke(token: String, typeHint: String, clientID: String?) async throws {
        var payload: [String: Any] = ["token": token, "token_type_hint": typeHint]
        if let clientID { payload["client_id"] = clientID }
        var lastError: Error?
        for attempt in 0..<2 {
            do {
                let response = try await postJSON(ChatGPTAuthConfiguration.revocationEndpoint, object: payload)
                if (200..<300).contains(response.status) { return }
                if response.status >= 500 && attempt == 0 {
                    try? await Task.sleep(nanoseconds: 300_000_000)
                    continue
                }
                lastError = ChatGPTAuthError(code: .revocationFailed, message: "Remote disconnection could not be confirmed.", status: response.status)
                break
            } catch {
                lastError = error
                if attempt == 0 {
                    try? await Task.sleep(nanoseconds: 300_000_000)
                    continue
                }
            }
        }
        throw lastError ?? ChatGPTAuthError(code: .revocationFailed, message: "Remote disconnection could not be confirmed.", retryable: true)
    }

    private func postForm(_ url: URL, fields: [(String, String)]) async throws -> ChatGPTHTTPResponse {
        let body = fields.map { "\(Self.formEncode($0.0))=\(Self.formEncode($0.1))" }.joined(separator: "&")
        let request = ChatGPTHTTPRequest(
            method: "POST",
            url: url,
            headers: [
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "User-Agent": Self.userAgent,
            ],
            body: Data(body.utf8)
        )
        do {
            return try await transport.send(request)
        } catch {
            throw ChatGPTAuthError(code: .network, message: "Could not reach ChatGPT. Check your connection and try again.", retryable: true)
        }
    }

    private func postJSON(_ url: URL, object: [String: Any]) async throws -> ChatGPTHTTPResponse {
        let body: Data
        do {
            body = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        } catch {
            throw ChatGPTAuthError(code: .server, message: "ChatGPT sign-in request could not be prepared.")
        }
        let request = ChatGPTHTTPRequest(
            method: "POST",
            url: url,
            headers: [
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": Self.userAgent,
            ],
            body: body
        )
        do {
            return try await transport.send(request)
        } catch {
            throw ChatGPTAuthError(code: .network, message: "Could not reach ChatGPT. Check your connection and try again.", retryable: true)
        }
    }

    private struct OAuthDiscovery: Decodable, Sendable {
        let issuer: String
        let jwksURI: String

        enum CodingKeys: String, CodingKey {
            case issuer
            case jwksURI = "jwks_uri"
        }
    }

    private struct OAuthErrorInfo {
        let code: String?
        let message: String?
    }

    private static func oauthError(from response: ChatGPTHTTPResponse) -> OAuthErrorInfo {
        guard let object = try? JSONSerialization.jsonObject(with: response.body) as? [String: Any] else {
            return OAuthErrorInfo(code: nil, message: nil)
        }
        var code: String?
        var message: String?
        if let value = object["error"] as? String {
            code = value
        } else if let error = object["error"] as? [String: Any] {
            code = error["code"] as? String ?? error["type"] as? String
            message = error["message"] as? String
        }
        if let value = object["error_description"] as? String { message = message ?? value }
        if let value = object["message"] as? String { message = message ?? value }
        if let value = object["detail"] as? String { message = message ?? value }
        if code == nil, let value = object["code"] as? String { code = value }
        return OAuthErrorInfo(code: code, message: message)
    }

    private static func isPermanentRefreshFailure(code: String?, status: Int) -> Bool {
        let permanent = ["invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"]
        if let code, permanent.contains(code.lowercased()) { return true }
        return status == 401
    }

    private static func session(for profile: StoredProfile) -> ChatGPTAuthSession {
        let status: ChatGPTAuthSession.Status
        switch profile.status {
        case .connected:
            status = profile.credentials == nil ? .reauthRequired : .connected
        case .disconnected:
            status = .disconnected
        case .reauthRequired:
            status = .reauthRequired
        }
        return ChatGPTAuthSession(
            status: status,
            profileId: profile.id,
            label: profile.label,
            email: profile.identity?.email,
            name: profile.identity?.name,
            planType: profile.planType
        )
    }

    private static func profileLabel(existing: String?, identity: VerifiedChatGPTIdentity) -> String {
        if let existing, !existing.isEmpty, existing != "ChatGPT account" { return existing }
        return identity.email ?? identity.name ?? "ChatGPT account"
    }

    private static let userAgent = "OpenDive/0.1.1 (macOS)"

    private static func randomValue() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
            throw ChatGPTAuthError(code: .cancelled, message: "Could not generate a secure sign-in state.")
        }
        return base64URL(Data(bytes))
    }

    private static func generatePKCE() throws -> (verifier: String, challenge: String) {
        var bytes = [UInt8](repeating: 0, count: 64)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
            throw ChatGPTAuthError(code: .cancelled, message: "Could not generate a secure sign-in state.")
        }
        let verifier = base64URL(Data(bytes))
        let challenge = base64URL(Data(SHA256.hash(data: Data(verifier.utf8))))
        return (verifier, challenge)
    }

    private static func base64URL(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    private static func formEncode(_ value: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
    }

    private static func sameOrigin(_ lhs: URL, _ rhs: URL) -> Bool {
        lhs.scheme?.lowercased() == rhs.scheme?.lowercased()
            && lhs.host?.lowercased() == rhs.host?.lowercased()
            && (lhs.port ?? 443) == (rhs.port ?? 443)
    }

    private static func timestamp(_ date: Date) -> String {
        ISO8601DateFormatter().string(from: date)
    }
}
