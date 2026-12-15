import AppKit
import SwiftUI

/// An AppKit surface that drags the window, reports hover and treats a press without movement as a click.
/// SwiftUI gestures move with the window while it is dragged; screen coordinates stay stable.
struct PointerArea: NSViewRepresentable {
    var onClick: (() -> Void)? = nil
    var onHover: ((Bool) -> Void)? = nil
    var onDragEnd: (() -> Void)? = nil

    func makeNSView(context: Context) -> PointerAreaView {
        let view = PointerAreaView()
        update(view)
        return view
    }

    func updateNSView(_ view: PointerAreaView, context: Context) {
        update(view)
    }

    private func update(_ view: PointerAreaView) {
        view.onClick = onClick
        view.onHover = onHover
        view.onDragEnd = onDragEnd
    }
}

final class PointerAreaView: NSView {
    var onClick: (() -> Void)?
    var onHover: ((Bool) -> Void)?
    var onDragEnd: (() -> Void)?
    private var tracking: NSTrackingArea?

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var isOpaque: Bool { false }
    override func draw(_ dirtyRect: NSRect) {}

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(
            rect: .zero,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self
        )
        addTrackingArea(area)
        tracking = area
    }

    override func mouseEntered(with event: NSEvent) { onHover?(true) }
    override func mouseExited(with event: NSEvent) { onHover?(false) }

    override func mouseDown(with event: NSEvent) {
        guard let window else { return }
        let start = NSEvent.mouseLocation
        let origin = window.frame.origin
        var dragging = false

        while let next = window.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            if next.type == .leftMouseUp { break }
            let point = NSEvent.mouseLocation
            if !dragging, hypot(point.x - start.x, point.y - start.y) > 3 { dragging = true }
            if dragging {
                window.setFrameOrigin(NSPoint(x: origin.x + point.x - start.x, y: origin.y + point.y - start.y))
            }
        }

        if dragging { onDragEnd?() } else { onClick?() }
    }
}
