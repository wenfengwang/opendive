import AppKit
import ApplicationServices
import AVFoundation
import Combine
import SwiftUI

/// macOS 27.2 presents Screen Recording and Accessibility as one "Device Control and Data Access"
/// permission. Earlier and later releases expose them as separate rows.
enum PrivacyPermissions {
    static let usesUnifiedDeviceControl: Bool = {
        let version = ProcessInfo.processInfo.operatingSystemVersion
        return version.majorVersion == 27 && version.minorVersion == 2
    }()

    static var accessibilityTitle: String {
        usesUnifiedDeviceControl ? "Device Control and Data Access" : "Accessibility"
    }

    static var screenTitle: String {
        usesUnifiedDeviceControl ? "Screen Recording" : "Screen Recording"
    }
}

struct SettingsPermissions: View {
    @State private var access = Access()
    @State private var openFailed = false

    private struct Access {
        let microphone = AVCaptureDevice.authorizationStatus(for: .audio)
        let screen = CGPreflightScreenCaptureAccess()
        let accessibility = AXIsProcessTrusted()
    }

    var body: some View {
        Section {
            row("Microphone", icon: "mic", pane: "Microphone", allowed: access.microphone == .authorized,
                pending: access.microphone == .notDetermined)
            row(PrivacyPermissions.screenTitle, icon: "display", pane: "ScreenCapture", allowed: access.screen)
            row(PrivacyPermissions.accessibilityTitle,
                icon: PrivacyPermissions.usesUnifiedDeviceControl ? "lock.shield" : "accessibility",
                pane: "Accessibility", allowed: access.accessibility)
            if openFailed {
                Text("Open System Settings and choose Privacy & Security to change access.")
                    .foregroundStyle(.secondary)
            }
        } header: {
            Text("Permissions")
        } footer: {
            Group {
                if PrivacyPermissions.usesUnifiedDeviceControl {
                    Text("On macOS 27.2, computer control is under Device Control and Data Access, while screen capture is still listed separately under Screen & System Audio Recording. If Screen Recording was just allowed, quit and reopen OpenDive.")
                } else {
                    Text("Starting a session will request missing access. Return here to check the updated permissions.")
                }
            }
            .leadingFooter()
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            access = Access()
        }
        .onReceive(Timer.publish(every: 1, on: .main, in: .common).autoconnect()) { _ in
            access = Access()
        }
    }

    private func row(_ title: String, icon: String, pane: String, allowed: Bool, pending: Bool = false) -> some View {
        HStack {
            Label(title, systemImage: icon)
            Spacer()
            Text(allowed ? "Allowed" : (pending ? "Not requested" : "Off"))
                .foregroundStyle(.secondary)
            Button("Open Settings…") {
                let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_\(pane)")!
                openFailed = !NSWorkspace.shared.open(url)
            }
            .accessibilityLabel("Open \(title) in System Settings")
        }
    }
}
