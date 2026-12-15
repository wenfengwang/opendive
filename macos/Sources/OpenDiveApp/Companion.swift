import OpenDiveCore
import OpenDiveWorkspace
import SwiftUI
import UniformTypeIdentifiers

struct Companion: View {
    @Bindable var panel: Panel
    @Environment(\.dismissWindow) private var dismissWindow
    @State private var saveFailed = false
    private var draft: WorkspaceDraft { panel.draft }
    @FocusState private var editing: Bool
    @FocusState private var composing: Bool

    var body: some View {
        VStack(spacing: 0) {
            header
            if let message = panel.deliveryMessage {
                Label(message, systemImage: "doc.text")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 18)
            }
            if panel.compact {
                HStack {
                    status
                    Text(draft.text.isEmpty ? draft.instruction : draft.text)
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .foregroundStyle(.secondary)
                    Spacer()
                    controls
                }
                .padding(.horizontal, 18)
            } else if draft.phase == .ready {
                welcome
            } else {
                output(draft)
            }
            Spacer(minLength: 0)
            Composer(panel: panel, draft: draft, focused: $composing)
                .id(draft.id)
                .padding(14)
        }
        .frame(minWidth: 445, minHeight: panel.compact ? 228 : 470)
        .background(.regularMaterial)
        .tint(.lagoon)
        .onChange(of: draft.id) {
            composing = draft.canCompose
            if draft.phase == .takenOver { panel.compact = false }
        }
        .sheet(isPresented: Binding(
            get: { panel.showingReader },
            set: { if !$0 { panel.closeReader() } }
        )) {
            ReaderSheet(panel: panel)
        }
        .sheet(item: Binding(
            get: { panel.review },
            set: { if $0 == nil { panel.cancelReview() } }
        )) { review in
            TextEditSheet(panel: panel, review: review)
        }
        .sheet(isPresented: $panel.showingConnection) {
            ConnectionSheet(panel: panel)
        }
        .dismissalConfirmationDialog("Close and discard your drafts?", shouldPresent: panel.hasContent) {
            Button("End session and close", role: .destructive) {
                panel.end()
                dismissWindow(id: "panel")
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Save a copy before closing if you want to keep your text.")
        }
        .alert("Unable to save this copy", isPresented: $saveFailed) {
            Button("OK") {}
        }
        .alert("End this session?", isPresented: $panel.confirmingEnd) {
            Button("End session", role: .destructive) { panel.end() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("All tasks will stop. Drafts and unsent instructions in this window will be cleared.")
        }
    }

    private func saveCopy() {
        guard let data = draft.exportData else { return }
        panel.voice.cancel()
        let target = draft.id
        let picker = NSSavePanel()
        picker.allowedContentTypes = [.plainText]
        picker.nameFieldStringValue = "Draft.txt"
        guard picker.runModal() == .OK, target == draft.id, let url = picker.url else { return }
        do {
            try data.write(to: url, options: .atomic)
        } catch {
            saveFailed = true
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Menu {
                ForEach(panel.workspace.drafts) { task in
                    Button {
                        panel.select(task.id)
                    } label: {
                        Label("\(task.title) · \(task.phase.label)",
                              systemImage: task.id == draft.id ? "checkmark" : "doc")
                    }
                }
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "square.stack")
                    Text(draft.title).lineLimit(1).fontWeight(.medium)
                    Image(systemName: "chevron.down").font(.caption2)
                }
                .contentShape(Rectangle())
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityLabel("Switch task")
            Button("New task", systemImage: "plus") { panel.add() }
                .keyboardShortcut("n")
                .help("New task (⌘N)")
            Spacer()
            Button("Keep on top", systemImage: panel.pinned ? "pin.fill" : "pin") {
                panel.pinned.toggle()
            }
            .foregroundStyle(panel.pinned ? Color.lagoon : Color.secondary)
            .help(panel.pinned ? "Unpin window" : "Keep window on top")
            Button(panel.compact ? "Expand" : "Compact",
                   systemImage: panel.compact ? "arrow.up.left.and.arrow.down.right" : "arrow.down.right.and.arrow.up.left") {
                panel.compact.toggle()
            }
            .disabled(draft.phase == .takenOver)
            .help(panel.compact ? "Show draft" : "Compact mode")
            Menu {
                Button("Read a window…", systemImage: "macwindow") { panel.showReader() }
                Divider()
                Button("Open in TextEdit…", systemImage: "doc.badge.plus") { panel.prepareReview() }
                    .disabled(!panel.canReview)
                Button("Save a copy…", systemImage: "square.and.arrow.down") { saveCopy() }
                    .keyboardShortcut("s")
                    .disabled(draft.exportData == nil)
                Divider()
                Button("End session…", systemImage: "power") {
                    panel.voice.cancel()
                    panel.confirmingEnd = true
                }
            } label: {
                Label("Session", systemImage: "ellipsis.circle")
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .help("Read a window, open in TextEdit, save a copy or end the session")
        }
        .buttonStyle(.plain)
        .labelStyle(.iconOnly)
        .font(.system(size: 14))
        .foregroundStyle(.primary)
        .padding(.leading, 88)
        .padding(.trailing, 20)
        .frame(height: 50)
    }

    private var welcome: some View {
        VStack(spacing: 10) {
            ZStack {
                Circle().fill(Color.lagoon.opacity(0.09)).frame(width: 108, height: 108)
                Circle().stroke(Color.lagoon.opacity(0.13), lineWidth: 1).frame(width: 130, height: 130)
                Wing().frame(width: 78, height: 78)
            }
            .accessibilityHidden(true)
            Text("OpenDive")
                .font(.system(size: 29, weight: .semibold, design: .rounded))
            Text(panel.workspace.mode == .offline
                 ? "Write here, then try sorting or turning lines into a list."
                 : "Describe a draft. You can change direction as it writes.")
                .font(.callout)
                .foregroundStyle(.secondary)
            HStack {
                example("Packing list", "suitcase", "Write: Notebook\nCamera\nRain jacket\nCharger")
                example("旅行计划", "airplane", "写：上午逛博物馆\n中午去市场\n下午看海\n傍晚坐车回家")
            }
            .padding(.top, 9)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RadialGradient(colors: [.lagoon.opacity(0.07), .clear],
                                   center: .center, startRadius: 0, endRadius: 230))
    }

    private func example(_ label: String, _ symbol: String, _ text: String) -> some View {
        Button(label, systemImage: symbol) {
            draft.composer = text
            composing = true
        }
        .controlSize(.large)
        .disabled(!draft.composer.isEmpty || panel.voice.isActive)
    }

    @ViewBuilder
    private func output(_ task: WorkspaceDraft) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                status
                Spacer()
                controls
            }
            if !task.instruction.isEmpty {
                Text(task.instruction)
                    .lineLimit(2)
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
            if task.phase == .takenOver {
                TextEditor(text: Binding(get: { task.text }, set: { task.edit($0) }))
                    .scrollContentBackground(.hidden)
                    .focused($editing)
                    .onAppear { editing = true }
                    .font(.system(size: 16))
                    .accessibilityLabel("Edit draft")
            } else {
                ScrollView {
                    Text(task.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .font(.system(size: 16))
                        .lineSpacing(5)
                        .textSelection(.enabled)
                }
                .id(task.id)
            }
            if task.phase == .completed, panel.workspace.mode == .offline {
                HStack {
                    ForEach(["Bullets", "Sort", "Deduplicate", "Shorten"], id: \.self) { name in
                        Button(name) { task.composer = name; panel.submit() }
                    }
                }
                .disabled(!task.composer.isEmpty || panel.voice.isActive)
            }
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var status: some View {
        HStack(spacing: 5) {
            if draft.phase == .running {
                ProgressView().controlSize(.small)
            }
            Text(draft.phase.label).font(.headline).lineLimit(1)
        }
        .fixedSize()
    }

    @ViewBuilder
    private var controls: some View {
        let phase = draft.phase
        if phase == .running || phase == .paused {
            Button(phase == .paused ? "Resume" : "Pause") {
                if phase == .paused { draft.resume() } else { draft.pause() }
            }
            .keyboardShortcut("p", modifiers: [.command, .shift])
        }
        if phase == .takenOver {
            Button("Finish edit") { draft.handBack() }
        } else if [.running, .paused, .completed, .failed].contains(phase) {
            Button("Take over") { panel.takeOver() }
                .help("Edit the draft yourself. Changes will block automatic updates.")
        }
        if !draft.text.isEmpty, !panel.compact {
            Button("Copy draft", systemImage: "doc.on.doc") {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(draft.text, forType: .string)
            }
            .labelStyle(.iconOnly)
            .help("Copy draft")
        }
        if draft.canStop {
            Button("Stop", systemImage: "stop.fill", role: .destructive) { panel.stop() }
                .keyboardShortcut(".", modifiers: .command)
                .help("Stop task (⌘.)")
        }
    }
}
