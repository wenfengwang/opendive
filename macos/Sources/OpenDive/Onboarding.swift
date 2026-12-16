import AppKit
import ApplicationServices
import AVFoundation
import OpenDiveCore
import SwiftUI

@MainActor
final class OnboardingController: NSObject, NSWindowDelegate, ObservableObject {
    @Published private(set) var progress = OnboardingProgress.load()
    let chatGPT: ChatGPTAccountModel
    var onClose: (() -> Void)?
    var onStartSession: (() -> Void)?
    private var window: NSWindow?

    init(chatGPT: ChatGPTAccountModel) {
        self.chatGPT = chatGPT
    }

    var showsAtLaunch: Bool { progress.showsAtLaunch }
    var isKeyWindow: Bool { window?.isKeyWindow == true }

    func close() { window?.close() }

    func show(fromStart: Bool = false) {
        if fromStart && window == nil { update { $0.reopen() } }
        if window == nil {
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 560, height: 560),
                styleMask: [.titled, .closable],
                backing: .buffered,
                defer: false
            )
            window.title = "Welcome to OpenDive"
            window.isReleasedWhenClosed = false
            window.delegate = self
            let host = NSHostingView(rootView: OnboardingView(controller: self, chatGPT: chatGPT)
                .frame(width: 560, height: 560))
            host.sizingOptions = []
            window.contentView = host
            window.setContentSize(NSSize(width: 560, height: 560))
            window.center()
            self.window = window
        }
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    func advance() { update { $0.advance() } }
    func goBack() { update { $0.goBack() } }
    func markAsked(_ permission: OnboardingPermission) { update { $0.asked.insert(permission) } }

    func startSession() {
        update { $0.complete() }
        close()
        onStartSession?()
    }

    func finish() {
        update { $0.complete() }
        close()
    }

    func windowWillClose(_ notification: Notification) {
        window = nil
        onClose?()
    }

    private func update(_ change: (inout OnboardingProgress) -> Void) {
        change(&progress)
        progress.save()
    }
}

private struct PermissionAccess {
    let screen = CGPreflightScreenCaptureAccess()
    let accessibility = AXIsProcessTrusted()
    let microphone = AVCaptureDevice.authorizationStatus(for: .audio)
}

private struct OnboardingView: View {
    @ObservedObject var controller: OnboardingController
    @ObservedObject var chatGPT: ChatGPTAccountModel
    @State private var access = PermissionAccess()
    @Environment(\.panelPalette) private var palette

    private var step: OnboardingStep { controller.progress.step }

    private var checks: OnboardingChecks {
        OnboardingChecks(
            signedIn: chatGPT.session?.isSignedIn == true,
            screenRecording: access.screen,
            accessibility: access.accessibility,
            microphone: access.microphone == .authorized
        )
    }

    var body: some View {
        VStack(spacing: 0) {
            StepDots(current: step)
                .padding(.top, 20)
            Group {
                switch step {
                case .welcome: WelcomeStep()
                case .account: AccountStep(chatGPT: chatGPT)
                case .permissions: PermissionsStep(controller: controller, access: access, refresh: refresh)
                case .tryIt: TryItStep()
                case .done: DoneStep()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            Rectangle().fill(palette.hairline).frame(height: 1)
            footer.padding(16)
        }
        .foregroundStyle(Color(hex: palette.text))
        .tint(Color(hex: palette.accent))
        .background(PanelSurface(color: palette.launcher))
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in refresh() }
        .onReceive(Timer.publish(every: 1, on: .main, in: .common).autoconnect()) { _ in refresh() }
    }

    private func refresh() { access = PermissionAccess() }

    private var footer: some View {
        HStack(spacing: 12) {
            if step.previous != nil && step != .done {
                Button("Back", action: controller.goBack)
            }
            Spacer()
            switch step {
            case .welcome:
                primary("Get Started", action: controller.advance)
            case .account, .permissions:
                primary("Continue", action: controller.advance)
                    .disabled(!step.canContinue(checks))
            case .tryIt:
                Button("Skip", action: controller.advance)
                primary("Start a Session", action: controller.startSession)
            case .done:
                primary("Open OpenDive", action: controller.finish)
            }
        }
    }

    private func primary(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.borderedProminent)
            .keyboardShortcut(.defaultAction)
    }
}

