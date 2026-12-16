import AppKit
import AVFoundation
import OpenDiveCore
import SwiftUI

/// The Session History window: recorded sessions, each told as a conversation for people and as
/// a full timeline for developers. The session being recorded updates while it runs.
@MainActor
final class SessionHistoryController: NSObject, NSWindowDelegate {
    var liveDirectory: () -> URL? = { nil }
    var onClose: (() -> Void)?
    var onWindowsChanged: (() -> Void)?

    private var window: NSWindow?
    private var model: SessionHistoryModel?

    var isKeyWindow: Bool { window?.isKeyWindow == true }
    var windowNumbers: [Int] { window.map { [$0.windowNumber] } ?? [] }

    func show() {
        if window == nil {
            let model = SessionHistoryModel(liveDirectory: liveDirectory)
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 980, height: 660),
                styleMask: [.titled, .closable, .resizable, .miniaturizable],
                backing: .buffered,
                defer: false
            )
            window.title = "Session History"
            window.isReleasedWhenClosed = false
            window.delegate = self
            window.contentMinSize = NSSize(width: 720, height: 420)
            window.contentView = NSHostingView(rootView: SessionHistoryView(model: model))
            window.center()
            self.window = window
            self.model = model
            model.start()
        }
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate()
        onWindowsChanged?()
    }

    func close() { window?.close() }

    func windowWillClose(_ notification: Notification) {
        model?.stop()
        model = nil
        window = nil
        onWindowsChanged?()
        DispatchQueue.main.async { [weak self] in self?.onClose?() }
    }
}

struct SessionListEntry: Identifiable, Equatable {
    let url: URL
    let startedAt: Date?
    let endedAt: Date?
    let endReason: String?
    let isLive: Bool

    var id: URL { url }
}

@MainActor
final class SessionHistoryModel: ObservableObject {
    @Published private(set) var sessions: [SessionListEntry] = []
    @Published var selection: URL? {
        didSet { if selection != oldValue { open(selection) } }
    }
    @Published private(set) var events: [SessionEvent] = []
    @Published private(set) var pictures: [Int] = []
    @Published private(set) var metadata: SessionMetadata?
    @Published private(set) var playing: String?
    @Published var problem: String?

    private let liveDirectory: () -> URL?
    private var tail: SessionEventTail?
    private var refresh: Task<Void, Never>?
    private var player: AVAudioPlayer?
    private var ticks = 0

    init(liveDirectory: @escaping () -> URL?) {
        self.liveDirectory = liveDirectory
    }

    var selectedIsLive: Bool { selection != nil && selection == liveDirectory() }

    func start() {
        reloadList()
        selection = sessions.first?.url
        refresh = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                self?.tick()
            }
        }
    }

    func stop() {
        refresh?.cancel()
        refresh = nil
        player?.stop()
    }

    private func tick() {
        ticks += 1
        if ticks % 3 == 0 { reloadList() }
        guard let selection else { return }
        let added = tail?.readNew() ?? []
        if !added.isEmpty { events.append(contentsOf: added) }
        if selectedIsLive || !added.isEmpty { loadPictures(selection) }
        if metadata?.endedAt == nil { metadata = Self.metadata(selection) }
    }

    func reloadList() {
        let live = liveDirectory()
        sessions = SessionArchive.sessions(in: SessionRecorder.defaultRoot).map { url in
            let metadata = Self.metadata(url)
            return SessionListEntry(url: url, startedAt: metadata?.startedAt, endedAt: metadata?.endedAt,
                                    endReason: metadata?.endReason, isLive: url == live)
        }
    }

    private func open(_ url: URL?) {
        player?.stop()
        playing = nil
        guard let url else {
            tail = nil
            events = []
            pictures = []
            metadata = nil
            return
        }
        var tail = SessionEventTail(file: url.appendingPathComponent("events.jsonl"))
        events = tail.readNew()
        self.tail = tail
        metadata = Self.metadata(url)
        loadPictures(url)
    }

    private func loadPictures(_ url: URL) {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: url.appendingPathComponent("frames").path)) ?? []
        let found = names.compactMap { Int($0.prefix { $0.isNumber }) }.sorted()
        if found != pictures { pictures = found }
    }

    private static func metadata(_ url: URL) -> SessionMetadata? {
        SessionMetadata.read(from: url)
    }

    func mediaURL(_ path: String) -> URL? {
        selection?.appendingPathComponent(path)
    }

    func play(_ path: String) {
        if playing == path {
            player?.stop()
            playing = nil
            return
        }
        guard let url = mediaURL(path), let player = try? AVAudioPlayer(contentsOf: url) else {
            problem = "Could not play the recording."
            return
        }
        self.player?.stop()
        self.player = player
        player.play()
        playing = path
        let duration = player.duration
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(duration + 0.2))
            if self?.playing == path { self?.playing = nil }
        }
    }

    func showInFinder() {
        guard let selection else { return }
        NSWorkspace.shared.activateFileViewerSelecting([selection])
    }

    func export(withoutMedia: Bool) {
        guard let selection else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "opendive-\(selection.lastPathComponent)\(withoutMedia ? "-timeline" : "").zip"
        panel.allowedContentTypes = [.zip]
        guard panel.runModal() == .OK, let destination = panel.url else { return }
        Task.detached(priority: .userInitiated) {
            do {
                try SessionExport.zip(selection, to: destination, withoutMedia: withoutMedia)
                await MainActor.run { NSWorkspace.shared.activateFileViewerSelecting([destination]) }
            } catch {
                await MainActor.run { [weak self] in self?.problem = error.localizedDescription }
            }
        }
    }

    func deleteSelected() {
        guard let selection, !selectedIsLive else { return }
        do {
            try FileManager.default.removeItem(at: selection)
        } catch {
            problem = "Could not delete the session: \(error.localizedDescription)"
            return
        }
        reloadList()
        self.selection = sessions.first?.url
    }
}
