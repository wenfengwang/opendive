import OpenDiveCore
import SwiftUI

@main
struct OpenDiveDemoApp: App {
    var body: some Scene {
        Window("Open Skydive", id: "draft") {
            DemoWindow()
        }
        .defaultSize(width: 830, height: 500)
        .windowResizability(.contentMinSize)
    }
}

private struct DemoWindow: View {
    @State private var session = DemoSession()
    private var state: DraftSnapshot { session.state }
    private var harness: DraftHarness { session.harness }
    @State private var confirmingReset = false
    @FocusState private var editing: Bool

    var body: some View {
        HStack(spacing: 0) {
            prompts
            Divider()
            VStack(alignment: .leading, spacing: 0) {
                draft
                Divider()
                controls
            }
            .background(Color(nsColor: .textBackgroundColor))
        }
        .frame(minWidth: 760, minHeight: 470)
        .task(id: harness.targetID) { [session] in
            await session.observe()
        }
        .alert("Clear the demo draft?", isPresented: $confirmingReset) {
            Button("Reset", role: .destructive) {
                Task { [session] in
                    let fresh = await session.reset()
                    if self.session === session { self.session = fresh }
                }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Reset ends this simulation and discards all text, including your edits.")
        }
    }

    private var prompts: some View {
        VStack(alignment: .leading, spacing: 16) {
            Label("Offline simulation", systemImage: "wifi.slash")
                .font(.callout.weight(.medium))
                .foregroundStyle(.secondary)
            Text("Guide the draft")
                .font(.title.weight(.semibold))

            Text(Prompt.introduction.rawValue)
            Button {
                Task { [harness] in await harness.start(Prompt.introduction.rawValue) }
            } label: {
                Label("Start draft", systemImage: "play.fill")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(state.phase != .ready)
            .keyboardShortcut(.defaultAction)

            Divider()

            Text(Prompt.correction.rawValue)
            Button {
                Task { [harness] in await harness.correct(Prompt.correction.rawValue) }
            } label: {
                Label("One sentence in Chinese", systemImage: "arrow.triangle.2.circlepath")
                    .frame(maxWidth: .infinity)
            }
            .disabled(!canCorrect)
            .help("Replace the current request with a shorter introduction.")

            Spacer()

            Text("Scripted replies. Edits stay in memory only. No microphone, screen capture or Apple Notes access.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .controlSize(.large)
        .padding(24)
        .frame(width: 275)
        .background(Color.accentColor.opacity(0.045))
    }

    private var canCorrect: Bool {
        [.running, .paused, .completed].contains(state.phase)
            && state.instruction != Prompt.correction.rawValue
    }

    private var draft: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Text("Draft preview")
                    .font(.callout.weight(.medium))
                    .foregroundStyle(.secondary)
                Spacer()
                Button("Reset", systemImage: "arrow.counterclockwise") {
                    confirmingReset = true
                }
                .disabled(state.phase == .ready)
            }
            Text("Project introduction")
                .font(.title.weight(.bold))

            if state.phase == .takenOver {
                TextEditor(text: $session.edits)
                    .focused($editing)
                    .scrollContentBackground(.hidden)
                    .font(.system(size: 17))
                    .padding(.horizontal, -5)
                    .onAppear { editing = true }
                    .accessibilityLabel("Edit demo draft")
            } else {
                ScrollView {
                    Text(state.draft.isEmpty ? "Your draft will appear here." : state.draft)
                        .font(.system(size: 17))
                        .lineSpacing(5)
                        .foregroundStyle(state.draft.isEmpty ? .secondary : .primary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .textSelection(.enabled)
                }
            }
        }
        .padding(28)
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(state.phase.title, systemImage: state.phase.symbol)
                .font(.headline)
            Text(state.phase.guidance)
                .font(.callout)
                .foregroundStyle(.secondary)
                .lineLimit(2, reservesSpace: true)

            HStack {
                let paused = state.phase == .paused
                Button(paused ? "Resume" : "Pause", systemImage: paused ? "play.fill" : "pause.fill") {
                    Task { [harness] in
                        if paused { await harness.resume() } else { await harness.pause() }
                    }
                }
                .disabled(!paused && state.phase != .running)
                .keyboardShortcut("p", modifiers: [.command, .shift])

                if state.phase == .takenOver {
                    Button(session.edits == state.draft ? "Hand back" : "Keep edits", systemImage: "checkmark") {
                        Task { [harness, text = session.editorText] in
                            await harness.finishEditing(text, stopping: false)
                        }
                    }
                } else {
                    Button("Take over", systemImage: "keyboard") {
                        Task { [harness] in await harness.takeOver() }
                    }
                    .disabled(state.phase != .running)
                }
                Spacer()
                Button("Stop task", systemImage: "stop.fill", role: .destructive) {
                    Task { [harness, text = session.editorText] in
                        await harness.finishEditing(text, stopping: true)
                    }
                }
                .keyboardShortcut(".", modifiers: .command)
                .help("Stop writing and keep the draft (⌘.)")
                .disabled(![.running, .paused, .takenOver, .needsInput].contains(state.phase))
            }
            .controlSize(.large)
        }
        .padding(24)
    }
}

private extension DraftPhase {
    var title: String {
        switch self {
        case .ready: "Ready"
        case .running: "Writing"
        case .paused: "Paused"
        case .takenOver: "You have control"
        case .needsInput: "Your edits are protected"
        case .completed: "Complete"
        case .stopped: "Stopped"
        case .failed: "Couldn’t finish"
        case .ended: "Session ended"
        }
    }

    var symbol: String {
        switch self {
        case .ready: "doc"
        case .running: "pencil.line"
        case .paused: "pause.circle"
        case .takenOver: "keyboard"
        case .needsInput: "hand.raised"
        case .completed: "checkmark.circle"
        case .stopped, .ended: "stop.circle"
        case .failed: "exclamationmark.triangle"
        }
    }

    var guidance: String {
        switch self {
        case .ready: "Start the draft. Try changing the request as the first line appears."
        case .running: "Pause writing or take over to edit the draft yourself."
        case .paused: "Choose Resume to continue with the latest request."
        case .takenOver: "Hand back the draft unchanged to continue. Editing it will block automatic writing."
        case .needsInput: "Automatic writing is blocked. Stop the task to keep this draft in the window."
        case .completed: "The scripted draft is complete. Reset to try again."
        case .stopped: "The draft stays here until you reset or close the window."
        case .failed, .ended: "Reset to start a new simulation."
        }
    }
}
