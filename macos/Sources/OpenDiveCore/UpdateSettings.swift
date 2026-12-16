import Foundation

public struct UpdateSettings: Sendable {
    public let canCheckForUpdates: Bool

    public init(info: [String: Any]) {
        guard let key = info["SUPublicEDKey"] as? String, let data = Data(base64Encoded: key) else {
            canCheckForUpdates = false
            return
        }
        canCheckForUpdates = data.count == 32
    }
}
