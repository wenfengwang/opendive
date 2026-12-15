import CryptoKit
import Foundation
import Security
@testable import OpenDiveCore

final class TestClock: @unchecked Sendable {
    private let lock = NSLock()
    private var value: Date

    init(_ value: Date = Date(timeIntervalSince1970: 1_800_000_000)) {
        self.value = value
    }

    var now: Date {
        lock.lock()
        defer { lock.unlock() }
        return value
    }

    func advance(_ seconds: TimeInterval) {
        lock.lock()
        value = value.addingTimeInterval(seconds)
        lock.unlock()
    }
}

final class TestRSAKey: @unchecked Sendable {
    let kid: String
    let privateKey: SecKey
    let jwk: JWK

    init(kid: String = "test-key") throws {
        self.kid = kid
        let attributes: [String: Any] = [
            kSecAttrKeyType as String: kSecAttrKeyTypeRSA,
            kSecAttrKeySizeInBits as String: 2048,
        ]
        var error: Unmanaged<CFError>?
        guard let privateKey = SecKeyCreateRandomKey(attributes as CFDictionary, &error) else {
            throw error!.takeRetainedValue()
        }
        guard let publicKey = SecKeyCopyPublicKey(privateKey),
              let der = SecKeyCopyExternalRepresentation(publicKey, &error) as Data? else {
            throw error!.takeRetainedValue()
        }
        let (modulus, exponent) = try Self.parseRSAPublicKey(der)
        self.privateKey = privateKey
        self.jwk = JWK(
            kty: "RSA",
            kid: kid,
            use: "sig",
            alg: "RS256",
            n: Self.base64URL(modulus),
            e: Self.base64URL(exponent),
            x5c: nil
        )
    }

    func makeIDToken(
        issuer: String = "https://auth.openai.com",
        audience: String,
        subject: String,
        nonce: String? = nil,
        email: String? = "test@example.com",
        name: String? = "Test User",
        planType: String? = "pro",
        issuedAt: Date,
        expiresAt: Date
    ) throws -> String {
        var payload: [String: Any] = [
            "iss": issuer,
            "aud": [audience],
            "sub": subject,
            "iat": issuedAt.timeIntervalSince1970,
            "exp": expiresAt.timeIntervalSince1970,
        ]
        if let nonce { payload["nonce"] = nonce }
        if let email { payload["email"] = email }
        if let name { payload["name"] = name }
        if let planType { payload["https://api.openai.com/auth"] = ["chatgpt_plan_type": planType] }
        return try makeJWT(payload: payload, typ: "JWT")
    }

    func makeAccessToken(
        issuer: String = "https://auth.openai.com",
        audience: String = "https://api.openai.com/v1",
        subject: String,
        clientID: String = ChatGPTAuthConfiguration.clientID,
        scopes: [String] = ["openid", "profile", "email", "offline_access"],
        issuedAt: Date,
        expiresAt: Date
    ) throws -> String {
        let payload: [String: Any] = [
            "iss": issuer,
            "aud": [audience],
            "sub": subject,
            "client_id": clientID,
            "scp": scopes,
            "iat": issuedAt.timeIntervalSince1970,
            "exp": expiresAt.timeIntervalSince1970,
        ]
        return try makeJWT(payload: payload, typ: "at+jwt")
    }

    private func makeJWT(payload: [String: Any], typ: String) throws -> String {
        let header: [String: Any] = ["alg": "RS256", "kid": kid, "typ": typ]
        let headerData = try JSONSerialization.data(withJSONObject: header, options: [.sortedKeys])
        let payloadData = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
        let signingInput = Self.base64URL(headerData) + "." + Self.base64URL(payloadData)
        var error: Unmanaged<CFError>?
        guard let signature = SecKeyCreateSignature(privateKey, .rsaSignatureMessagePKCS1v15SHA256, Data(signingInput.utf8) as CFData, &error) as Data? else {
            throw error!.takeRetainedValue()
        }
        return signingInput + "." + Self.base64URL(signature)
    }

