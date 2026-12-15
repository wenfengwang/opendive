import AppKit
import SwiftUI

@main
struct OpenDive: App {
    @State private var panel = Panel()

    var body: some Scene {
        Window("OpenDive", id: "panel") {
            Companion(panel: panel)
                .background(WindowStyle(pinned: panel.pinned, compact: panel.compact))
                .onReceive(NSWorkspace.shared.notificationCenter.publisher(
                    for: NSWorkspace.sessionDidResignActiveNotification
                )) { _ in panel.end() }
                .onReceive(NSWorkspace.shared.notificationCenter.publisher(
                    for: NSWorkspace.willSleepNotification
                )) { _ in panel.end() }
                .onReceive(DistributedNotificationCenter.default().publisher(
                    for: Notification.Name("com.apple.screenIsLocked")
                )) { _ in panel.end() }
                .onReceive(NotificationCenter.default.publisher(
                    for: NSApplication.willTerminateNotification
                )) { _ in panel.end() }
                .onReceive(NotificationCenter.default.publisher(
                    for: NSWindow.willCloseNotification
                )) { note in
                    if (note.object as? NSWindow)?.identifier?.rawValue == "panel" {
                        panel.end()
                    }
                }
                .onDisappear { panel.end() }
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 510, height: 525)
    }
}

private struct WindowStyle: NSViewRepresentable {
    let pinned: Bool
    let compact: Bool

    final class Anchor: NSView {
        var expandedHeight: CGFloat?
        var pinned = false
        var compact = false

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            apply()
        }

        func apply() {
            guard let window else { return }
            window.identifier = .init("panel")
            window.isRestorable = false
            window.level = pinned ? .floating : .normal
            window.isOpaque = false
            window.backgroundColor = .clear
            var frame = window.frame
            if compact, expandedHeight == nil {
                expandedHeight = frame.height
                frame.size.height = 244
            } else if !compact, let height = expandedHeight {
                expandedHeight = nil
                frame.size.height = height
            } else {
                return
            }
            frame.origin.y = window.frame.maxY - frame.height
            window.setFrame(frame, display: true, animate: false)
        }
    }

    func makeNSView(context: Context) -> Anchor { Anchor() }
    func updateNSView(_ view: Anchor, context: Context) {
        view.pinned = pinned
        view.compact = compact
        view.apply()
    }
}

extension Color {
    static let lagoon = Color(red: 0.03, green: 0.54, blue: 0.53)
}
