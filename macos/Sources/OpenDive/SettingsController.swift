import AppKit
import OpenDiveCore
import SwiftUI

@MainActor
final class SettingsController: NSObject, NSWindowDelegate, ObservableObject {
    fileprivate var window: NSWindow?
    @Published fileprivate var notice: String?
    let chatGPT = ChatGPTAccountModel()

    var isKeyWindow: Bool { window?.isKeyWindow == true }
    var onClose: (() -> Void)?
    var showWelcomeGuide: (() -> Void)?

    func show(message: String? = nil) {
        if let message { notice = message }
        if window == nil {
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 520, height: 680),
                styleMask: [.titled, .closable],
                backing: .buffered,
                defer: false
            )
            window.title = "OpenDive Settings"
            window.isReleasedWhenClosed = false
            window.delegate = self
            window.contentView = NSHostingView(rootView: SettingsForm(controller: self, chatGPT: chatGPT))
            window.center()
            self.window = window
        }
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    func close() { window?.close() }

    func windowWillClose(_ notification: Notification) {
        notice = nil
        window = nil
        // AppKit updates the key window after windowWillClose returns.
        DispatchQueue.main.async { [weak self] in self?.onClose?() }
    }
}

private struct SettingsForm: View {
    @ObservedObject var controller: SettingsController
    @ObservedObject var chatGPT: ChatGPTAccountModel

    var body: some View {
        VStack(spacing: 0) {
            Form {
                ChatGPTAccountSettings(model: chatGPT)
                LiveSessionSettingsView()
                OpenAIVoiceSettingsView()
                SettingsPermissions()
                Section {
                    HStack {
                        Text("Set up your account and permissions step by step.")
                        Spacer()
                        Button("Show Welcome Guide") { controller.showWelcomeGuide?() }
                    }
                }
            }
            .formStyle(.grouped)
            Divider()
            HStack(spacing: 12) {
                if let notice = controller.notice {
                    Label(notice, systemImage: "exclamationmark.triangle.fill")
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                Button("Close", action: controller.close)
                    .keyboardShortcut(.cancelAction)
            }
            .padding(16)
        }
    }
}
