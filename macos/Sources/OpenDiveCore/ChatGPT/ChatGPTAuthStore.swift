import Darwin
import Foundation

struct StoredIdentity: Codable, Sendable, Equatable {
    var name: String?
    var email: String?
}

struct StoredCredentials: Codable, Sendable, Equatable {
    var accessToken: String
    var refreshToken: String?
    var expiresAt: Double
}

struct PendingRefresh: Codable, Sendable, Equatable {
    var credentials: StoredCredentials
    var scopes: [String]
    var idToken: String?
    var receivedAt: Double
}

struct StoredProfile: Codable, Sendable, Equatable {
    enum Status: String, Codable, Sendable {
        case connected
        case disconnected
        case reauthRequired
    }

    var id: String
    var label: String
    var clientId: String
    var status: Status
    var scopes: [String]
    var savedAt: String
    var subject: String?
    var identity: StoredIdentity?
    var planType: String?
    var idToken: String?
    var credentials: StoredCredentials?
    var pendingRefresh: PendingRefresh?
}

struct StoredState: Codable, Sendable, Equatable {
    static let currentVersion = 3

    var version: Int = StoredState.currentVersion
    var activeProfileId: String?
    var profiles: [StoredProfile] = []

    var activeProfile: StoredProfile? {
        profiles.first { $0.id == activeProfileId }
    }
}

struct ChatGPTAuthStore: Sendable {
    let directory: URL
    private static let maxFileBytes = 4 * 1024 * 1024

    init(directory: URL) {
        self.directory = directory
    }

    func loadState() throws -> StoredState? {
        let path = directory.appendingPathComponent("chatgpt-auth.json")
        guard let data = try readPrivateFile(path) else { return nil }
        struct VersionProbe: Decodable { let version: Int? }
        guard let probe = try? JSONDecoder().decode(VersionProbe.self, from: data), let version = probe.version else {
            throw ChatGPTAuthError(code: .storageFailed, message: "Saved ChatGPT credentials could not be read. Restore the credential file before signing in.")
        }
        // Older schema versions are ignored.
        if version < StoredState.currentVersion { return nil }
        guard version == StoredState.currentVersion else {
            throw ChatGPTAuthError(code: .storageFailed, message: "Saved ChatGPT credentials could not be read. Restore the credential file before signing in.")
        }
        do {
            let state = try JSONDecoder().decode(StoredState.self, from: data)
            try validate(state)
            return state
        } catch let error as ChatGPTAuthError {
            throw error
        } catch {
            throw ChatGPTAuthError(code: .storageFailed, message: "Saved ChatGPT credentials could not be read. Restore the credential file before signing in.")
        }
    }

    func saveState(_ state: StoredState) throws {
        try validate(state)
        let data = try JSONEncoder().encode(state)
        try writePrivateFile(data, to: directory.appendingPathComponent("chatgpt-auth.json"))
    }

    private func validate(_ state: StoredState) throws {
        let invalid = ChatGPTAuthError(code: .storageFailed, message: "Saved ChatGPT credentials could not be read. Restore the credential file before signing in.")
        guard state.version == StoredState.currentVersion else { throw invalid }
        var ids = Set<String>()
        for profile in state.profiles {
            guard profile.id.range(of: "^[A-Za-z0-9-]{1,100}$", options: .regularExpression) != nil,
                  profile.clientId == ChatGPTAuthConfiguration.clientID,
                  !profile.label.isEmpty, profile.label.count <= 120,
                  profile.savedAt.count <= 64,
                  profile.subject == nil || !(profile.subject ?? "").isEmpty,
                  profile.idToken == nil || !(profile.idToken ?? "").isEmpty,
                  ids.insert(profile.id).inserted else { throw invalid }
            if profile.status == .connected, profile.scopes.isEmpty { throw invalid }
            if let credentials = profile.credentials {
                guard !credentials.accessToken.isEmpty,
                      credentials.refreshToken == nil || !(credentials.refreshToken ?? "").isEmpty,
                      credentials.expiresAt.isFinite else { throw invalid }
            }
            if let pending = profile.pendingRefresh {
                guard profile.status == .connected, profile.credentials != nil,
                      !pending.scopes.isEmpty,
                      pending.receivedAt.isFinite,
                      !pending.credentials.accessToken.isEmpty,
                      !(pending.credentials.refreshToken ?? "").isEmpty,
                      pending.credentials.expiresAt.isFinite,
                      pending.idToken == nil || !(pending.idToken ?? "").isEmpty else { throw invalid }
            }
        }
        if let active = state.activeProfileId, !state.profiles.contains(where: { $0.id == active }) {
            throw invalid
        }
    }

