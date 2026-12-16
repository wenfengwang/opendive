import AppKit
import OpenDiveCore
import SwiftUI

struct SessionHistoryView: View {
    @ObservedObject var model: SessionHistoryModel
    @State private var tab: Tab
    @State private var confirmingDelete = false

    enum Tab: Hashable { case conversation, details }

    init(model: SessionHistoryModel, tab: Tab = .conversation) {
        self.model = model
        _tab = State(initialValue: tab)
    }

    var body: some View {
        NavigationSplitView {
            List(model.sessions, selection: $model.selection) { entry in
                SessionRow(entry: entry).tag(entry.url)
            }
            .navigationSplitViewColumnWidth(min: 200, ideal: 230)
            .overlay {
                if model.sessions.isEmpty {
                    Text("No sessions yet").foregroundStyle(.secondary)
                }
            }
        } detail: {
            Group {
                if model.selection == nil {
                    Text("Select a session").foregroundStyle(.secondary)
                } else if tab == .conversation {
                    ConversationView(model: model)
                } else {
                    DetailsView(model: model)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    Picker("View", selection: $tab) {
                        Text("Conversation").tag(Tab.conversation)
                        Text("Details").tag(Tab.details)
                    }
                    .pickerStyle(.segmented)
                    .fixedSize()
                }
                ToolbarItemGroup(placement: .primaryAction) {
                    Button("Show in Finder", systemImage: "folder", action: model.showInFinder)
                    Menu("Export", systemImage: "square.and.arrow.up") {
                        Button("With Recordings and Pictures…") { model.export(withoutMedia: false) }
                        Button("Timeline Only…") { model.export(withoutMedia: true) }
                    }
                    Button("Delete", systemImage: "trash") { confirmingDelete = true }
                        .disabled(model.selectedIsLive)
                }
            }
            .disabled(model.selection == nil)
        }
        .confirmationDialog("Delete this session record?", isPresented: $confirmingDelete) {
            Button("Delete", role: .destructive, action: model.deleteSelected)
        } message: {
            Text("Its timeline, recordings and pictures are removed from this Mac.")
        }
        .alert("Session History", isPresented: Binding(get: { model.problem != nil }, set: { if !$0 { model.problem = nil } })) {
            Button("OK") { model.problem = nil }
        } message: {
            Text(model.problem ?? "")
        }
    }
}

private struct SessionRow: View {
    let entry: SessionListEntry

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                if entry.isLive {
                    Circle().fill(.red).frame(width: 7, height: 7)
                }
                Text(entry.startedAt.map { $0.formatted(date: .abbreviated, time: .shortened) } ?? entry.url.lastPathComponent)
                    .font(.body.weight(.medium))
            }
            Text(detail).font(.caption).foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
    }

    private var detail: String {
        if entry.isLive { return "Live" }
        guard let start = entry.startedAt, let end = entry.endedAt else { return entry.endReason ?? "Ending…" }
        let seconds = Int(end.timeIntervalSince(start).rounded())
        return "\(seconds / 60):\(String(format: "%02d", seconds % 60)) · \(entry.endReason ?? "ended")"
    }
}

private func clock(_ ms: Int) -> String {
    let seconds = ms / 1000
    return "\(seconds / 60):\(String(format: "%02d", seconds % 60))"
}

private struct ConversationView: View {
    @ObservedObject var model: SessionHistoryModel
    @State private var enlarged: PictureRef?

    var body: some View {
        let items = SessionStory.items(model.events, pictures: model.pictures)
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    if model.metadata?.recordsContent == false {
                        Text("This session was recorded without content: only timings and states were kept.")
                            .font(.callout).foregroundStyle(.secondary)
                    }
                    ForEach(items) { item in
                        StoryRow(item: item, model: model, enlarge: { enlarged = PictureRef(path: $0) })
                            .id(item.id)
                    }
                    if items.isEmpty {
                        Text(model.selectedIsLive ? "Waiting for the conversation to start…" : "Nothing was said in this session.")
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(20)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onChange(of: items.last?.id) {
                if model.selectedIsLive, let last = items.last?.id {
                    withAnimation { proxy.scrollTo(last, anchor: .bottom) }
                }
            }
        }
        .sheet(item: $enlarged) { picture in
            PictureSheet(url: model.mediaURL(picture.path)) { enlarged = nil }
        }
    }
}

private struct PictureRef: Identifiable {
    let path: String
    var id: String { path }
}

