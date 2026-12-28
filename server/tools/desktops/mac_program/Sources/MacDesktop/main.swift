import DesktopCore
import Foundation

let words = [String](CommandLine.arguments.dropFirst()), asked = words.first

#if os(macOS)
import AppKit

switch asked {
case "ask":
    // Puts the program into the two lists of the system settings where its user can allow it.
    CGRequestScreenCaptureAccess()
    AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
case "quit":
    // Ends every program that has windows but the Finder, without asking it to save anything.
    let open = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular && $0.bundleIdentifier != "com.apple.finder" }
    open.forEach { $0.forceTerminate() }
    let end = now() + 10
    while open.contains(where: { kill($0.processIdentifier, 0) == 0 }) {
        if now() > end { fail("a program doesn't end") }
        usleep(50_000)
    }
case "windows":
    print(Programs.windows, terminator: "")
case "front" where words.count == 3:
    Programs.bring(pid_t(words[1]) ?? 0, words[2])
case "end" where words.count == 2:
    Programs.end(words[1])
case "text" where [3, 4].contains(words.count):
    print(Programs.text(pid_t(words[1]) ?? 0, words[2], words.count == 4 ? words[3] : nil) ?? "", terminator: "")
case "opens" where words.count > 2:
    Task {
        do { try await Programs.give([String](words[2...]), to: URL(fileURLWithPath: words[1])) } catch { fail("\(error)") }
        exit(0)
    }
    dispatchMain()
case let port? where UInt16(port) != nil:
    guard CGPreflightScreenCaptureAccess(), AXIsProcessTrusted() else { fail("this program may not see the screen or may not use the mouse and the keyboard yet") }
    // ScreenCaptureKit needs the connection to the window server that this opens.
    MainActor.assumeIsolated { _ = NSApplication.shared }
    let activity = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .latencyCritical, .idleDisplaySleepDisabled], reason: "somebody works on this computer from afar")
    Task {
        do {
            let mac = try await Mac.open()
            Thread { do { try serve(mac, port: UInt16(port)!) } catch { fail("\(error)") } }.start()
        } catch {
            fail("\(error)")
        }
    }
    withExtendedLifetime(activity) { MainActor.assumeIsolated { NSApplication.shared.run() } }
default:
    fail("MacDesktop PORT | ask | quit | windows | front PROCESS TITLE | end PROGRAM | text PROCESS ROLE [DESCRIPTION] | opens PROGRAM ENDING...")
}
#else
if asked != "quit" { try serve(Pretend(), port: UInt16(asked ?? "") ?? 0) }
#endif
