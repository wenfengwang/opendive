import AppKit
import Observation
import OpenDiveCore
import os
import SwiftUI

/// Points and circles OpenDive draws to show the user something. Each screen gets a transparent,
/// click-through window above normal windows that screen capture never sees. Marks fade on
/// their own after a few seconds; `clear()` removes them at once.
@MainActor
final class MarkOverlay {
    static let lifetime: Duration = .seconds(4)
    static let fadeDuration = 0.35
    static let maxMarks = 6
    static let maxLabelLength = 48

    private static let log = Logger(subsystem: "ai.opendive.mac", category: "marks")

    private var windows: [CGDirectDisplayID: MarkWindow] = [:]
    private var expiries: [UUID: Task<Void, Never>] = [:]
    private var screenObserver: NSObjectProtocol?

    init() {}

    /// Points at a global CG point (top-left origin of the main display).
    func point(at location: CGPoint, label: String?) {
        add(.point, at: location, label: label)
    }

    /// Circles an area of `size` points centred on a global CG point.
    func circle(center: CGPoint, size: CGSize, label: String?) {
        add(.circle(size: size, seed: UInt64.random(in: .min ... .max)), at: center, label: label)
    }

    func clear() {
        for task in expiries.values { task.cancel() }
        expiries.removeAll()
        for window in windows.values {
            window.layer.marks.removeAll()
            window.orderOut(nil)
        }
    }

    /// Clears marks, closes the windows and stops watching displays. Call on Stop and quit.
    func tearDown() {
        clear()
        for window in windows.values { window.close() }
        windows.removeAll()
        if let screenObserver { NotificationCenter.default.removeObserver(screenObserver) }
        screenObserver = nil
    }

    // MARK: Drawing

    private func add(_ kind: Mark.Kind, at location: CGPoint, label: String?) {
        observeScreensIfNeeded()
        guard let screen = Self.screen(containing: location), let id = screen.displayID else {
            Self.log.notice("Mark is off every screen; skipped")
            return
        }
        let window = windows[id] ?? makeWindow(for: screen, id: id)
        let origin = Self.cgFrame(of: screen).origin
        let mark = Mark(
            kind: kind,
            center: CGPoint(x: location.x - origin.x, y: location.y - origin.y),
            label: label.map(Self.trimmed)
        )

        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
            window.layer.marks.append(mark)
        }
        if !window.isVisible { window.orderFrontRegardless() }
        dropOldestIfNeeded()

        expiries[mark.id] = Task { [weak self] in
            try? await Task.sleep(for: Self.lifetime)
            guard !Task.isCancelled else { return }
            self?.remove(mark.id)
        }

        if let label = mark.label {
            NSAccessibility.post(
                element: NSApp as Any,
                notification: .announcementRequested,
                userInfo: [.announcement: label, .priority: NSAccessibilityPriorityLevel.high.rawValue]
            )
        }
    }

    private func remove(_ id: UUID) {
        expiries[id]?.cancel()
        expiries[id] = nil
        for window in windows.values where window.layer.marks.contains(where: { $0.id == id }) {
            withAnimation(.easeOut(duration: Self.fadeDuration)) {
                window.layer.marks.removeAll { $0.id == id }
            }
            if window.layer.marks.isEmpty {
                // Let the fade finish before hiding the window.
                Task { [weak window] in
                    try? await Task.sleep(for: .seconds(Self.fadeDuration + 0.05))
                    if let window, window.layer.marks.isEmpty { window.orderOut(nil) }
                }
            }
        }
    }

    private func dropOldestIfNeeded() {
        let all = windows.values.flatMap { $0.layer.marks }.sorted { $0.createdAt < $1.createdAt }
        for mark in all.dropLast(Self.maxMarks) { remove(mark.id) }
    }

    private func makeWindow(for screen: NSScreen, id: CGDirectDisplayID) -> MarkWindow {
        let window = MarkWindow(screen: screen)
        windows[id] = window
        return window
    }

    private static func trimmed(_ label: String) -> String {
        let flat = label.replacingOccurrences(of: "\n", with: " ")
        return flat.count > maxLabelLength ? String(flat.prefix(maxLabelLength - 1)) + "…" : flat
    }

    // MARK: Screens

    private func observeScreensIfNeeded() {
        guard screenObserver == nil else { return }
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.screensChanged() }
        }
    }

    /// Positions are no longer right after a display change, so marks go and windows are rebuilt.
    private func screensChanged() {
        Self.log.info("Displays changed; clearing marks")
        clear()
        for window in windows.values { window.close() }
        windows.removeAll()
    }

    /// The screen's frame in global CG coordinates (origin top-left of the main display).
    static func cgFrame(of screen: NSScreen) -> CGRect {
        let mainHeight = NSScreen.screens.first?.frame.height ?? screen.frame.height
        let f = screen.frame
        return CGRect(x: f.minX, y: mainHeight - f.maxY, width: f.width, height: f.height)
    }

    static func screen(containing point: CGPoint) -> NSScreen? {
        NSScreen.screens.first { cgFrame(of: $0).contains(point) }
    }
}

extension NSScreen {
    var displayID: CGDirectDisplayID? {
        (deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value
    }
}

// MARK: - Model

struct Mark: Identifiable, Equatable {
    enum Kind: Equatable {
        case point
        case circle(size: CGSize, seed: UInt64)
    }

    let id = UUID()
    let kind: Kind
    /// In the overlay view, origin top-left.
    let center: CGPoint
    let label: String?
    let createdAt = Date()
}

@MainActor
@Observable
final class MarkLayer {
    var marks: [Mark] = []
}

// MARK: - Window

private final class MarkWindow: NSWindow {
    let layer = MarkLayer()

