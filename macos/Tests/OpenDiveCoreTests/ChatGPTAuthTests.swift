import Foundation
import Testing
@testable import OpenDiveCore

@Suite("ChatGPT sign-in")
struct ChatGPTAuthTests {
    private let clock = TestClock()

    private func makeAuth(
        directory: URL,
        transport: MockOAuthTransport,
        browser: FakeBrowser,
        redirectPorts: [UInt16] = [0]
    ) -> ChatGPTAuth {
        ChatGPTAuth(
            configuration: ChatGPTAuthConfiguration(redirectPorts: redirectPorts, storageDirectory: directory),
            transport: transport,
            openBrowser: { try await browser.open($0) },
            now: { [clock] in clock.now }
        )
    }

    private func storedState(_ directory: URL) throws -> StoredState {
        try JSONDecoder().decode(StoredState.self, from: Data(contentsOf: directory.appendingPathComponent("chatgpt-auth.json")))
    }

    @Test func signInUsesCodexOAuthAndStoresTokens() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        let session = try await auth.signIn()
        #expect(session.status == .connected)
        #expect(session.email == "test@example.com")
        #expect(session.name == "Test User")
        #expect(session.planType == "pro")
        #expect(session.label == "test@example.com")

        let authorizations = await browser.authorizationURLs()
        #expect(authorizations.count == 1)
        let authorizationURL = try #require(authorizations.first)
        #expect(authorizationURL.scheme == "https")
        #expect(authorizationURL.host == "auth.openai.com")
        #expect(authorizationURL.path == "/oauth/authorize")
        let authorization = queryParameters(authorizationURL)
        #expect(authorization["response_type"] == "code")
        #expect(authorization["client_id"] == "app_EMoamEEZ73f0CkXaXp7hrann")
        #expect(authorization["client_id"] == ChatGPTAuthConfiguration.clientID)
        #expect(authorization["scope"] == ChatGPTAuthConfiguration.requestedScopes)
        #expect(authorization["code_challenge_method"] == "S256")
        #expect(authorization["code_challenge"]?.isEmpty == false)
        #expect(authorization["state"]?.isEmpty == false)
        #expect(authorization["id_token_add_organizations"] == "true")
        #expect(authorization["codex_cli_simplified_flow"] == "true")
        #expect(authorization["originator"] == "codex_cli_rs")
        #expect(authorization["nonce"] == nil)
        #expect(authorization["resource"] == nil)
        #expect(authorization["id_token_hint"] == nil)
        let redirectURI = try #require(authorization["redirect_uri"])
        let redirectURL = try #require(URL(string: redirectURI))
        #expect(redirectURL.scheme == "http")
        #expect(redirectURL.host == "127.0.0.1")
        #expect(redirectURL.path == "/auth/callback")
        let redirectPort = try #require(redirectURL.port)
        #expect(redirectPort > 0)

        let forms = await transport.formRequests(path: "/oauth/token")
        #expect(forms.count == 1)
        let form = try #require(forms.first)
        #expect(form["grant_type"] == "authorization_code")
        #expect(form["client_id"] == ChatGPTAuthConfiguration.clientID)
        #expect(form["code"] == "test-code")
        #expect(form["redirect_uri"] == redirectURI)
        #expect(form["resource"] == nil)
        #expect(form["scope"] == nil)
        #expect(TestRSAKey.pkceChallenge(for: form["code_verifier"] ?? "") == authorization["code_challenge"])

        let requests = await transport.requests
        let exchangeRequest = try #require(requests.first { $0.url.path == "/oauth/token" })
        #expect(exchangeRequest.method == "POST")
        #expect(exchangeRequest.headers["Content-Type"] == "application/x-www-form-urlencoded")

        let directoryAttributes = try FileManager.default.attributesOfItem(atPath: directory.path)
        #expect((directoryAttributes[.posixPermissions] as? NSNumber)?.intValue == 0o700)
        let authFile = directory.appendingPathComponent("chatgpt-auth.json")
        #expect((try FileManager.default.attributesOfItem(atPath: authFile.path)[.posixPermissions] as? NSNumber)?.intValue == 0o600)

