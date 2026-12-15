#if DEBUG
import Foundation

/// Debug builds only: replay a journey for visual checks without Accessibility permission.
/// Example: OPENDIVE_DEBUG_STEPS="start@1,hover@2.5,unhover@3.5,stop@5"
@MainActor
enum DebugScript {
    static func run(on controller: PanelController, hover: @escaping (Bool) -> Void) {
        guard let spec = ProcessInfo.processInfo.environment["OPENDIVE_DEBUG_STEPS"] else { return }
        for step in spec.split(separator: ",") {
            let parts = step.split(separator: "@")
            guard parts.count == 2, let delay = Double(parts[1]) else { continue }
            let action = String(parts[0])
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) {
                switch action {
                case "start": controller.start()
                case "stop": controller.stop()
                case "close": controller.close()
                case "reopen": controller.reopen()
                case "hover": hover(true)
                case "unhover": hover(false)
                default: break
                }
            }
        }
    }
}
#endif
