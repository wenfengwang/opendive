import Foundation
import Security

enum SettingsKeychain {
    private static func query(_ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "ai.opendive.mac.magpie-gateway",
            kSecAttrAccount as String: account,
        ]
    }

    static func read(_ account: String) throws -> String? {
        var request = query(account)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data, let key = String(data: data, encoding: .utf8)
        else { throw AccessError() }
        return key
    }

    static func store(_ account: String, _ key: String?) throws {
        var request = query(account)
        guard let key else {
            let status = SecItemDelete(request as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw AccessError() }
            return
        }
        let value = Data(key.utf8)
        let update = [kSecValueData as String: value]
        var status = SecItemUpdate(request as CFDictionary, update as CFDictionary)
        if status == errSecItemNotFound {
            request[kSecValueData as String] = value
            request[kSecAttrLabel as String] = "OpenDive gateway"
            status = SecItemAdd(request as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw AccessError() }
    }

    struct AccessError: LocalizedError {
        var errorDescription: String? {
            "OpenDive couldn’t access the gateway key. Unlock your login keychain and try again."
        }
    }
}
