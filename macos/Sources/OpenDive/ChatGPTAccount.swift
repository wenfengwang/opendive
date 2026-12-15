import OpenDiveCore
import SwiftUI

@MainActor
final class ChatGPTAccountModel: ObservableObject {
    enum Operation {
        case signingIn
        case signingOut
    }

    @Published private(set) var session: ChatGPTAuthSession?
    @Published private(set) var operation: Operation?
    @Published private(set) var errorMessage: String?
    @Published private(set) var loaded = false

    private let auth: ChatGPTAuth
    private var task: Task<Void, Never>?

    init(auth: ChatGPTAuth = ChatGPTAuth()) {
        self.auth = auth
    }

    var isWorking: Bool { operation != nil }

    func refresh() async {
        guard !isWorking else { return }
        do {
            session = try await auth.session()
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
        loaded = true
    }

    func signIn() {
        guard !isWorking else { return }
        errorMessage = nil
        operation = .signingIn
        task = Task { [weak self] in
            guard let self else { return }
            defer {
                self.operation = nil
                self.task = nil
                self.loaded = true
            }
            do {
                self.session = try await self.auth.signIn()
            } catch let error as ChatGPTAuthError where error.code == .cancelled {
                return
            } catch is CancellationError {
                return
            } catch {
                self.errorMessage = error.localizedDescription
                self.session = try? await self.auth.session()
            }
        }
    }

    func cancelSignIn() {
        task?.cancel()
        Task { [auth] in await auth.cancelSignIn() }
    }

    func signOut() {
        guard !isWorking else { return }
        errorMessage = nil
        operation = .signingOut
        task = Task { [weak self] in
            guard let self else { return }
            defer {
                self.operation = nil
                self.task = nil
                self.loaded = true
            }
            do {
                try await self.auth.signOut()
                self.errorMessage = nil
            } catch {
                self.errorMessage = error.localizedDescription
            }
            self.session = try? await self.auth.session()
        }
    }
}

struct ChatGPTAccountSettings: View {
    @ObservedObject var model: ChatGPTAccountModel
    private let usageURL = URL(string: "https://chatgpt.com/settings/usage")!

    var body: some View {
        Section {
            switch model.operation {
            case .signingIn:
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small)
                    Text("Complete sign-in in your browser. You can close this window and return when it finishes.")
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Cancel", action: model.cancelSignIn)
                }
            case .signingOut:
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small)
                    Text("Disconnecting ChatGPT…")
                    Spacer()
                }
            case nil:
                if let session = model.session, session.isSignedIn {
                    HStack {
                        Label(session.email ?? session.name ?? "ChatGPT account", systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.primary)
                        Spacer()
                        if let plan = session.planType, !plan.isEmpty {
                            Text(plan.capitalized)
                                .foregroundStyle(.secondary)
                        }
                    }
                    HStack {
                        Text("Connected with your ChatGPT account.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                        Spacer()
                        Link("Manage usage", destination: usageURL)
                    }
                    HStack {
                        Spacer()
                        Button("Sign Out", action: model.signOut)
                    }
                } else if model.session?.status == .reauthRequired {
                    HStack {
                        Text("The saved ChatGPT session expired or was revoked. Sign in again with the same account.")
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button("Sign in again", action: model.signIn)
                    }
                } else if !model.loaded {
                    HStack(spacing: 10) {
                        ProgressView().controlSize(.small)
                        Text("Checking ChatGPT account…")
                            .foregroundStyle(.secondary)
                    }
                } else {
                    HStack {
                        Text("Sign in with your ChatGPT account to keep a ChatGPT connection on this Mac.")
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button("Continue with ChatGPT", action: model.signIn)
                    }
                }
            }
            if let error = model.errorMessage, model.operation == nil {
                Label(error, systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } header: {
            Text("ChatGPT account")
        } footer: {
            Text("OpenDive saves the connection privately on this Mac. Sessions still use the Magpie gateway.")
                .fixedSize(horizontal: false, vertical: true)
        }
        .task {
            await model.refresh()
        }
    }
}
