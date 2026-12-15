import AppKit
import OpenDiveCore

/// The apps `open_app` can open: running apps first, then everything in the usual application
/// folders. Folder scans run off the main thread and are cached for a minute.
actor InstalledApps {
    static let cacheLifetime: TimeInterval = 60

    private var cached: [AppCandidate] = []
    private var scannedAt: Date?

    /// Running apps followed by installed ones, best places first so they win ties.
    @MainActor
    func candidates(refresh: Bool) async -> [AppCandidate] {
        let running = Self.runningApps()
        let installed = await installed(refresh: refresh)
        return running + installed
    }

    private func installed(refresh: Bool) -> [AppCandidate] {
        if !refresh, let scannedAt, Date().timeIntervalSince(scannedAt) < Self.cacheLifetime {
            return cached
        }
        cached = Self.scan()
        scannedAt = Date()
        return cached
    }

    @MainActor
    private static func runningApps() -> [AppCandidate] {
        NSWorkspace.shared.runningApplications.compactMap { app in
            guard app.activationPolicy == .regular, let url = app.bundleURL else { return nil }
            let names = [app.localizedName, url.deletingPathExtension().lastPathComponent].compactMap { $0 }
            return AppCandidate(names: names, path: url.path)
        }
    }

    private static var folders: [(url: URL, depth: Int)] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        return [
            (URL(fileURLWithPath: "/Applications"), 2),
            (URL(fileURLWithPath: "/System/Applications"), 2),
            (home.appendingPathComponent("Applications"), 2),
            (URL(fileURLWithPath: "/System/Library/CoreServices"), 1),
        ]
    }

    private static func scan() -> [AppCandidate] {
        var seen = Set<String>()
        var result: [AppCandidate] = []
        for folder in folders {
            for url in apps(in: folder.url, depth: folder.depth) where seen.insert(url.path).inserted {
                result.append(AppCandidate(names: names(of: url), path: url.path))
            }
        }
        return result
    }

    private static func apps(in folder: URL, depth: Int) -> [URL] {
        guard depth > 0,
              let items = try? FileManager.default.contentsOfDirectory(
                  at: folder, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])
        else { return [] }
        var found: [URL] = []
        for item in items.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
            if item.pathExtension == "app" {
                found.append(item)
            } else if (try? item.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
                found.append(contentsOf: apps(in: item, depth: depth - 1))
            }
        }
        return found
    }

    /// File name, the localized name Finder shows, and the bundle's own names.
    private static func names(of url: URL) -> [String] {
        var names = [url.deletingPathExtension().lastPathComponent, FileManager.default.displayName(atPath: url.path)]
        if let info = Bundle(url: url)?.infoDictionary {
            for key in ["CFBundleDisplayName", "CFBundleName"] {
                if let name = info[key] as? String { names.append(name) }
            }
        }
        var unique = Set<String>()
        return names.filter { !$0.isEmpty && unique.insert($0).inserted }
    }
}
