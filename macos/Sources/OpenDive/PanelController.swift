import AppKit
import OpenDiveCore
import SwiftUI

private final class SessionPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

private final class PanelHost<Content: View>: NSHostingView<Content> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

@MainActor
final class PanelController: NSObject, NSWindowDelegate {
    private(set) var machine = SessionMachine()
    var phase: Phase { machine.phase }
    var onPhaseChange: ((Phase) -> Void)?
    var onStartRequested: (() -> Void)?
    var openSettings: () -> Void = {}
    var openHistory: () -> Void = {}
    var toggleDetails: () -> Void = {}

    let window: NSWindow
    let barWindow: NSWindow
    private let model = PanelModel()
    private let bar = SessionBarModel()
    private var transition: Task<Void, Never>?
    private static let barOriginKey = "barOrigin"
    private static let pinnedKey = "windowPinned"

    override init() {
        window = NSWindow(
            contentRect: NSRect(origin: .zero, size: Layout.windowSize),
            styleMask: [.titled, .closable, .miniaturizable, .fullSizeContentView],
            backing: .buffered, defer: false
        )
        barWindow = SessionPanel(
            contentRect: NSRect(origin: .zero, size: Layout.barSize),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered, defer: false
        )
        super.init()

        for surface in [window, barWindow] {
            surface.isOpaque = false
            surface.backgroundColor = .clear
            surface.isReleasedWhenClosed = false
            surface.animationBehavior = .none
        }

        window.title = "OpenDive"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.titlebarSeparatorStyle = .none
        window.hasShadow = true
        window.delegate = self
        model.pinned = UserDefaults.standard.bool(forKey: Self.pinnedKey)
        window.level = model.pinned ? .floating : .normal
        centerWindow(on: NSScreen.main)

        let content = WindowContent(
            model: model,
            titleBarHeight: Layout.titleBarHeight,
            start: { [weak self] in self?.requestStart() },
            pin: { [weak self] in self?.togglePin() },
            history: { [weak self] in self?.openHistory() },
            settings: { [weak self] in self?.openSettings() }
        )
        window.contentView = glass(content, in: window, radius: Layout.windowRadius)

        barWindow.title = "OpenDive Session"
        barWindow.level = .floating
        barWindow.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        barWindow.hidesOnDeactivate = false
        barWindow.canHide = false
        barWindow.hasShadow = false
        let strip = BarContent(
            model: bar,
            stop: { [weak self] in self?.stop() },
            details: { [weak self] in self?.toggleDetails() },
            moved: { [weak self] in self?.barMoved() }
        )
        barWindow.contentView = glass(strip, in: barWindow, radius: Layout.barRadius)

        NotificationCenter.default.addObserver(
            self, selector: #selector(screensChanged),
            name: NSApplication.didChangeScreenParametersNotification, object: nil
        )
    }

    private func glass<Content: View>(_ content: Content, in window: NSWindow, radius: CGFloat = 0) -> NSView {
        let glass = NSVisualEffectView(frame: NSRect(origin: .zero, size: window.frame.size))
        glass.blendingMode = .behindWindow
        glass.material = .underWindowBackground
        glass.state = .active
        glass.wantsLayer = true
        if radius > 0 {
            glass.layer?.cornerRadius = radius
            glass.layer?.masksToBounds = true
        }
        let host = PanelHost(rootView: content.ignoresSafeArea())
        host.sizingOptions = []
        host.frame = glass.bounds
        host.autoresizingMask = [.width, .height]
        glass.addSubview(host)
        return glass
    }

    func showWindow() {
        guard phase == .window else { return }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        close()
        return false
    }

    func close() {
        guard machine.close() else { return }
        window.orderOut(nil)
        onPhaseChange?(phase)
    }

    func reopen() {
        if machine.reopen() {
            centerWindow(on: NSScreen.main)
            onPhaseChange?(phase)
        }
        if phase == .bar {
            barWindow.orderFrontRegardless()
        } else {
            showWindow()
        }
    }

