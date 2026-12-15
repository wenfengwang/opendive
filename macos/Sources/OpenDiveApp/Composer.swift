import OpenDiveSpeech
import OpenDiveWorkspace
import SwiftUI

struct Composer: View {
    let panel: Panel
    @Bindable var draft: WorkspaceDraft
    var focused: FocusState<Bool>.Binding
    @State private var modelUnavailable = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let error = draft.errorMessage {
                Text(error).font(.callout).foregroundStyle(.red)
            }
            if draft.canCompose {
                if case .failed(let message) = panel.voice.phase {
                    Text(message).font(.caption).foregroundStyle(.secondary)
                }
                if panel.voice.isActive {
                    HStack {
                        Image(systemName: "waveform")
                            .foregroundStyle(Color.lagoon)
                            .symbolEffect(.variableColor.iterative, isActive: panel.voice.phase == .listening)
                        Text(voiceStatus).fontWeight(.medium)
                        Text(panel.voice.partialText).lineLimit(1).truncationMode(.head)
                    }
                } else {
                    TextField(prompt, text: $draft.composer, axis: .vertical)
                        .font(.system(size: 16))
                        .textFieldStyle(.plain)
                        .lineLimit(1...(panel.compact ? 2 : 4))
                        .focused(focused)
                        .onKeyPress(keys: [.return]) { key in
                            guard key.modifiers.isEmpty else { return .ignored }
                            panel.submit()
                            return .handled
                        }
                        .accessibilityLabel("Instruction")
                }
            } else {
                Text(draft.phase == .takenOver ? "Your edits will block further automatic writing."
                     : "Your text stays here until the session ends.")
                    .foregroundStyle(.secondary)
            }
            HStack(spacing: 10) {
                models
                Spacer()
                if draft.canCompose {
                    voiceControls
                } else if draft.phase != .takenOver {
                    Button("New task", systemImage: "plus") { panel.add() }
                }
            }
            .frame(minHeight: 32)
        }
        .padding(14)
        .background(.background, in: .rect(cornerRadius: 21))
        .overlay {
            RoundedRectangle(cornerRadius: 21)
                .stroke(focused.wrappedValue || panel.voice.isActive
                        ? Color.lagoon.opacity(0.62) : .primary.opacity(0.12), lineWidth: 1)
        }
        .shadow(color: .black.opacity(0.04), radius: 6, y: 2)
        .alert("On-device writing unavailable", isPresented: $modelUnavailable) {
            Button("OK") {}
        } message: {
            Text("Apple Intelligence is unavailable on this Mac. Your writing mode is unchanged.")
        }
    }

    private var prompt: String {
        switch panel.workspace.mode {
        case .offline: draft.text.isEmpty ? "Type text or use “Write:”" : "Try Bullets, Shorten or a new draft…"
        case .onDevice: "Ask the on-device model…"
        case .openAI: "Send an instruction to OpenAI…"
        }
    }

    private var voiceStatus: String {
        switch panel.voice.phase {
        case .authorizing: "Checking access…"
        case .finishing: "Finishing…"
        default: "Listening"
        }
    }

    private var models: some View {
        Menu {
            Button("Offline tools", systemImage: "textformat") {
                panel.voice.cancel()
                panel.workspace.useOffline()
            }
            Button("Apple on-device", systemImage: "cpu") {
                panel.voice.cancel()
                modelUnavailable = !panel.workspace.useOnDevice()
            }
            Divider()
            if panel.workspace.mode == .openAI {
                Button("Disconnect OpenAI", systemImage: "xmark.circle") {
                    panel.voice.cancel()
                    panel.workspace.useOffline()
                }
            }
            Button("Connect OpenAI…", systemImage: "network") {
                panel.voice.cancel()
                panel.showingConnection = true
            }
        } label: {
            switch panel.workspace.mode {
            case .offline: Label("Offline tools", systemImage: "textformat")
            case .onDevice: Label("On-device", systemImage: "cpu")
            case .openAI: Label("OpenAI · Astra", systemImage: "network")
            }
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .fontWeight(.medium)
        .disabled(panel.voice.isActive)
        .help("Writing mode for this session")
    }

    @ViewBuilder
    private var voiceControls: some View {
        if panel.voice.isActive {
            Button("Mute", systemImage: "mic.slash") { panel.voice.cancel() }
                .help("Discard unfinished speech")
                .keyboardShortcut(.escape, modifiers: [])
            Button("Done") { panel.voice.finish() }
                .disabled(panel.voice.phase != .listening)
        } else {
            Menu {
                Button("English") { panel.language = .english }
                Button("普通话") { panel.language = .mandarin }
            } label: {
                Text(panel.language == .english ? "EN" : "中文")
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .help("Dictation language")
            Button("Dictate", systemImage: "mic") { panel.dictate() }
                .font(.system(size: 16))
                .buttonStyle(.plain)
                .labelStyle(.iconOnly)
                .help("Dictate on this Mac. Review the words before sending.")
            Button {
                panel.submit()
            } label: {
                Image(systemName: "arrow.up")
                    .font(.system(size: 16, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 32, height: 32)
                    .background(draft.canSubmit ? Color.lagoon : Color.secondary.opacity(0.4), in: Circle())
            }
            .keyboardShortcut(.return, modifiers: .command)
            .buttonStyle(.plain)
            .accessibilityLabel("Send instruction")
            .help("Send instruction (⌘Return)")
            .disabled(!draft.canSubmit)
        }
    }
}

struct ConnectionSheet: View {
    let panel: Panel
    @State private var address = Bundle.main.object(forInfoDictionaryKey: "OpenDiveEndpoint") as? String ?? ""
    @State private var model = Bundle.main.object(forInfoDictionaryKey: "OpenDiveModel") as? String ?? "gpt-6.3-astra"
    @State private var approved = false
    @State private var invalid = false

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            Text("Connect OpenAI").font(.title2.weight(.semibold))
            Text("Use GPT-6.3 Astra at maximum reasoning effort for writing across all tasks in this session.")
            Grid(alignment: .leading) {
                GridRow {
                    Text("Gateway")
                    TextField("Loopback URL with port and /v1/responses", text: $address)
                }
                GridRow {
                    Text("Model")
                    TextField("gpt-6.3-astra", text: $model)
                }
            }
            .onChange(of: address) { reset() }
            .onChange(of: model) { reset() }
            if invalid {
                Text("Use a numeric loopback URL with an explicit port and /v1/responses. The model may have one route prefix.")
                    .foregroundStyle(.red)
            }
            Text("Your gateway may forward each submitted instruction, including reviewed dictation, and the previous OpenAI instruction for that task. Drafts, unsent text, audio and screen content stay here.")
            Text("Retention is unknown. Each request allows up to 2,048 output tokens. Charges may continue while paused. Disconnect in the writing menu to stop future transfers.")
                .foregroundStyle(.secondary)
            Toggle("Allow these requests for this session", isOn: $approved)
            HStack {
                SheetStopButton(panel: panel)
                Spacer()
                Button("Cancel") { panel.showingConnection = false }
                    .keyboardShortcut(.cancelAction)
                Button("Connect") {
                    invalid = !panel.connect(address: address, model: model, approved: approved)
                    if !invalid { panel.showingConnection = false }
                }
                .disabled(!approved || address.isEmpty || model.isEmpty)
                .buttonStyle(.borderedProminent)
            }
        }
        .frame(width: 410)
        .padding(24)
    }

    private func reset() {
        approved = false
        invalid = false
    }
}