private struct StepDots: View {
    let current: OnboardingStep
    @Environment(\.panelPalette) private var palette

    var body: some View {
        let index = OnboardingStep.allCases.firstIndex(of: current) ?? 0
        HStack(spacing: 6) {
            ForEach(Array(OnboardingStep.allCases.enumerated()), id: \.offset) { offset, _ in
                Capsule()
                    .fill(offset <= index ? Color(hex: palette.accent) : palette.hairline)
                    .frame(width: offset == index ? 18 : 6, height: 6)
            }
        }
        .accessibilityElement()
        .accessibilityLabel("Step \(index + 1) of \(OnboardingStep.allCases.count)")
    }
}

private struct StepHeader: View {
    let title: String
    let message: String
    @Environment(\.panelPalette) private var palette

    var body: some View {
        VStack(spacing: 8) {
            Text(title)
                .font(.system(size: 22, weight: .semibold))
            Text(message)
                .font(.system(size: 13))
                .foregroundStyle(Color(hex: palette.hint))
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: 440)
        .padding(.top, 24)
        .padding(.horizontal, 32)
    }
}

private struct WelcomeStep: View {
    @Environment(\.panelPalette) private var palette

    var body: some View {
        VStack(spacing: 24) {
            Image(systemName: "play.circle.fill")
                .font(.system(size: 44))
                .foregroundStyle(Color(hex: palette.accent))
                .padding(.top, 28)
                .accessibilityHidden(true)
            StepHeader(
                title: "Welcome to OpenDive",
                message: "Talk to OpenDive while it sees your screen. It answers your questions and can use the mouse and keyboard to help you get things done."
            )
            .padding(.top, -24)
            VStack(alignment: .leading, spacing: 14) {
                fact("person.crop.circle", "During a session, your screen video and voice go to your ChatGPT account.")
                fact("internaldrive", "Session records stay on this Mac for 7 days. You can turn them off in Settings.")
            }
            .frame(maxWidth: 400, alignment: .leading)
        }
        .padding(.horizontal, 32)
    }

    private func fact(_ symbol: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: symbol)
                .foregroundStyle(Color(hex: palette.accent))
                .frame(width: 20)
                .accessibilityHidden(true)
            Text(text)
                .font(.system(size: 13))
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

private struct AccountStep: View {
    @ObservedObject var chatGPT: ChatGPTAccountModel
    @Environment(\.panelPalette) private var palette

    var body: some View {
        VStack(spacing: 24) {
            Image(systemName: "person.crop.circle")
                .font(.system(size: 44))
                .foregroundStyle(Color(hex: palette.accent))
                .padding(.top, 28)
                .accessibilityHidden(true)
            StepHeader(
                title: "Sign in with ChatGPT",
                message: "Sessions run on your ChatGPT account. The sign-in is saved privately on this Mac."
            )
            .padding(.top, -24)
            status
                .frame(maxWidth: 400)
        }
        .padding(.horizontal, 32)
        .task { await chatGPT.refresh() }
    }

