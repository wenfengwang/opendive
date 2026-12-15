import CoreGraphics
import OpenDiveCore

/// Constructed on the main actor and handed exclusively to a gesture. A release can be
/// dispatched by the takeover queue, so it must not need access to the main actor's source.
struct PreparedInput: @unchecked Sendable {
    private let event: CGEvent

    init(_ event: CGEvent) {
        event.setIntegerValueField(.eventSourceUserData, value: SyntheticInput.sourceUserData)
        self.event = event
    }

    func post() {
        // A prebuilt up event can be much older than its dispatch.
        event.timestamp = DispatchTime.now().uptimeNanoseconds
        event.post(tap: .cghidEventTap)
    }
}
