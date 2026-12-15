import AppKit
import ApplicationServices
import AVFoundation
import Speech
import SwiftUI

struct SettingsPermissions: View {
    @State private var access = Access()
    @State private var openFailed = false

    private struct Access {
        let microphone = AVCaptureDevice.authorizationStatus(for: .audio)
        let speech = SFSpeechRecognizer.authorizationStatus()
        let screen = CGPreflightScreenCaptureAccess()
        let accessibility = AXIsProcessTrusted()
    }

    var body: some View {
        Section {
            row("Microphone", icon: "mic", pane: "Microphone", allowed: access.microphone == .authorized,
                pending: access.microphone == .notDetermined)
            row("Speech Recognition", icon: "waveform", pane: "SpeechRecognition", allowed: access.speech == .authorized,
                pending: access.speech == .notDetermined)
            row("Screen Recording", icon: "display", pane: "ScreenCapture", allowed: access.screen)
            row("Accessibility", icon: "accessibility", pane: "Accessibility", allowed: access.accessibility)
            if openFailed {
                Text("Open System Settings and choose Privacy & Security to change access.")
                    .foregroundStyle(.secondary)
            }
        } header: {
            Text("Permissions")
        } footer: {
            Text("Start a session to request access. Return here to check the updated permissions.")
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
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