        let stored = try storedState(directory)
        #expect(stored.version == StoredState.currentVersion)
        #expect(stored.profiles.count == 1)
        let profile = try #require(stored.activeProfile)
        #expect(profile.status == .connected)
        #expect(profile.clientId == ChatGPTAuthConfiguration.clientID)
        #expect(profile.subject == "user-1")
        #expect(profile.identity?.email == "test@example.com")
        #expect(profile.planType == "pro")
        #expect(profile.credentials?.accessToken.isEmpty == false)
        #expect(profile.credentials?.refreshToken == "refresh-token-1")
        let expiresAt = try #require(profile.credentials?.expiresAt)
        #expect(abs(expiresAt - (clock.now.timeIntervalSince1970 + 86_400)) < 0.001)
        #expect(profile.scopes == ChatGPTAuthConfiguration.requestedScopes.split(whereSeparator: \.isWhitespace).map(String.init))
        #expect(profile.idToken != nil)
        #expect(profile.pendingRefresh == nil)

        let loadedSession = try await auth.session()
        #expect(loadedSession == session)
        let token = try await auth.accessToken()
        #expect(token == profile.credentials?.accessToken)
        let refreshRequests = await transport.jsonRequests(path: "/oauth/token")
        #expect(refreshRequests.isEmpty)
        let formsAfterAccess = await transport.formRequests(path: "/oauth/token")
        #expect(formsAfterAccess.count == 1)
    }

    @Test func returningSignInReusesProfileAndAcceptsCallbackStateSuffix() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        let firstProfile = try #require(try storedState(directory).activeProfile)
        await browser.setCallbackStateSuffix(".onboarding_entrypoint=life_sciences")
        _ = try await auth.signIn()

        let authorizations = await browser.authorizationURLs()
        #expect(authorizations.count == 2)
        let first = queryParameters(authorizations[0])
        let second = queryParameters(authorizations[1])
        #expect(second["client_id"] == ChatGPTAuthConfiguration.clientID)
        #expect(second["state"] != first["state"])

        let forms = await transport.formRequests(path: "/oauth/token")
        #expect(forms.count == 2)
        #expect(forms[1]["grant_type"] == "authorization_code")
        #expect(forms[1]["client_id"] == ChatGPTAuthConfiguration.clientID)
        let stored = try storedState(directory)
        #expect(stored.profiles.count == 1)
        #expect(stored.activeProfile?.id == firstProfile.id)
        #expect(stored.activeProfile?.clientId == ChatGPTAuthConfiguration.clientID)
        let returningSession = try await auth.session()
        #expect(returningSession.status == .connected)
    }

    @Test func signOutRevokesRefreshTokenAndClearsCredentials() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        try await auth.signOut()

        let revocations = await transport.jsonRequests(path: "/oauth/revoke")
        #expect(revocations.count == 1)
        #expect(revocations[0]["token"] == "refresh-token-1")
        #expect(revocations[0]["token_type_hint"] == "refresh_token")
        #expect(revocations[0]["client_id"] == ChatGPTAuthConfiguration.clientID)
        let requests = await transport.requests
        let revokeRequest = try #require(requests.first { $0.url.path == "/oauth/revoke" })
        #expect(revokeRequest.headers["Content-Type"] == "application/json")

        let signedOut = try await auth.session()
        #expect(signedOut.status == .disconnected)
        let stored = try storedState(directory)
        let profile = try #require(stored.activeProfile)
        #expect(profile.status == .disconnected)
        #expect(profile.credentials == nil)
        #expect(profile.pendingRefresh == nil)
        #expect(profile.idToken == nil)
        #expect(profile.scopes.isEmpty)
        #expect(profile.clientId == ChatGPTAuthConfiguration.clientID)
        #expect(profile.subject == "user-1")
        do {
            _ = try await auth.accessToken()
            Issue.record("Expected sign-in required")
        } catch let error as ChatGPTAuthError {
            #expect(error.code == .signInRequired)
        }
    }

    @Test func signOutClearsLocalCredentialsWhenRevocationFails() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        await transport.setRevocationStatus(500)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        do {
            try await auth.signOut()
            Issue.record("Expected revocation failure")
        } catch let error as ChatGPTAuthError {
            #expect(error.code == .revocationFailed)
        }
        let signedOut = try await auth.session()
        #expect(signedOut.status == .disconnected)
        let profile = try #require(try storedState(directory).activeProfile)
        #expect(profile.status == .disconnected)
        #expect(profile.credentials == nil)
    }

    @Test func accountMismatchPreservesExistingProfile() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        let before = try Data(contentsOf: directory.appendingPathComponent("chatgpt-auth.json"))
        await transport.setNextSubject("another-user")
        do {
            _ = try await auth.signIn()
            Issue.record("Expected account mismatch")
        } catch let error as ChatGPTAuthError {
            #expect(error.code == .accountMismatch)
        }
        let after = try Data(contentsOf: directory.appendingPathComponent("chatgpt-auth.json"))
        #expect(before == after)
        let afterSession = try await auth.session()
        #expect(afterSession.status == .connected)
        #expect(afterSession.email == "test@example.com")
    }

    @Test func accessTokenRefreshesNearExpiryAndStoresReplacement() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        await transport.setAccessTokenLifetime(120)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        let initial = try #require(try storedState(directory).activeProfile?.credentials?.accessToken)
        await transport.setAccessTokenLifetime(86_400)
        let refreshed = try await auth.accessToken()
        #expect(refreshed != initial)

        let refreshRequests = await transport.jsonRequests(path: "/oauth/token")
        #expect(refreshRequests.count == 1)
        let body = try #require(refreshRequests.first)
        #expect(body["grant_type"] == "refresh_token")
        #expect(body["client_id"] == ChatGPTAuthConfiguration.clientID)
        #expect(body["refresh_token"] == "refresh-token-1")
        #expect(body["refresh_reason"] == "proactive_expiry")
        #expect(body["resource"] == nil)
        let requests = await transport.requests
        let refreshRequest = try #require(requests.first { $0.url.path == "/oauth/token" && $0.headers["Content-Type"] == "application/json" })
        #expect(refreshRequest.method == "POST")
        #expect(requests.filter { $0.url.path == "/oauth/token" }.count == 2)

        let stored = try storedState(directory)
        let profile = try #require(stored.activeProfile)
        #expect(profile.status == .connected)
        #expect(profile.credentials?.accessToken == refreshed)
        #expect(profile.credentials?.refreshToken == "refreshed-refresh-token-1")
        #expect(profile.pendingRefresh == nil)
        #expect(profile.scopes == ChatGPTAuthConfiguration.requestedScopes.split(whereSeparator: \.isWhitespace).map(String.init))
        let expiresAt = try #require(profile.credentials?.expiresAt)
        #expect(abs(expiresAt - (clock.now.timeIntervalSince1970 + 86_400)) < 0.001)
        let refreshedSession = try await auth.session()
        #expect(refreshedSession.status == .connected)
        #expect(refreshedSession.email == "test@example.com")
    }

    @Test func forcedRefreshRenewsAFreshToken() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        await transport.setAccessTokenLifetime(86_400)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        let before = try #require(try storedState(directory).activeProfile)
        #expect(try await auth.accessToken() == before.credentials?.accessToken)
        #expect(await transport.jsonRequests(path: "/oauth/token").isEmpty)

        let refreshed = try await auth.accessToken(forceRefresh: true)
        let requests = await transport.jsonRequests(path: "/oauth/token")
        #expect(requests.count == 1)
        #expect(requests.first?["grant_type"] == "refresh_token")
        #expect(requests.first?["refresh_token"] == "refresh-token-1")
        let profile = try #require(try storedState(directory).activeProfile)
        #expect(profile.status == .connected)
        #expect(profile.credentials?.accessToken == refreshed)
        #expect(profile.credentials?.refreshToken == "refreshed-refresh-token-1")
        #expect(try await auth.accessToken() == refreshed)
    }

    @Test func refreshWithoutIDTokenOrRotationKeepsBindingAndCredentials() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        await transport.setAccessTokenLifetime(120)
        await transport.setIncludeIDTokenOnRefresh(false)
        await transport.setIncludeRefreshTokenOnRefresh(false)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        let before = try #require(try storedState(directory).activeProfile)
        await transport.setAccessTokenLifetime(86_400)
        let refreshed = try await auth.accessToken()
        #expect(refreshed != before.credentials?.accessToken)

        let profile = try #require(try storedState(directory).activeProfile)
        #expect(profile.status == .connected)
        #expect(profile.credentials?.accessToken == refreshed)
        #expect(profile.credentials?.refreshToken == before.credentials?.refreshToken)
        #expect(profile.idToken == before.idToken)
        #expect(profile.pendingRefresh == nil)
        let refreshRequests = await transport.jsonRequests(path: "/oauth/token")
        #expect(refreshRequests.count == 1)
    }

    @Test func invalidRefreshRequiresSignInAgain() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        await transport.setAccessTokenLifetime(120)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        _ = try await auth.signIn()
        await transport.setFailNextRefresh(true)
        do {
            _ = try await auth.accessToken()
            Issue.record("Expected reauthentication required")
        } catch let error as ChatGPTAuthError {
            #expect(error.code == .reauthenticationRequired)
        }
        let reauthSession = try await auth.session()
        #expect(reauthSession.status == .reauthRequired)
        let stored = try storedState(directory)
        let profile = try #require(stored.activeProfile)
        #expect(profile.status == .reauthRequired)
        #expect(profile.credentials == nil)
        #expect(profile.pendingRefresh == nil)
        #expect(profile.clientId == ChatGPTAuthConfiguration.clientID)
        #expect(profile.subject == "user-1")
    }

    @Test func invalidGrantSignInFailsWithoutRetryingOrStoring() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        await transport.setFailNextCodeExchange(true)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser)

        do {
            _ = try await auth.signIn()
            Issue.record("Expected invalid grant")
        } catch let error as ChatGPTAuthError {
            #expect(error.code == .invalidGrant)
        }
        let authorizations = await browser.authorizationURLs()
        #expect(authorizations.count == 1)
        let forms = await transport.formRequests(path: "/oauth/token")
        #expect(forms.count == 1)
        #expect(!FileManager.default.fileExists(atPath: directory.appendingPathComponent("chatgpt-auth.json").path))
        let session = try await auth.session()
        #expect(session.status == .disconnected)
    }

    @Test func portFallbackUsesNextConfiguredPort() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let occupied = try ChatGPTLoopbackServer(port: 0, expectedState: "occupied")
        defer { occupied.cancel() }
        let auth = makeAuth(directory: directory, transport: transport, browser: browser, redirectPorts: [occupied.port, 0])

        let session = try await auth.signIn()
        #expect(session.status == .connected)
        let authorizations = await browser.authorizationURLs()
        let authorizationURL = try #require(authorizations.first)
        let redirectURI = try #require(queryParameters(authorizationURL)["redirect_uri"])
        let redirectURL = try #require(URL(string: redirectURI))
        #expect(redirectURL.port != nil)
        #expect(redirectURL.port != Int(occupied.port))
    }

    @Test func olderSchemaVersionIsIgnored() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let browser = FakeBrowser(transport: transport)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let legacy: [String: Any] = [
            "version": 2,
            "activeProfileId": "legacy-profile",
            "profiles": [[
                "id": "legacy-profile",
                "label": "old@example.com",
                "clientId": "legacy-client",
                "status": "connected",
                "scopes": ["openid"],
                "savedAt": "2026-12-15T00:00:00Z",
                "credentials": ["accessToken": "old-token", "refreshToken": "old-refresh", "expiresAt": 1_900_000_000.0],
            ]],
        ]
        let legacyFile = directory.appendingPathComponent("chatgpt-auth.json")
        let legacyData = try JSONSerialization.data(withJSONObject: legacy, options: [.sortedKeys])
        try legacyData.write(to: legacyFile)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: legacyFile.path)

        let auth = makeAuth(directory: directory, transport: transport, browser: browser)
        let before = try await auth.session()
        #expect(before.status == .disconnected)

        let session = try await auth.signIn()
        #expect(session.status == .connected)
        let stored = try storedState(directory)
        #expect(stored.version == StoredState.currentVersion)
        #expect(stored.profiles.count == 1)
        #expect(stored.activeProfile?.id != "legacy-profile")
        #expect(stored.activeProfile?.clientId == ChatGPTAuthConfiguration.clientID)
    }

    @Test func cancellingSignInStopsThePendingListener() async throws {
        let key = try TestRSAKey()
        let transport = MockOAuthTransport(key: key, clock: clock)
        let directory = makeTestDirectory()
        defer { removeTestDirectory(directory) }
        let auth = ChatGPTAuth(
            configuration: ChatGPTAuthConfiguration(redirectPorts: [0], storageDirectory: directory),
            transport: transport,
            openBrowser: { _ in },
            now: { [clock] in clock.now }
        )
        let signingIn = Task { try await auth.signIn() }
        try await Task.sleep(nanoseconds: 500_000_000)
        await auth.cancelSignIn()
        do {
            _ = try await signingIn.value
            Issue.record("Expected cancelled sign-in")
        } catch let error as ChatGPTAuthError {
            #expect(error.code == .cancelled)
        }
        #expect(!FileManager.default.fileExists(atPath: directory.appendingPathComponent("chatgpt-auth.json").path))
    }
}

