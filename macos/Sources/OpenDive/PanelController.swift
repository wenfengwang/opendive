import AppKit
import OpenDiveCore
import QuartzCore
import SwiftUI

/// A borderless panel that is either the start window or the floating bar.
final class OpenDivePanel: NSPanel {
    var acceptsKey = true
    override var canBecomeKey: Bool { acceptsKey }
    override var canBecomeMain: Bool { acceptsKey }
}

/// Owns the one panel and drives the window ⇄ bar morph frame by frame.
@MainActor
final class PanelController: NSObject {
    private(set) var machine = SessionMachine()
    var onPhaseChange: ((Phase) -> Void)?
    var openSettings: () -> Void = {}

    private let model = PanelModel()
    private let panel: OpenDivePanel
    private var current: MorphState
    private var morph: Morph?
    private var morphStart: CFTimeInterval = 0
    private var displayLink: CADisplayLink?

    private static let barOriginKey = "barOrigin"

    override init() {
        let visible = (NSScreen.main ?? NSScreen.screens[0]).visibleFrame
        let frame = Layout.windowFrame(in: visible)
        current = .window(frame)
        panel = OpenDivePanel(
            contentRect: frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        super.init()

        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isMovable = false            // moved by PointerArea, never by AppKit
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.appearance = NSAppearance(named: .aqua)   // the design is light-only for now
        panel.title = "OpenDive"

        let actions = PanelActions(
            start: { [weak self] in self?.start() },
            stop: { [weak self] in self?.stop() },
            close: { [weak self] in self?.close() },
            minimize: { NSApp.hide(nil) },
            openSettings: { [weak self] in self?.openSettings() },
            barMoved: { [weak self] in self?.barMoved() }
        )
        let host = NSHostingView(rootView: PanelRoot(model: model, actions: actions))
        host.sizingOptions = []
        host.wantsLayer = true
        if let layer = host.layer {
            layer.backgroundColor = NSColor.white.cgColor
            layer.cornerCurve = .continuous
            layer.masksToBounds = true            // clips SwiftUI and AppKit contents alike
            layer.borderWidth = 0.5
            layer.borderColor = NSColor.black.withAlphaComponent(0.08).cgColor
        }
        panel.contentView = host

        applyWindowBehaviour()
        apply(current)
    }

    var phase: Phase { machine.phase }

    func setBarHovered(_ hovered: Bool) { model.barHovered = hovered }


    // MARK: Journey

    func showWindow() {
        guard machine.phase == .window else { return }
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    func start() {
        guard machine.start() else { return }
        model.barHovered = false
        applyBarBehaviour()
        run(Morph.open(from: current, to: barFrame()))
        changed()
    }

    func stop() {
        guard machine.stop() else { return }
        model.barHovered = false
        run(Morph.close(from: current, to: windowFrame()))
        changed()
    }

    func close() {
        guard machine.close() else { return }
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.15
            panel.animator().alphaValue = 0
        }, completionHandler: { [weak self] in
            Task { @MainActor in
                self?.panel.orderOut(nil)
                self?.panel.alphaValue = 1
            }
        })
        changed()
    }

    /// Dock icon, menu bar item or relaunch: bring the window back.
    func reopen() {
        if machine.reopen() {
            current = .window(windowFrame())
            apply(current)
            panel.alphaValue = 0
            panel.makeKeyAndOrderFront(nil)
            NSApp.activate()
            NSAnimationContext.runAnimationGroup { ctx in
                ctx.duration = 0.2
                panel.animator().alphaValue = 1
            }
            changed()
        } else {
            showWindow()
        }
    }

    // MARK: Morph

    private func run(_ next: Morph) {
        if NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            crossfade(to: next.to)
            return
        }
        morph = next
        morphStart = CACurrentMediaTime()
        if displayLink == nil, let view = panel.contentView {
            let link = view.displayLink(target: self, selector: #selector(tick(_:)))
            link.add(to: .main, forMode: .common)
            displayLink = link
        }
    }

    @objc private func tick(_ link: CADisplayLink) {
        guard let morph else { return }
        let t = CACurrentMediaTime() - morphStart
        current = morph.state(at: t)
        apply(current)
        if t >= morph.duration { finish() }
    }

    private func crossfade(to state: MorphState) {
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.12
            panel.animator().alphaValue = 0
        }, completionHandler: { [weak self] in
            Task { @MainActor in
                guard let self else { return }
                self.current = state
                self.apply(state)
                NSAnimationContext.runAnimationGroup { ctx in
                    ctx.duration = 0.16
                    self.panel.animator().alphaValue = 1
                }
                self.finish()
            }
        })
    }

    private func finish() {
        displayLink?.invalidate()
        displayLink = nil
        morph = nil
        apply(current)
        machine.finishMorph()
        switch machine.phase {
        case .window:
            applyWindowBehaviour()
            panel.makeKey()
        case .bar:
            applyBarBehaviour()
        default:
            break
        }
        changed()
    }

    private func apply(_ state: MorphState) {
        // Sub-point positions keep the motion smooth; snap to whole points once at rest so text stays crisp.
        panel.setFrame(morph == nil ? state.frame.snapped : state.frame, display: true)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        panel.contentView?.layer?.cornerRadius = state.cornerRadius
        CATransaction.commit()
        model.windowContent = state.windowContent
        model.barContent = state.barContent
        panel.invalidateShadow()
    }

    // MARK: Window behaviour

    private func applyWindowBehaviour() {
        panel.level = .normal
        panel.collectionBehavior = [.managed, .fullScreenNone]
        panel.acceptsKey = true
    }

    /// The bar floats above other apps on every Space and never takes focus from the user's work.
    private func applyBarBehaviour() {
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        panel.acceptsKey = false
        if panel.isKeyWindow { panel.resignKey() }
    }

    // MARK: Geometry

    private var visibleFrame: CGRect {
        (panel.screen ?? NSScreen.main ?? NSScreen.screens[0]).visibleFrame
    }

    private func windowFrame() -> CGRect {
        Layout.windowFrame(in: visibleFrame)
    }

    private func barFrame() -> CGRect {
        var saved: CGPoint?
        if let stored = UserDefaults.standard.dictionary(forKey: Self.barOriginKey),
           let x = stored["x"] as? Double, let y = stored["y"] as? Double {
            saved = CGPoint(x: x, y: y)
        }
        return Layout.barFrame(in: visibleFrame, savedOrigin: saved)
    }

    private func barMoved() {
        guard machine.phase == .bar else { return }
        let frame = Layout.barFrame(in: visibleFrame, savedOrigin: panel.frame.origin)
        panel.setFrameOrigin(frame.origin)
        current = .bar(frame)
        UserDefaults.standard.set(["x": frame.origin.x, "y": frame.origin.y], forKey: Self.barOriginKey)
    }

    private func changed() {
        onPhaseChange?(machine.phase)
    }
}

private extension CGRect {
    var snapped: CGRect {
        CGRect(x: origin.x.rounded(), y: origin.y.rounded(), width: width.rounded(), height: height.rounded())
    }
}
