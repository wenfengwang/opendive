import OpenDiveContext
import OpenDiveDelivery
import SwiftUI

struct SheetStopButton: View {
    let panel: Panel

    var body: some View {
        if panel.draft.canStop {
            Button("Stop task", role: .destructive) { panel.stop() }
                .keyboardShortcut(".", modifiers: .command)
        }
    }
}

struct ReaderSheet: View {
    let panel: Panel
    @State private var search = ""
    private var window: WindowContext { panel.window }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Read a window", systemImage: "macwindow")
                .font(.title2.weight(.semibold))
            Text("Preview text from one window on this Mac. Recognition can make mistakes. Nothing here goes to a model or runs as an instruction.")
                .foregroundStyle(.secondary)
            switch window.phase {
            case .idle:
                Button("Choose one window…") { panel.chooseWindow() }
                    .buttonStyle(.borderedProminent)
            case .failed(let message):
                Text(message)
                Button("Choose one window…") { panel.chooseWindow() }
            case .choosing:
                HStack {
                    ProgressView().controlSize(.small)
                    Text("Waiting for your selection…")
                }
            case .observing:
                TextField("Find in recognized text", text: $search)
                    .textFieldStyle(.roundedBorder)
                    .autocorrectionDisabled()
                results
            }
            Divider()
            HStack {
                SheetStopButton(panel: panel)
                Spacer()
                if window.isActive {
                    Button("Stop reading", role: .destructive) { window.stop() }
                }
                Button("Close") { panel.closeReader() }
                    .keyboardShortcut(.cancelAction)
            }
        }
        .onChange(of: window.phase) { search = "" }
        .frame(width: 410)
        .padding(24)
    }

    @ViewBuilder
    private var results: some View {
        let lines = window.matchingLines(search)
        Group {
            if window.text.isEmpty {
                ProgressView("Reading the window. Waiting for visible text…")
            } else if lines.isEmpty {
                Text("No matching lines").foregroundStyle(.secondary)
            } else {
                ScrollView {
                    Text(verbatim: lines.joined(separator: "\n"))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .frame(maxWidth: .infinity, minHeight: 200, maxHeight: 240)
    }
}

struct TextEditSheet: View {
    let panel: Panel
    let review: TextEditDelivery.Review

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Open in TextEdit", systemImage: "doc.badge.plus")
                .font(.title2.weight(.semibold))
            Text("Ask TextEdit to create one new document with this text. Check the document in TextEdit after opening it.")
                .foregroundStyle(.secondary)
            ScrollView {
                Text(verbatim: review.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
            }
            .frame(height: 220)
            .background(.background, in: .rect(cornerRadius: 12))
            HStack {
                SheetStopButton(panel: panel)
                Spacer()
                Button("Cancel") { panel.cancelReview() }
                    .keyboardShortcut(.cancelAction)
                Button("Open new document") { panel.confirmReview(review) }
                    .buttonStyle(.borderedProminent)
            }
        }
        .frame(width: 410)
        .padding(24)
    }
}