@Suite("ChatGPT ID token")
struct ChatGPTIDTokenTests {
    private let clock = TestClock()

    @Test func verifiesSignedIDTokenAndRejectsInvalidClaims() throws {
        let key = try TestRSAKey()
        let verifier = ChatGPTIDTokenVerifier()
        let now = clock.now
        let token = try key.makeIDToken(
            audience: "iapp_test",
            subject: "user-1",
            nonce: "nonce-1",
            email: "person@example.com",
            name: "Person",
            planType: "plus",
            issuedAt: now.addingTimeInterval(-5),
            expiresAt: now.addingTimeInterval(300)
        )
        let identity = try verifier.verify(
            idToken: token,
            expectedAudience: "iapp_test",
            expectedIssuer: "https://auth.openai.com",
            expectedNonce: "nonce-1",
            keys: [key.jwk],
            now: now
        )
        #expect(identity.subject == "user-1")
        #expect(identity.email == "person@example.com")
        #expect(identity.name == "Person")
        #expect(identity.planType == "plus")

        func expectInvalid(nonce: String? = "nonce-1", audience: String = "iapp_test", token: String = token) {
            do {
                _ = try verifier.verify(
                    idToken: token,
                    expectedAudience: audience,
                    expectedIssuer: "https://auth.openai.com",
                    expectedNonce: nonce,
                    keys: [key.jwk],
                    now: now
                )
                Issue.record("Accepted an invalid ID token")
            } catch let error as ChatGPTAuthError {
                #expect(error.code == .invalidIDToken)
            } catch {
                Issue.record("Unexpected error: \(error)")
            }
        }
        expectInvalid(nonce: "other-nonce")
        expectInvalid(audience: "other-audience")
        // Change a digit well inside the signature; changing the final base64url character can
        // only alter unused padding bits and decode to the same signature bytes.
        var tampered = Array(token)
        let lastDot = tampered.lastIndex(of: ".") ?? tampered.count
        let target = min(lastDot + 8, tampered.count - 2)
        tampered[target] = tampered[target] == "A" ? "B" : "A"
        expectInvalid(token: String(tampered))

        let expired = try key.makeIDToken(
            audience: "iapp_test",
            subject: "user-1",
            nonce: "nonce-1",
            issuedAt: now.addingTimeInterval(-600),
            expiresAt: now.addingTimeInterval(-30)
        )
        expectInvalid(token: expired)
    }
}