    static func base64URL(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    static func pkceChallenge(for verifier: String) -> String {
        base64URL(Data(SHA256.hash(data: Data(verifier.utf8))))
    }

    private struct DERReader {
        let data: Data
        var index = 0

        mutating func byte() -> UInt8? {
            guard index < data.count else { return nil }
            defer { index += 1 }
            return data[index]
        }

        mutating func length() -> Int? {
            guard let first = byte() else { return nil }
            if first & 0x80 == 0 { return Int(first) }
            let count = Int(first & 0x7f)
            guard count > 0, count <= 4 else { return nil }
            var value = 0
            for _ in 0..<count {
                guard let next = byte() else { return nil }
                value = (value << 8) | Int(next)
            }
            return value
        }

        mutating func integer() -> Data? {
            guard byte() == 0x02, let length = length(), length <= data.count - index else { return nil }
            defer { index += length }
            return Data(data[index..<(index + length)])
        }
    }

    private static func parseRSAPublicKey(_ der: Data) throws -> (Data, Data) {
        var reader = DERReader(data: der)
        guard reader.byte() == 0x30, reader.length() != nil,
              let modulus = reader.integer(), let exponent = reader.integer() else {
            throw ChatGPTAuthError(code: .invalidIDToken, message: "Test key could not be parsed.")
        }
        return (modulus, exponent)
    }
}

actor MockOAuthTransport: ChatGPTHTTPTransport {
    let key: TestRSAKey
    let clock: TestClock
    var requests: [ChatGPTHTTPRequest] = []
    private var authorization: [String: String] = [:]
    private var authorizationHistory: [[String: String]] = []
    private var codeExchangeCount = 0
    private var refreshCount = 0
    private var currentRefreshToken = "refresh-token-initial"
    private var currentAccessToken: String?
    var subject = "user-1"
    var nextSubject: String?
    var failNextCodeExchange = false
    var failNextRefresh = false
    var revocationStatus = 200
    var accessTokenLifetime: TimeInterval = 86_400
    var includeIDTokenOnRefresh = true
    var includeRefreshTokenOnRefresh = true

    init(key: TestRSAKey, clock: TestClock) {
        self.key = key
        self.clock = clock
    }

    func recordAuthorization(_ parameters: [String: String]) {
        authorization = parameters
        authorizationHistory.append(parameters)
    }

    func authorizationParameters() -> [[String: String]] { authorizationHistory }

    func setNextSubject(_ value: String?) { nextSubject = value }
    func setFailNextCodeExchange(_ value: Bool) { failNextCodeExchange = value }
    func setFailNextRefresh(_ value: Bool) { failNextRefresh = value }
    func setAccessTokenLifetime(_ value: TimeInterval) { accessTokenLifetime = value }
    func setIncludeIDTokenOnRefresh(_ value: Bool) { includeIDTokenOnRefresh = value }
    func setIncludeRefreshTokenOnRefresh(_ value: Bool) { includeRefreshTokenOnRefresh = value }
    func setRevocationStatus(_ value: Int) { revocationStatus = value }

    func formRequests(path: String, method: String = "POST") -> [[String: String]] {
        requests
            .filter { $0.url.path == path && $0.method == method }
            .compactMap { request in request.body.map { Self.parseForm($0) } }
    }

    func jsonRequests(path: String, method: String = "POST") -> [[String: String]] {
        requests
            .filter { $0.url.path == path && $0.method == method }
            .compactMap { request in
                guard let body = request.body,
                      let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { return nil }
                var fields: [String: String] = [:]
                for (name, value) in object {
                    if let string = value as? String {
                        fields[name] = string
                    } else if let number = value as? NSNumber {
                        fields[name] = number.stringValue
                    } else {
                        fields[name] = String(describing: value)
                    }
                }
                return fields
            }
    }

    func send(_ request: ChatGPTHTTPRequest) async throws -> ChatGPTHTTPResponse {
        requests.append(request)
        switch request.url.path {
        case "/.well-known/openid-configuration":
            return Self.jsonResponse([
                "issuer": "https://auth.openai.com",
                "jwks_uri": "https://auth.openai.com/.well-known/jwks.json",
            ])
        case "/.well-known/jwks.json":
            return Self.jsonResponse(["keys": [[
                "kty": key.jwk.kty ?? "RSA",
                "kid": key.jwk.kid ?? "test-key",
                "use": key.jwk.use ?? "sig",
                "alg": key.jwk.alg ?? "RS256",
                "n": key.jwk.n ?? "",
                "e": key.jwk.e ?? "",
            ]]])
        case "/oauth/token":
            guard request.method == "POST", let body = request.body else {
                return Self.errorResponse(status: 400, code: "invalid_request")
            }
            if request.headers["Content-Type"]?.hasPrefix("application/json") == true {
                guard let fields = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] else {
                    return Self.errorResponse(status: 400, code: "invalid_request")
                }
                return refreshResponse(for: fields)
            }
            return codeExchangeResponse(for: Self.parseForm(body))
        case "/oauth/revoke":
            return ChatGPTHTTPResponse(status: revocationStatus, headers: ["Content-Type": "application/json"], body: Data())
        default:
            return ChatGPTHTTPResponse(status: 404, headers: [:], body: Data())
        }
    }

