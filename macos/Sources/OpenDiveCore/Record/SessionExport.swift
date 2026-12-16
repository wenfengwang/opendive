import Foundation

public enum SessionExport {
    public struct Failure: LocalizedError {
        public var errorDescription: String? { "Could not create the zip file." }
    }

    /// Packs a session folder into a zip file, leaving out `audio` and `frames` when asked.
    public static func zip(_ directory: URL, to destination: URL, withoutMedia: Bool) throws {
        let manager = FileManager.default
        let staging = manager.temporaryDirectory.appendingPathComponent("opendive-export-\(UUID().uuidString)")
        defer { try? manager.removeItem(at: staging) }
        let copy = staging.appendingPathComponent(directory.lastPathComponent)
        try manager.createDirectory(at: staging, withIntermediateDirectories: true)
        try manager.copyItem(at: directory, to: copy)
        if withoutMedia {
            for folder in ["audio", "frames"] { try? manager.removeItem(at: copy.appendingPathComponent(folder)) }
        }
        try? manager.removeItem(at: destination)
        let ditto = Process()
        ditto.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
        ditto.arguments = ["-c", "-k", "--norsrc", "--noextattr", "--keepParent", copy.path, destination.path]
        try ditto.run()
        ditto.waitUntilExit()
        guard ditto.terminationStatus == 0 else { throw Failure() }
    }
}