    init(screen: NSScreen) {
        super.init(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        ignoresMouseEvents = true
        isReleasedWhenClosed = false
        animationBehavior = .none
        level = .statusBar
        collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
        sharingType = .none
        let host = NSHostingView(rootView: MarkCanvas(layer: layer))
        host.sizingOptions = []
        contentView = host
        setFrame(screen.frame, display: false)
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

// MARK: - Views

private struct MarkCanvas: View {
    let layer: MarkLayer

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .topLeading) {
                ForEach(layer.marks) { mark in
                    MarkView(mark: mark, bounds: CGRect(origin: .zero, size: proxy.size))
                        .transition(.opacity)
                }
            }
            .frame(width: proxy.size.width, height: proxy.size.height, alignment: .topLeading)
        }
        .ignoresSafeArea()
        // The label is announced when the mark appears; the drawing itself is decoration.
        .accessibilityHidden(true)
    }
}

private struct MarkView: View {
    let mark: Mark
    let bounds: CGRect

    var body: some View {
        ZStack(alignment: .topLeading) {
            switch mark.kind {
            case .point:
                PointDot(center: mark.center)
            case .circle(let size, let seed):
                HandDrawnCircle(points: MarkGeometry.handDrawnEllipse(center: mark.center, size: size, seed: seed))
            }
            if let label = mark.label {
                MarkLabel(text: label, anchor: anchor, bounds: bounds)
            }
        }
    }

    /// The area the label sits next to.
    private var anchor: CGRect {
        switch mark.kind {
        case .point:
            return CGRect(x: mark.center.x - PointDot.size / 2, y: mark.center.y - PointDot.size / 2,
                          width: PointDot.size, height: PointDot.size)
        case .circle(let size, _):
            let r = MarkGeometry.ellipseRadii(for: size)
            return CGRect(x: mark.center.x - r.width, y: mark.center.y - r.height, width: r.width * 2, height: r.height * 2)
        }
    }
}

private struct PointDot: View {
    static let size: CGFloat = 16
    let center: CGPoint
    @State private var rippled = false

    var body: some View {
        ZStack {
            Circle()
                .stroke(Theme.steel, lineWidth: 2)
                .frame(width: 44, height: 44)
                .scaleEffect(rippled ? 1 : 0.35)
                .opacity(rippled ? 0 : 0.7)
            Circle()
                .fill(Theme.steel)
                .frame(width: Self.size - 4, height: Self.size - 4)
                .overlay(Circle().stroke(Color.white, lineWidth: 2.5))
                .shadow(color: .black.opacity(0.28), radius: 4, y: 1)
        }
        .frame(width: 44, height: 44)
        .position(center)
        .onAppear {
            guard !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else {
                rippled = true
                return
            }
            withAnimation(.easeOut(duration: 0.9)) { rippled = true }
        }
    }
}

private struct HandDrawnCircle: View {
    let points: [CGPoint]
    @State private var drawn: CGFloat = 0

    var body: some View {
        let path = StrokePath(points: points)
        ZStack {
            // A soft white halo keeps the stroke visible on dark and busy backgrounds.
            path.trim(from: 0, to: drawn)
                .stroke(Color.white.opacity(0.85), style: StrokeStyle(lineWidth: 6.5, lineCap: .round, lineJoin: .round))
            path.trim(from: 0, to: drawn)
                .stroke(Theme.steel, style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round))
        }
        .shadow(color: .black.opacity(0.18), radius: 3, y: 1)
        .onAppear {
            guard !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else {
                drawn = 1
                return
            }
            withAnimation(.easeOut(duration: 0.45)) { drawn = 1 }
        }
    }
}

private struct StrokePath: Shape {
    let points: [CGPoint]

    func path(in rect: CGRect) -> Path {
        var path = Path()
        guard let first = points.first else { return path }
        path.move(to: first)
        // Midpoint quadratic curves smooth the polyline into one flowing stroke.
        for (a, b) in zip(points, points.dropFirst()) {
            path.addQuadCurve(to: CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2), control: a)
        }
        if let last = points.last { path.addLine(to: last) }
        return path
    }
}

private struct MarkLabel: View {
    static let font = NSFont.systemFont(ofSize: 13, weight: .semibold)
    static let padding = CGSize(width: 10, height: 5)
    static let maxWidth: CGFloat = 320

    let text: String
    let anchor: CGRect
    let bounds: CGRect

    var body: some View {
        let size = labelSize
        let origin = MarkGeometry.labelOrigin(labelSize: size, below: anchor, in: bounds)
        Text(verbatim: text)
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Theme.titleInk)
            .lineLimit(1)
            .truncationMode(.tail)
            .padding(.horizontal, Self.padding.width)
            .padding(.vertical, Self.padding.height)
            .frame(width: size.width, height: size.height)
            .background(Capsule().fill(Theme.surface))
            .overlay(Capsule().stroke(Theme.hairline, lineWidth: 1))
            .shadow(color: .black.opacity(0.16), radius: 6, y: 2)
            .offset(x: origin.x, y: origin.y)
    }

    private var labelSize: CGSize {
        let text = (self.text as NSString).size(withAttributes: [.font: Self.font])
        return CGSize(
            width: min(ceil(text.width) + Self.padding.width * 2 + 2, Self.maxWidth),
            height: ceil(text.height) + Self.padding.height * 2
        )
    }
}