    private func readPrivateFile(_ path: URL) throws -> Data? {
        let fd = path.path.withCString { open($0, O_RDONLY | O_NOFOLLOW) }
        if fd < 0 {
            if errno == ENOENT { return nil }
            throw ChatGPTAuthError(code: .storageUnsafe, message: "Saved ChatGPT credentials must be a private, owner-only file.")
        }
        defer { close(fd) }
        var info = stat()
        guard fstat(fd, &info) == 0,
              (info.st_mode & S_IFMT) == S_IFREG,
              info.st_size >= 0,
              Int64(info.st_size) <= Int64(Self.maxFileBytes),
              info.st_uid == getuid(),
              (info.st_mode & 0o077) == 0 else {
            throw ChatGPTAuthError(code: .storageUnsafe, message: "Saved ChatGPT credentials must be a private, owner-only file.")
        }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 16 * 1024)
        while true {
            let count = buffer.withUnsafeMutableBytes { read(fd, $0.baseAddress, $0.count) }
            if count > 0 {
                data.append(contentsOf: buffer[0..<count])
                if data.count > Self.maxFileBytes { throw ChatGPTAuthError(code: .storageUnsafe, message: "Saved ChatGPT credentials are too large.") }
            } else if count == 0 {
                return data
            } else if errno == EINTR {
                continue
            } else {
                throw ChatGPTAuthError(code: .storageFailed, message: "Saved ChatGPT credentials could not be read. Check the app's storage permissions.")
            }
        }
    }

    private func writePrivateFile(_ data: Data, to path: URL) throws {
        do {
            try ensureDirectory()
        } catch let error as ChatGPTAuthError {
            throw error
        } catch {
            throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
        }
        let temporary = directory.appendingPathComponent(".\(path.lastPathComponent).\(UUID().uuidString).tmp")
        let fd = temporary.path.withCString { open($0, O_WRONLY | O_CREAT | O_EXCL, 0o600) }
        guard fd >= 0 else {
            throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
        }
        var written = false
        defer {
            close(fd)
            if !written { unlink(temporary.path) }
        }
        do {
            var offset = 0
            while offset < data.count {
                let count = data.withUnsafeBytes { raw -> Int in
                    let base = raw.baseAddress!.advanced(by: offset)
                    return write(fd, base, data.count - offset)
                }
                if count > 0 {
                    offset += count
                } else if count < 0 && errno == EINTR {
                    continue
                } else {
                    throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
                }
            }
            guard fsync(fd) == 0 else {
                throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
            }
        }
        guard rename(temporary.path, path.path) == 0 else {
            throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
        }
        written = true
        let dir = directory.path.withCString { open($0, O_RDONLY) }
        if dir >= 0 {
            fsync(dir)
            close(dir)
        }
    }

    private func ensureDirectory() throws {
        var info = stat()
        if lstat(directory.path, &info) == 0 {
            guard (info.st_mode & S_IFMT) == S_IFDIR, info.st_uid == getuid() else {
                throw ChatGPTAuthError(code: .storageUnsafe, message: "ChatGPT storage must be a private directory owned by you.")
            }
        } else if errno == ENOENT {
            do {
                try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            } catch {
                throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
            }
            guard lstat(directory.path, &info) == 0, (info.st_mode & S_IFMT) == S_IFDIR, info.st_uid == getuid() else {
                throw ChatGPTAuthError(code: .storageUnsafe, message: "ChatGPT storage must be a private directory owned by you.")
            }
        } else {
            throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
        }
        guard chmod(directory.path, 0o700) == 0 else {
            throw ChatGPTAuthError(code: .storageFailed, message: "ChatGPT credentials could not be saved securely. Check the app's storage permissions.")
        }
    }
}