@Suite("ChatGPT loopback callback")
struct ChatGPTLoopbackServerTests {
    @Test func unrelatedRequestsDoNotConsumePendingCallback() async throws {
        let server = try ChatGPTLoopbackServer(port: 0, expectedState: "expected-state")
        let waiting = Task { try await server.wait() }

        let invalid = URL(string: "http://127.0.0.1:\(server.port)/auth/callback?state=wrong&code=bad")!
        let invalidResponse = try await httpGet(invalid)
        #expect(invalidResponse.status == 400)

        let wrongPath = URL(string: "http://127.0.0.1:\(server.port)/other?state=expected-state&code=bad")!
        let wrongPathResponse = try await httpGet(wrongPath)
        #expect(wrongPathResponse.status == 404)

        let valid = URL(string: "http://127.0.0.1:\(server.port)/auth/callback?state=expected-state&code=good-code")!
        let validResponse = try await httpGet(valid)
        #expect(validResponse.status == 200)

        let callback = try await waiting.value
        #expect(callback.code == "good-code")
        #expect(callback.error == nil)
        #expect(!callback.duplicateCode)
    }

    @Test func acceptsCodexOnboardingStateSuffix() async throws {
        let server = try ChatGPTLoopbackServer(port: 0, expectedState: "expected-state")
        let waiting = Task { try await server.wait() }

        let url = URL(string: "http://127.0.0.1:\(server.port)/auth/callback?state=expected-state.onboarding_entrypoint=life_sciences&code=suffix-code")!
        let response = try await httpGet(url)
        #expect(response.status == 200)

        let callback = try await waiting.value
        #expect(callback.code == "suffix-code")
        #expect(callback.error == nil)
    }

    private func httpGet(_ url: URL) async throws -> (status: Int, data: Data) {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.connectionProxyDictionary = [:]
        let session = URLSession(configuration: configuration)
        defer { session.finishTasksAndInvalidate() }
        let (data, response) = try await session.data(from: url)
        return ((response as? HTTPURLResponse)?.statusCode ?? 0, data)
    }
}
