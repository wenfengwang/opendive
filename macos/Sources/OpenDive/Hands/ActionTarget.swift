import AppKit
import ApplicationServices
import OpenDiveCore

@MainActor
enum ActionTarget {
    static func hitsOpenDive(_ point: CGPoint) -> Bool {
        let global = CGPoint(x: point.x, y: CGDisplayBounds(CGMainDisplayID()).height - point.y)
        return NSApp.windows.contains { $0.isVisible && !$0.ignoresMouseEvents && $0.frame.contains(global) }
    }

    static func needsConfirmation(at point: CGPoint) -> Bool {
        guard let element = hit(at: point) else { return true }
        return sensitiveLabel(element) != nil || parent(element).flatMap(sensitiveLabel) != nil
    }

    /// Whether the element under `point` declares a sensitive action. Unlike
    /// `needsConfirmation`, a point with no accessibility element is not treated as sensitive.
    static func isSensitive(at point: CGPoint) -> Bool {
        guard let element = hit(at: point) else { return false }
        return sensitiveLabel(element) != nil || parent(element).flatMap(sensitiveLabel) != nil
    }

    static func approvalTarget(x: Double, y: Double, in frame: ScreenFrame) -> ApprovalTarget? {
        let point = frame.geometry.screenPoint(gridX: x, gridY: y)
        guard let element = hit(at: point),
              let label = sensitiveLabel(element) ?? parent(element).flatMap(sensitiveLabel) else { return nil }
        return ApprovalTarget(x: x, y: y, label: label)
    }

    static func hit(at point: CGPoint) -> AXUIElement? {
        var hit: AXUIElement?
        let system = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(system, 0.08)
        guard AXUIElementCopyElementAtPosition(system, Float(point.x), Float(point.y), &hit) == .success,
              let element = hit else { return nil }
        return element
    }

    static func focusedElement() -> AXUIElement? {
        guard !NSApp.isActive else { return nil }
        let system = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(system, 0.08)
        guard let field = attribute(system, kAXFocusedUIElementAttribute),
              CFGetTypeID(field) == AXUIElementGetTypeID() else { return nil }
        return (field as! AXUIElement)
    }

    static func allowsKeyboard(_ action: ComputerAction, on target: AXUIElement) -> Bool {
        AXUIElementSetMessagingTimeout(target, 0.08)
        guard let role = attribute(target, kAXRoleAttribute) as? String,
              attribute(target, kAXSubroleAttribute) as? String != kAXSecureTextFieldSubrole else { return false }
        if SessionProtection.requiresEditableFocus(action) {
            return [kAXTextFieldRole, kAXTextAreaRole, kAXComboBoxRole].contains(role)
        }
        if case .pressKeys(let keys) = action {
            if keys.contains("return") {
                return attribute(target, kAXSubroleAttribute) as? String == kAXSearchFieldSubrole
            }
        }
        return true
    }

    private static func sensitiveLabel(_ target: AXUIElement) -> String? {
        AXUIElementSetMessagingTimeout(target, 0.08)
        for key in [kAXTitleAttribute, kAXDescriptionAttribute] {
            if let title = attribute(target, key) as? String, SessionProtection.requiresCountdown(title) {
                return title
            }
        }
        return nil
    }

    private static func parent(_ element: AXUIElement) -> AXUIElement? {
        guard let value = attribute(element, kAXParentAttribute), CFGetTypeID(value) == AXUIElementGetTypeID()
        else { return nil }
        return (value as! AXUIElement)
    }

    private static func attribute(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
        return value
    }
}
