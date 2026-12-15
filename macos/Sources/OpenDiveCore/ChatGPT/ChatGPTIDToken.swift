import Foundation
import Security

struct JWKSet: Decodable, Sendable {
    let keys: [JWK]
}

struct JWK: Decodable, Sendable {
    let kty: String?
    let kid: String?
    let use: String?
    let alg: String?
    let n: String?
    let e: String?
    let x5c: [String]?
}

struct VerifiedChatGPTIdentity: Sendable, Equatable {
    let subject: String
    let email: String?
    let name: String?
    let planType: String?
}

struct ChatGPTIDTokenVerifier: Sendable {
    static let clockTolerance: TimeInterval = 5

    func verify(
        idToken: String,
        expectedAudience: String,
        expectedIssuer: String,
        expectedNonce: String?,
        keys: [JWK],
        now: Date = Date()
    ) throws -> VerifiedChatGPTIdentity {
        let invalid = ChatGPTAuthError(code: .invalidIDToken, message: "The ChatGPT identity could not be verified. Please sign in again.")
        let parts = idToken.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 3, parts.allSatisfy({ !$0.isEmpty }),
              let headerData = Self.decodeBase64URL(String(parts[0])),
              let payloadData = Self.decodeBase64URL(String(parts[1])),
              let signature = Self.decodeBase64URL(String(parts[2])),
              let header = try? JSONDecoder().decode(Header.self, from: headerData),
              header.alg == "RS256",
              let key = try? Self.publicKey(for: header, keys: keys),
              let payload = try? JSONDecoder().decode(Payload.self, from: payloadData) else {
            throw invalid
        }
        let signed = Data("\(parts[0]).\(parts[1])".utf8)
        var verificationError: Unmanaged<CFError>?
        guard SecKeyVerifySignature(key, .rsaSignatureMessagePKCS1v15SHA256, signed as CFData, signature as CFData, &verificationError) else {
            throw invalid
        }
        let timestamp = now.timeIntervalSince1970
        guard let subject = payload.sub, !subject.isEmpty,
              payload.iss == expectedIssuer,
              payload.aud?.contains(expectedAudience) == true,
              payload.exp != nil, payload.iat != nil else {
            throw invalid
        }
        if let azp = payload.azp, azp != expectedAudience { throw invalid }
        if let aud = payload.aud, aud.count > 1, payload.azp != expectedAudience { throw invalid }
        guard let exp = payload.exp, timestamp <= exp + Self.clockTolerance,
              let iat = payload.iat, iat <= timestamp + Self.clockTolerance else {
            throw invalid
        }
        if let nbf = payload.nbf, timestamp + Self.clockTolerance < nbf { throw invalid }
        if let expectedNonce {
            guard payload.nonce == expectedNonce else { throw invalid }
        }
        return VerifiedChatGPTIdentity(
            subject: subject,
            email: payload.email ?? payload.profile?.email,
            name: payload.name,
            planType: payload.auth?.chatgptPlanType
        )
    }

    private struct Header: Decodable {
        let alg: String?
        let kid: String?
    }

    private struct Payload: Decodable {
        let iss: String?
        let aud: Audience?
        let exp: Double?
        let iat: Double?
        let nbf: Double?
        let sub: String?
        let nonce: String?
        let azp: String?
        let email: String?
        let name: String?
        let profile: Profile?
        let auth: Auth?

        enum CodingKeys: String, CodingKey {
            case iss, aud, exp, iat, nbf, sub, nonce, azp, email, name
            case profile = "https://api.openai.com/profile"
            case auth = "https://api.openai.com/auth"
        }
    }

    private struct Profile: Decodable {
        let email: String?
    }

    private struct Auth: Decodable {
        let chatgptPlanType: String?

        enum CodingKeys: String, CodingKey {
            case chatgptPlanType = "chatgpt_plan_type"
        }
    }

    private enum Audience: Decodable {
        case one(String)
        case many([String])

        init(from decoder: Decoder) throws {
            let container = try decoder.singleValueContainer()
            if let value = try? container.decode(String.self) {
                self = .one(value)
            } else {
                self = .many(try container.decode([String].self))
            }
        }

        var values: [String] {
            switch self {
            case .one(let value): [value]
            case .many(let values): values
            }
        }

        var count: Int { values.count }
        func contains(_ value: String) -> Bool { values.contains(value) }
    }

    static func decodeBase64URL(_ value: String) -> Data? {
        var normalized = value.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        normalized += String(repeating: "=", count: (4 - normalized.count % 4) % 4)
        return Data(base64Encoded: normalized)
    }

    private static func publicKey(for header: Header, keys: [JWK]) throws -> SecKey {
        let candidates: [JWK]
        if let kid = header.kid {
            candidates = keys.filter { $0.kid == kid }
        } else {
            candidates = keys
        }
        guard !candidates.isEmpty else {
            throw ChatGPTAuthError(code: .identityVerificationUnavailable, message: "ChatGPT identity verification is temporarily unavailable. Your connection has been preserved. Try again shortly.", retryable: true)
        }
        for key in candidates {
            if let kty = key.kty, kty != "RSA" { continue }
            if let use = key.use, use != "sig" { continue }
            if let alg = key.alg, alg != "RS256" { continue }
            if let n = key.n, let e = key.e,
               let modulus = decodeBase64URL(n), let exponent = decodeBase64URL(e),
               let secKey = rsaPublicKey(modulus: modulus, exponent: exponent) {
                return secKey
            }
            if let chain = key.x5c, let first = chain.first,
               let der = Data(base64Encoded: first),
               let certificate = SecCertificateCreateWithData(nil, der as CFData),
               let secKey = SecCertificateCopyKey(certificate) {
                return secKey
            }
        }
        throw ChatGPTAuthError(code: .identityVerificationUnavailable, message: "ChatGPT identity verification is temporarily unavailable. Your connection has been preserved. Try again shortly.", retryable: true)
    }

    private static func rsaPublicKey(modulus: Data, exponent: Data) -> SecKey? {
        let body = derInteger(modulus) + derInteger(exponent)
        let der = Data([0x30]) + derLength(body.count) + body
        let attributes: [String: Any] = [
            kSecAttrKeyType as String: kSecAttrKeyTypeRSA,
            kSecAttrKeyClass as String: kSecAttrKeyClassPublic,
        ]
        var error: Unmanaged<CFError>?
        return SecKeyCreateWithData(der as CFData, attributes as CFDictionary, &error)
    }

    private static func derInteger(_ input: Data) -> Data {
        var bytes = [UInt8](input)
        while bytes.count > 1 && bytes.first == 0 { bytes.removeFirst() }
        if bytes.isEmpty { bytes = [0] }
        if let first = bytes.first, first & 0x80 != 0 { bytes.insert(0, at: 0) }
        return Data([0x02]) + derLength(bytes.count) + Data(bytes)
    }

    private static func derLength(_ count: Int) -> Data {
        if count < 128 { return Data([UInt8(count)]) }
        var value = count
        var bytes: [UInt8] = []
        while value > 0 {
            bytes.insert(UInt8(value & 0xff), at: 0)
            value >>= 8
        }
        return Data([0x80 | UInt8(bytes.count)] + bytes)
    }
}
