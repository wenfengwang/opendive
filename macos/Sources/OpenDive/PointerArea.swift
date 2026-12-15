import AppKit
import SwiftUI

struct PointerArea: NSViewRepresentable {
    let onDragEnd: () -> Void

    func makeNSView(context: Context) -> PointerAreaView {
        let view = PointerAreaView()
        view.onDragEnd = onDragEnd
        view.setAccessibilityElement(false)
        return view
    }

    func updateNSView(_ view: PointerAreaView, context: Context) {
        view.onDragEnd = onDragEnd
    }
}

final class PointerAreaView: NSView {
    var onDragEnd: (() -> Void)?
    private var grabOffset: CGPoint?

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var mouseDownCanMoveWindow: Bool { false }

    override func mouseDown(with event: NSEvent) {
        grabOffset = event.locationInWindow
    }

    override func mouseDragged(with event: NSEvent) {
        guard let grabOffset else { return }
        let point = NSEvent.mouseLocation
        window?.setFrameOrigin(CGPoint(x: point.x - grabOffset.x, y: point.y - grabOffset.y))
    }

    override func mouseUp(with event: NSEvent) {
        grabOffset = nil
        onDragEnd?()
    }
}
