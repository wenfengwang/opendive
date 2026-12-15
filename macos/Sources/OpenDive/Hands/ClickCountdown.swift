import AppKit
import OpenDiveCore
import SwiftUI

@MainActor
final class ClickCountdown {
    enum Result { case elapsed, early, cancelled }
    private var panel: NSPanel?
    private var pending: (SessionCommand, (ScreenFrame, [UInt8]))?

    func cancel() {
        pending = nil
        panel?.orderOut(nil)
        panel = nil
    }

    func observe(_ frame: ScreenFrame, _ thumbnail: [UInt8]) {
        guard let (command, baseline) = pending, frame.capturedAt >= baseline.0.capturedAt else { return }
        if !SessionEngine.isFresh(command, from: baseline, to: (frame, thumbnail)) { cancel() }
    }

    func wait(at point: CGPoint, command: SessionCommand, frame: (ScreenFrame, [UInt8]),
              milliseconds: Int, monitor: TakeoverMonitor, autoClick: Bool) async throws -> Result {
        guard monitor.mode == .eventTap, !monitor.userIsInControl, panel == nil,
              let screen = NSScreen.screens.first(where: {
                  ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ==
                    frame.0.geometry.displayID
              }) else { return .cancelled }
        let window = NSPanel(contentRect: screen.frame, styleMask: [.borderless, .nonactivatingPanel],
                             backing: .buffered, defer: false)
        window.isOpaque = false
        window.isReleasedWhenClosed = false
        window.backgroundColor = .clear
        window.level = .statusBar
        window.ignoresMouseEvents = true
        window.hasShadow = false
        window.hidesOnDeactivate = false
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        let bounds = frame.0.geometry.screenFrame
        let center = CGPoint(x: point.x - bounds.minX, y: point.y - bounds.minY)
        let seconds = Double(min(30_000, max(autoClick ? 3000 : 6000, milliseconds))) / 1000
        let timer = CountdownMarker(point: center, duration: seconds, autoClick: autoClick)
        window.contentView = NSHostingView(rootView: timer)
        window.setFrame(screen.frame, display: true)
        pending = (command, frame)
        panel = window
        window.orderFrontRegardless()
        monitor.beginConfirmation()
        defer {
            if panel === window { cancel() }
            monitor.endConfirmation()
        }
        let deadline = ContinuousClock.now + .seconds(seconds)
        while panel === window, monitor.mode == .eventTap, !monitor.userIsInControl, window.isVisible {
            try Task.checkCancellation()
            if monitor.acceptedEarly { return .early }
            if ContinuousClock.now >= deadline { return autoClick ? .elapsed : .cancelled }
            try await Task.sleep(for: .milliseconds(20))
        }
        return .cancelled
    }
}

private struct CountdownMarker: View {
    let point: CGPoint
    let duration: Double
    let autoClick: Bool
    private let start = ContinuousClock.now

    var body: some View {
        GeometryReader { space in
            TimelineView(.periodic(from: .now, by: 0.1)) { _ in
                let difference = start.duration(to: .now).components
                let elapsed = Double(difference.seconds) + Double(difference.attoseconds) / 1e18
                let left = max(0, duration - elapsed)
                ZStack {
                    Circle().fill(.black.opacity(0.62))
                    Circle().trim(from: 0, to: left / duration).stroke(.white, lineWidth: 3)
                        .rotationEffect(.degrees(-90))
                    Circle().fill(.white).frame(width: 5, height: 5)
                }
                .frame(width: 28, height: 28)
                .position(point)
                let seconds = Int(ceil(left))
                Text(autoClick ? "Click in \(seconds)s   ·   Tab now   ·   Esc cancel" :
                         "Tab to click   ·   Cancels in \(seconds)s")
                    .font(.system(size: 12, weight: .medium)).monospacedDigit()
                    .foregroundStyle(.white)
                    .padding(.horizontal, 14).padding(.vertical, 9)
                    .background(Color(red: 0.18, green: 0.29, blue: 0.46).opacity(0.97), in: Capsule())
                    .shadow(color: .black.opacity(0.25), radius: 4)
                    .position(x: min(max(134, point.x), space.size.width - 134),
                              y: point.y < 96 ? point.y + 44 : point.y - 44)
            }
        }
        .ignoresSafeArea()
    }
}