    @ViewBuilder private var status: some View {
        if let session = chatGPT.session, session.isSignedIn {
            Label("Signed in as \(session.email ?? session.name ?? "your ChatGPT account")", systemImage: "checkmark.circle.fill")
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(Color(hex: palette.accent))
        } else if chatGPT.operation == .signingIn {
            VStack(spacing: 10) {
                ProgressView().controlSize(.small)
                Text("Finish signing in in your browser.")
                    .font(.system(size: 13))
                    .foregroundStyle(Color(hex: palette.hint))
            }
        } else {
            VStack(spacing: 10) {
                Button("Continue with ChatGPT", action: chatGPT.signIn)
                    .controlSize(.large)
                    .buttonStyle(.borderedProminent)
                if let error = chatGPT.errorMessage {
                    Text(error)
                        .font(.system(size: 12))
                        .foregroundStyle(.red)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

private struct PermissionsStep: View {
    @ObservedObject var controller: OnboardingController
    let access: PermissionAccess
    let refresh: () -> Void
    @State private var openFailed = false

    var body: some View {
        VStack(spacing: 8) {
            StepHeader(
                title: "Allow access",
                message: "OpenDive needs to see your screen and use the mouse and keyboard. The microphone lets it hear you."
            )
            Form {
                Section {
                    row(.screenRecording, PrivacyPermissions.screenTitle, icon: "display",
                        detail: "See your screen during a session.", pane: "ScreenCapture",
                        granted: access.screen, asked: controller.progress.asked.contains(.screenRecording))
                    row(.accessibility, PrivacyPermissions.accessibilityTitle,
                        icon: PrivacyPermissions.usesUnifiedDeviceControl ? "lock.shield" : "accessibility",
                        detail: "Use the mouse and keyboard when you ask.", pane: "Accessibility",
                        granted: access.accessibility, asked: controller.progress.asked.contains(.accessibility))
                    row(.microphone, "Microphone", icon: "mic",
                        detail: "Hear what you say. Recommended.", pane: "Microphone",
                        granted: access.microphone == .authorized, asked: access.microphone != .notDetermined)
                    if openFailed {
                        Text("Open System Settings and choose Privacy & Security to change access.")
                            .foregroundStyle(.secondary)
                    }
                } footer: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("After you allow Screen Recording, macOS asks you to quit and reopen OpenDive. Choose Quit & Reopen; this guide continues here.")
                        if access.screen && access.accessibility && access.microphone != .authorized {
                            Text("You can continue without the microphone, but OpenDive can't hear you until you allow it.")
                        }
                    }
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
        }
    }

    private func row(
        _ permission: OnboardingPermission, _ title: String, icon: String, detail: String,
        pane: String, granted: Bool, asked: Bool
    ) -> some View {
        HStack {
            Label {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                    Text(detail).font(.callout).foregroundStyle(.secondary)
                }
            } icon: {
                Image(systemName: icon)
            }
            Spacer()
            switch OnboardingPermissionAction(granted: granted, asked: asked) {
            case .none:
                Label("Allowed", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.tint)
            case .request:
                Button("Allow…") { request(permission) }
                    .accessibilityLabel("Allow \(title)")
            case .openSettings:
                Button("Open Settings…") { open(pane) }
                    .accessibilityLabel("Open \(title) in System Settings")
            }
        }
    }

    private func request(_ permission: OnboardingPermission) {
        controller.markAsked(permission)
        switch permission {
        case .screenRecording:
            _ = CGRequestScreenCaptureAccess()
        case .accessibility:
            _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
        case .microphone:
            Task {
                if await !Microphone.requestPermission() { open("Microphone") }
                refresh()
            }
        }
        refresh()
    }

    private func open(_ pane: String) {
        let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_\(pane)")!
        openFailed = !NSWorkspace.shared.open(url)
    }
}

private struct TryItStep: View {
    @Environment(\.panelPalette) private var palette

    var body: some View {
        VStack(spacing: 24) {
            StepHeader(title: "Try it", message: "Start a session and ask:")
            Text("“What do you see on my screen?”")
                .font(.system(size: 17, weight: .medium))
                .padding(.horizontal, 20)
                .padding(.vertical, 14)
                .background(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Color(hex: palette.accent).opacity(0.1))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(palette.hairline, lineWidth: 0.6)
                )
            Text("A small bar shows while OpenDive listens. Press Stop on the bar to end the session.")
                .font(.system(size: 12))
                .foregroundStyle(Color(hex: palette.hint))
                .multilineTextAlignment(.center)
                .frame(maxWidth: 400)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 32)
    }
}

private struct DoneStep: View {
    @Environment(\.panelPalette) private var palette

    var body: some View {
        VStack(spacing: 24) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 44))
                .foregroundStyle(Color(hex: palette.accent))
                .padding(.top, 28)
                .accessibilityHidden(true)
            StepHeader(
                title: "You're all set",
                message: "Start a session anytime with the play button in the OpenDive window or from the menu bar. You can open this guide again in Settings."
            )
            .padding(.top, -24)
        }
    }
}