private struct StoryRow: View {
    let item: SessionStoryItem
    @ObservedObject var model: SessionHistoryModel
    let enlarge: (String) -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Text(clock(item.ms))
                .font(.caption.monospacedDigit())
                .foregroundStyle(.tertiary)
                .frame(width: 40, alignment: .trailing)
                .padding(.top, 2)
            content
        }
    }

    @ViewBuilder private var content: some View {
        switch item.kind {
        case .user(let text, let audio):
            HStack(alignment: .top, spacing: 8) {
                Text("You").font(.callout.weight(.semibold)).frame(width: 64, alignment: .leading)
                Text(text).textSelection(.enabled)
                if let audio {
                    Button {
                        model.play(audio)
                    } label: {
                        Image(systemName: model.playing == audio ? "stop.circle" : "play.circle")
                    }
                    .buttonStyle(.borderless)
                    .help("Play what you said")
                }
            }
        case .assistant(let text):
            HStack(alignment: .top, spacing: 8) {
                Text("OpenDive").font(.callout.weight(.semibold)).foregroundStyle(Theme.steel).frame(width: 64, alignment: .leading)
                Text(text).textSelection(.enabled)
            }
        case .activity(let text, let picture, let problem):
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: problem ? "exclamationmark.triangle.fill" : "cursorarrow.click.2")
                    .foregroundStyle(problem ? .orange : .secondary)
                    .frame(width: 64, alignment: .leading)
                VStack(alignment: .leading, spacing: 6) {
                    Text(text).foregroundStyle(problem ? .primary : .secondary).textSelection(.enabled)
                    if let picture, let url = model.mediaURL(picture), let image = NSImage(contentsOf: url) {
                        Button { enlarge(picture) } label: {
                            Image(nsImage: image).resizable().aspectRatio(contentMode: .fit)
                                .frame(width: 200)
                                .clipShape(RoundedRectangle(cornerRadius: 4))
                                .overlay(RoundedRectangle(cornerRadius: 4).stroke(.quaternary))
                        }
                        .buttonStyle(.plain)
                        .help("Show larger")
                    }
                }
            }
        case .note(let text):
            Text(text).font(.callout).foregroundStyle(.secondary).padding(.leading, 72)
        }
    }
}

private struct PictureSheet: View {
    let url: URL?
    let close: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            if let url, let image = NSImage(contentsOf: url) {
                Image(nsImage: image).resizable().aspectRatio(contentMode: .fit)
                    .frame(minWidth: 640, maxWidth: 1280, minHeight: 360, maxHeight: 720)
            } else {
                Text("The picture is missing.").foregroundStyle(.secondary).frame(width: 400, height: 200)
            }
            HStack {
                Text(url?.lastPathComponent ?? "").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Close", action: close).keyboardShortcut(.cancelAction)
            }
        }
        .padding(16)
    }
}

private struct DetailsView: View {
    @ObservedObject var model: SessionHistoryModel
    @State private var filter = ""
    @State private var selected: Int?

    private static let filters: [(title: String, prefix: String)] = [
        ("All", ""), ("User", "user."), ("Assistant", "assistant."), ("Actions", "action."),
        ("Service", "server."), ("Sent", "client."), ("Session", "session."),
    ]

    var body: some View {
        let shown = model.events.filter { filter.isEmpty || $0.kind.hasPrefix(filter) }
        VStack(alignment: .leading, spacing: 0) {
            SummaryHeader(summary: SessionSummary(events: model.events), metadata: model.metadata)
                .padding(12)
            Divider()
            HStack {
                Picker("Show", selection: $filter) {
                    ForEach(Self.filters, id: \.prefix) { Text($0.title).tag($0.prefix) }
                }
                .pickerStyle(.segmented)
                .fixedSize()
                Spacer()
                Text("\(shown.count) events").font(.caption).foregroundStyle(.secondary)
            }
            .padding(8)
            VSplitView {
                List(shown, id: \.seq, selection: $selected) { event in
                    Text(SessionTimeline.lines([event]).first ?? "")
                        .font(.system(.caption, design: .monospaced))
                        .lineLimit(1)
                }
                .frame(minHeight: 320)
                ScrollView {
                    Text(raw(shown.first { $0.seq == selected }))
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(10)
                }
                .frame(minHeight: 100, idealHeight: 160)
            }
        }
    }

    private func raw(_ event: SessionEvent?) -> String {
        guard let event, let line = try? event.jsonLine(),
              let object = try? JSONSerialization.jsonObject(with: line),
              let pretty = try? JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
        else { return "Select an event to see everything that was recorded for it." }
        return String(decoding: pretty, as: UTF8.self)
    }
}

private struct SummaryHeader: View {
    let summary: SessionSummary
    let metadata: SessionMetadata?

    var body: some View {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 4) {
            GridRow {
                label("Duration"); Text(seconds(summary.durationMilliseconds))
                label("Ended"); Text(summary.endReason ?? metadata?.endReason ?? "running")
            }
            GridRow {
                label("Said"); Text("\(summary.utterances) times, \(summary.transcripts) transcribed")
                label("Replies"); Text("\(summary.replies)")
            }
            GridRow {
                label("Actions"); Text(counts(summary.actionsByStatus))
                label("Codes"); Text(counts(summary.actionsByCode))
            }
            GridRow {
                label("Speech end → reply"); Text(latency(summary.firstReply))
                label("Reply → voice"); Text(latency(summary.voice))
            }
        }
        .font(.callout)
        .textSelection(.enabled)
    }

    private func label(_ text: String) -> some View {
        Text(text).foregroundStyle(.secondary)
    }

    private func seconds(_ ms: Int?) -> String {
        ms.map { String(format: "%.1f s", Double($0) / 1000) } ?? "–"
    }

    private func latency(_ stats: LatencyStats) -> String {
        guard !stats.values.isEmpty else { return "–" }
        return "median \(seconds(stats.median)), p90 \(seconds(stats.p90)), max \(seconds(stats.maximum))"
    }

    private func counts(_ values: [String: Int]) -> String {
        values.isEmpty ? "–" : values.sorted { $0.value > $1.value }.map { "\($0.key) \($0.value)" }.joined(separator: ", ")
    }
}