    private func togglePin() {
        model.pinned.toggle()
        window.level = model.pinned ? .floating : .normal
        UserDefaults.standard.set(model.pinned, forKey: Self.pinnedKey)
    }

    func setPreparing(_ preparing: Bool) {
        model.preparing = preparing
    }

    func showNotice(_ text: String?) {
        model.notice = text
    }

    private func requestStart() {
        guard phase == .window, !model.preparing else { return }
        if let onStartRequested { onStartRequested() } else { start() }
    }

    func waitForTransition() async {
        await transition?.value
    }

    func start() {
        guard machine.start() else { return }
        transition?.cancel()
        model.notice = nil
        model.preparing = false
        model.pressed = true
        transition = Task { [weak self] in
            try? await Task.sleep(for: .seconds(Morph.startDelay))
            guard let self, !Task.isCancelled else { return }
            self.positionBar()
            await self.switchWindows(to: .toBar)
        }
        onPhaseChange?(phase)
    }

    func setDetailsShown(_ shown: Bool) {
        bar.detailsShown = shown
    }

    func stop() {
        guard machine.stop() else { return }
        transition?.cancel()
        model.pressed = false
        bar.reset()
        centerWindow(on: barWindow.screen ?? window.screen)
        transition = Task { [weak self] in
            guard !Task.isCancelled else { return }
            await self?.switchWindows(to: .toWindow)
        }
        onPhaseChange?(phase)
    }

    private func switchWindows(to direction: Phase) async {
        let starting = direction == .toBar
        let incoming = starting ? barWindow : window
        let outgoing = starting ? window : barWindow
        let fade = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion && outgoing.isVisible
        incoming.alphaValue = fade ? 0 : 1
        if starting {
            incoming.orderFrontRegardless()
        } else {
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.makeKeyAndOrderFront(nil)
            NSApp.activate()
        }
        if fade {
            await NSAnimationContext.runAnimationGroup { context in
                context.duration = Morph.crossfadeDuration
                incoming.animator().alphaValue = 1
                outgoing.animator().alphaValue = 0
            }
        }
        guard !Task.isCancelled else { return }
        outgoing.orderOut(nil)
        outgoing.alphaValue = 1
        if starting && NSApp.isActive && NSApp.keyWindow == nil {
            NSApp.deactivate()
        }
        model.pressed = false
        machine.finishTransition(from: direction)
        onPhaseChange?(phase)
    }

    func updateTranscript(_ text: String, isFinal: Bool = true) {
        guard machine.isInSession else { return }
        bar.updateTranscript(text, isFinal: isFinal)
    }

    func updateLevel(_ level: Double) {
        guard machine.isInSession else { return }
        bar.updateLevel(level)
    }

    func updateStatus(_ status: String?) {
        guard machine.isInSession else { return }
        bar.updateStatus(status)
    }

    private func centerWindow(on screen: NSScreen?) {
        guard let screen = screen ?? NSScreen.main else { return }
        let frame = Layout.windowFrame(in: screen.frame)
        window.setFrame(window.constrainFrameRect(frame, to: screen), display: true)
    }

    @objc private func screensChanged() {
        if phase == .bar { positionBar() }
    }

    private func positionBar() {
        var saved: CGPoint?
        if let stored = UserDefaults.standard.dictionary(forKey: Self.barOriginKey),
           let x = stored["x"] as? Double, let y = stored["y"] as? Double {
            saved = CGPoint(x: x, y: y)
        }
        let previous = saved.flatMap { point in NSScreen.screens.first { $0.frame.contains(point) } }
        guard let screen = previous ?? window.screen ?? NSScreen.main else { return }
        let frame = Layout.barFrame(in: screen.visibleFrame, savedOrigin: previous == nil ? nil : saved)
        barWindow.setFrame(frame, display: true)
    }

    private func barMoved() {
        guard phase == .bar, let visible = barWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame else { return }
        let frame = Layout.barFrame(in: visible, savedOrigin: barWindow.frame.origin)
        barWindow.setFrameOrigin(frame.origin)
        UserDefaults.standard.set(["x": frame.origin.x, "y": frame.origin.y], forKey: Self.barOriginKey)
    }
}
