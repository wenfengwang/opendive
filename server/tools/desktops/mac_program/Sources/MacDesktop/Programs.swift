#if os(macOS)
import AppKit
import ApplicationServices
import DesktopCore
import UniformTypeIdentifiers

/// What whoever sets a task up or checks it asks of the other programs.
enum Programs {
    /// A line for each window, the front one first: its number, the number of its process, whether it is on the screen, the program as it is called in Applications, and the title.
    static var windows: String {
        let listed = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return listed.filter { $0[kCGWindowLayer as String] as? Int == 0 }.map { window in
            let process = window[kCGWindowOwnerPID as String] as? pid_t ?? 0
            let program = NSRunningApplication(processIdentifier: process).map(name) ?? ""
            let shown = window[kCGWindowIsOnscreen as String] as? Bool ?? false
            return "\(window[kCGWindowNumber as String] as? Int ?? 0)\t\(process)\t\(shown ? "shown" : "hidden")\t\(program)\t\(window[kCGWindowName as String] as? String ?? "")\n"
        }.joined()
    }

    /// Brings the program to the front, and the window with this title to the front of its others.
    static func bring(_ process: pid_t, _ title: String) {
        let program = AXUIElementCreateApplication(process), windows = elements(program, kAXWindowsAttribute)
        // Some programs add their own name for those who can't see the window.
        if let window = windows.first(where: { text($0, kAXTitleAttribute) == title }) ?? windows.first(where: { text($0, kAXTitleAttribute)?.hasPrefix(title) == true }) {
            AXUIElementSetAttributeValue(window, kAXMinimizedAttribute as CFString, kCFBooleanFalse)
            AXUIElementSetAttributeValue(window, kAXMainAttribute as CFString, kCFBooleanTrue)
            AXUIElementPerformAction(window, kAXRaiseAction as CFString)
        }
        AXUIElementSetAttributeValue(program, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
    }

    /// Asks the program to quit, as its menu would, and gives it ten seconds.
    static func end(_ program: String) {
        let running = NSWorkspace.shared.runningApplications.filter { name($0) == program }
        running.forEach { $0.terminate() }
        let end = now() + 10
        while running.contains(where: { kill($0.processIdentifier, 0) == 0 }) && now() < end { usleep(50_000) }
    }

    /// The text in the first element with this role in the window that the program works in, and with this description if there is one.
    static func text(_ process: pid_t, _ role: String, _ description: String?) -> String? {
        let program = AXUIElementCreateApplication(process)
        // Chromium describes its windows only after somebody has asked for its own role.
        _ = value(program, kAXRoleAttribute)
        var next = elements(program, kAXFocusedWindowAttribute)
        while !next.isEmpty {
            if let found = next.first(where: { text($0, kAXRoleAttribute) == role && (description == nil || text($0, kAXDescriptionAttribute) == description) }) {
                return text(found, kAXValueAttribute)
            }
            next = next.flatMap { elements($0, kAXChildrenAttribute) }
        }
        return nil
    }

    /// Makes the program the one that files with these endings open in.
    static func give(_ endings: [String], to program: URL) async throws {
        for type in endings.compactMap({ UTType(filenameExtension: $0) }) { try await NSWorkspace.shared.setDefaultApplication(at: program, toOpen: type) }
    }

    private static func name(_ running: NSRunningApplication) -> String {
        running.bundleURL?.deletingPathExtension().lastPathComponent ?? ""
    }

    private static func value(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success ? value : nil
    }

    private static func text(_ element: AXUIElement, _ name: String) -> String? {
        value(element, name) as? String
    }

    private static func elements(_ element: AXUIElement, _ name: String) -> [AXUIElement] {
        guard let value = value(element, name) else { return [] }
        return CFGetTypeID(value) == AXUIElementGetTypeID() ? [value as! AXUIElement] : value as? [AXUIElement] ?? []
    }
}
#endif
