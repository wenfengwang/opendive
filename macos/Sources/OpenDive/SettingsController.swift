import AppKit
import OpenDiveCore
import SwiftUI

@MainActor
final class SettingsController: NSObject, NSWindowDelegate, ObservableObject {
    fileprivate var window: NSWindow?
    @Published fileprivate var notice: Notice?
    let chatGPT = ChatGPTAccountModel()

    fileprivate enum Notice {
        case connected
        case error(String)
    }

    var isKeyWindow: Bool { window?.isKeyWindow == true }
    var onClose: (() -> Void)?

    func show(message: String? = nil) {
        if let message { notice = .error(message) }
        if window == nil {
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 520, height: 720),
                styleMask: [.titled, .closable],
                backing: .buffered,
                defer: false
            )
            window.title = "OpenDive Settings"
            window.level = UserDefaults.standard.bool(forKey: "windowPinned") ? .floating : .normal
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

    func configuration() throws -> GatewayConfiguration {
        try GatewayPreferences().configuration(key: SettingsKeychain.read)
    }
}

private struct SettingsForm: View {
    @ObservedObject var controller: SettingsController
    @ObservedObject var chatGPT: ChatGPTAccountModel
    @AppStorage("windowPinned") private var pinned = false
    @State private var preferences = GatewayPreferences()
    @State private var key = ""
    @State private var removeKey = false
    @State private var test: Task<Void, Never>?

    private var keyEdit: String? { removeKey ? "" : (key.isEmpty ? nil : key) }

    var body: some View {
        VStack(spacing: 0) {
            Form {
                Section {
                    TextField("Gateway URL", text: Binding(
                        get: { preferences.address },
                        set: { address in
                            if preferences.address != address {
                                key = ""
                                removeKey = false
                                preferences.address = address
                                controller.notice = nil
                            }
                        }
                    ))
                    SecureField("Gateway key", text: $key, prompt: Text("Optional · leave blank to keep a saved key"))
                        .disabled(removeKey)
                        .onChange(of: key) { controller.notice = nil }
                    Toggle("Remove saved key for this address", isOn: $removeKey)
                        .disabled(!key.isEmpty)
                        .onChange(of: removeKey) { controller.notice = nil }
                    Picker("Model", selection: $preferences.model) {
                        ForEach(preferences.models, id: \.self) { Text($0) }
                    }
                    HStack {
                        Text("Use a Magpie key only. OpenDive saves it in your login keychain for this address.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button(test == nil ? "Test Connection" : "Testing…", action: testConnection)
                            .help("Refresh OpenAI models with speech and screen input.")
                    }
                } header: {
                    Text("Magpie gateway")
                } footer: {
                    Text("During sessions, Magpie forwards microphone audio, screenshots and any rough transcript to the hosted model. OpenDive requests stored responses for follow-up turns.")
                        .fixedSize(horizontal: false, vertical: true)
                }
                .disabled(test != nil)
                ChatGPTAccountSettings(model: chatGPT)
                SettingsPermissions()
            }
            .formStyle(.grouped)
            Divider()
            HStack(spacing: 12) {
                Group {
                    switch controller.notice {
                    case .connected:
                        Label("Connected. Model list updated.", systemImage: "checkmark.circle.fill")
                    case .error(let message):
                        Label(message, systemImage: "exclamationmark.triangle.fill")
                    case nil:
                        Text("Changes apply to the next session.")
                            .foregroundStyle(.secondary)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("Cancel", action: controller.close)
                    .keyboardShortcut(.cancelAction)
                Button("Save", action: save)
                    .keyboardShortcut(.defaultAction)
                    .disabled(test != nil)
            }
            .padding(16)
        }
        .onChange(of: pinned) { controller.window?.level = pinned ? .floating : .normal }
        .onDisappear {
            test?.cancel()
            key = ""
        }
    }

    private func save() {
        do {
            try preferences.save(key: keyEdit, store: SettingsKeychain.store)
            controller.close()
        } catch {
            controller.notice = .error(error.localizedDescription)
        }
    }

    private func testConnection() {
        controller.notice = nil
        test = Task { @MainActor in
            defer { test = nil }
            do {
                var config = try preferences.configuration { try keyEdit ?? SettingsKeychain.read($0) }
                config.idleTimeout = 8
                let client = GatewayClient(configuration: config)
                let models = try await client.models()
                try Task.checkCancellation()
                try preferences.updateModels(models)
                controller.notice = .connected
            } catch {
                guard !Task.isCancelled else { return }
                switch error {
                case GatewayError.configurationRejected(let reason):
                    controller.notice = .error(reason)
                case GatewayError.unauthorized:
                    controller.notice = .error("Check the gateway key and try again.")
                case is SettingsKeychain.AccessError:
                    controller.notice = .error(error.localizedDescription)
                default:
                    controller.notice = .error("Couldn’t load models. Check the URL and make sure Magpie is running.")
                }
            }
        }
    }
}