    private func codeExchangeResponse(for fields: [String: String]) -> ChatGPTHTTPResponse {
        codeExchangeCount += 1
        guard fields["client_id"] == ChatGPTAuthConfiguration.clientID,
              fields["code"] == "test-code",
              fields["redirect_uri"] == authorization["redirect_uri"],
              let verifier = fields["code_verifier"],
              TestRSAKey.pkceChallenge(for: verifier) == authorization["code_challenge"],
              fields["resource"] == nil else {
            return Self.errorResponse(status: 400, code: "invalid_request")
        }
        if failNextCodeExchange {
            failNextCodeExchange = false
            return Self.errorResponse(status: 400, code: "invalid_grant")
        }
        let now = clock.now
        let subject = nextSubject ?? self.subject
        currentRefreshToken = "refresh-token-\(codeExchangeCount)"
        guard let accessToken = try? key.makeAccessToken(
            subject: subject,
            scopes: Self.requestedScopes,
            issuedAt: now,
            expiresAt: now.addingTimeInterval(accessTokenLifetime)
        ),
        let idToken = try? key.makeIDToken(
            audience: ChatGPTAuthConfiguration.clientID,
            subject: subject,
            email: "test@example.com",
            name: "Test User",
            planType: "pro",
            issuedAt: now.addingTimeInterval(-10),
            expiresAt: now.addingTimeInterval(3600)
        ) else {
            return Self.errorResponse(status: 500, code: "invalid_token")
        }
        currentAccessToken = accessToken
        return Self.jsonResponse([
            "id_token": idToken,
            "access_token": accessToken,
            "refresh_token": currentRefreshToken,
        ])
    }

    private func refreshResponse(for fields: [String: Any]) -> ChatGPTHTTPResponse {
        refreshCount += 1
        guard fields["grant_type"] as? String == "refresh_token",
              fields["client_id"] as? String == ChatGPTAuthConfiguration.clientID,
              fields["refresh_token"] as? String == currentRefreshToken,
              fields["refresh_reason"] as? String == "proactive_expiry" else {
            return Self.errorResponse(status: 400, code: "invalid_request")
        }
        if failNextRefresh {
            failNextRefresh = false
            return Self.errorResponse(status: 400, code: "invalid_grant")
        }
        let now = clock.now
        let subject = nextSubject ?? self.subject
        let nextRefreshToken = "refreshed-refresh-token-\(refreshCount)"
        guard let accessToken = try? key.makeAccessToken(
            subject: subject,
            scopes: Self.requestedScopes,
            issuedAt: now,
            expiresAt: now.addingTimeInterval(accessTokenLifetime)
        ) else {
            return Self.errorResponse(status: 500, code: "invalid_token")
        }
        currentAccessToken = accessToken
        var response: [String: Any] = ["access_token": accessToken]
        if includeRefreshTokenOnRefresh {
            currentRefreshToken = nextRefreshToken
            response["refresh_token"] = nextRefreshToken
        }
        if includeIDTokenOnRefresh {
            guard let idToken = try? key.makeIDToken(
                audience: ChatGPTAuthConfiguration.clientID,
                subject: subject,
                email: "test@example.com",
                name: "Test User",
                planType: "pro",
                issuedAt: now.addingTimeInterval(-10),
                expiresAt: now.addingTimeInterval(3600)
            ) else {
                return Self.errorResponse(status: 500, code: "invalid_token")
            }
            response["id_token"] = idToken
        }
        return Self.jsonResponse(response)
    }

    private static let requestedScopes: [String] = ChatGPTAuthConfiguration.requestedScopes.split(whereSeparator: \.isWhitespace).map(String.init)

    private static func jsonResponse(_ object: [String: Any], status: Int = 200) -> ChatGPTHTTPResponse {
        let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data()
        return ChatGPTHTTPResponse(status: status, headers: ["Content-Type": "application/json"], body: data)
    }

    private static func errorResponse(status: Int, code: String) -> ChatGPTHTTPResponse {
        jsonResponse(["error": code], status: status)
    }

    static func parseForm(_ data: Data) -> [String: String] {
        var result: [String: String] = [:]
        let text = String(decoding: data, as: UTF8.self)
        for pair in text.split(separator: "&", omittingEmptySubsequences: true) {
            let parts = pair.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            let name = String(parts[0]).replacingOccurrences(of: "+", with: " ").removingPercentEncoding ?? String(parts[0])
            let value = parts.count > 1 ? String(parts[1]).replacingOccurrences(of: "+", with: " ").removingPercentEncoding ?? String(parts[1]) : ""
            result[name] = value
        }
        return result
    }
}

actor FakeBrowser {
    let transport: MockOAuthTransport
    let code: String
    var authorizations: [URL] = []
    var callbacks: [URL] = []
    var callbackStateSuffix: String?

    init(transport: MockOAuthTransport, code: String = "test-code") {
        self.transport = transport
        self.code = code
    }

    func setCallbackStateSuffix(_ value: String?) { callbackStateSuffix = value }

    func open(_ url: URL) async throws {
        authorizations.append(url)
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        var parameters: [String: String] = [:]
        for item in items {
            if let value = item.value { parameters[item.name] = value }
        }
        await transport.recordAuthorization(parameters)
        guard let redirect = parameters["redirect_uri"], let redirectURL = URL(string: redirect),
              let state = parameters["state"] else {
            throw ChatGPTAuthError(code: .invalidTokenResponse, message: "Test browser could not parse the authorization URL.")
        }
        var components = URLComponents(url: redirectURL, resolvingAgainstBaseURL: false)!
        components.queryItems = [
            URLQueryItem(name: "state", value: state + (callbackStateSuffix ?? "")),
            URLQueryItem(name: "code", value: code),
        ]
        guard let callbackURL = components.url else {
            throw ChatGPTAuthError(code: .invalidTokenResponse, message: "Test browser could not build the callback URL.")
        }
        callbacks.append(callbackURL)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.connectionProxyDictionary = [:]
        let session = URLSession(configuration: configuration)
        defer { session.finishTasksAndInvalidate() }
        let (_, response) = try await session.data(from: callbackURL)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw ChatGPTAuthError(code: .accessDenied, message: "Test callback was rejected.")
        }
    }

    func authorizationURLs() -> [URL] { authorizations }
    func callbackURLs() -> [URL] { callbacks }
}

func queryParameters(_ url: URL) -> [String: String] {
    var result: [String: String] = [:]
    for item in URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? [] {
        if let value = item.value { result[item.name] = value }
    }
    return result
}

func makeTestDirectory() -> URL {
    FileManager.default.temporaryDirectory.appendingPathComponent("OpenDiveChatGPTTests-\(UUID().uuidString)", isDirectory: true)
}

func removeTestDirectory(_ url: URL) {
    try? FileManager.default.removeItem(at: url)
}
