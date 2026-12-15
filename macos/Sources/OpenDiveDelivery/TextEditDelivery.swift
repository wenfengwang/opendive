import AppKit
import Observation

/// One reviewed draft can create at most one TextEdit document per session.
@MainActor
@Observable
public final class TextEditDelivery {
    public struct Review: Identifiable, Sendable {
        public let id = UUID()
        public let draftID: UUID
        public let text: String
    }

    public enum Phase: Equatable, Sendable {
        case idle, reviewing, opening, unverified, failed(String)
    }

    public private(set) var phase: Phase = .idle
    private let transport: any DeliveryTransport
    private var pendingID: UUID?
    private var attempted = Set<UUID>()

    public convenience init() { self.init(transport: SystemTextEdit()) }

    init(transport: any DeliveryTransport) {
        self.transport = transport
    }

    public func canOpen(draftID: UUID, text: String) -> Bool {
        pendingID == nil && !attempted.contains(draftID) && !text.allSatisfy(\.isWhitespace)
    }

    public func prepare(draftID: UUID, text: String) -> Review? {
        guard canOpen(draftID: draftID, text: text) else { return nil }
        let review = Review(draftID: draftID, text: text)
        pendingID = review.id
        phase = .reviewing
        return review
    }

    /// Call from the confirmation button with the current selection and current text.
    public func confirm(_ review: Review, draftID: UUID, text: String) {
        guard phase == .reviewing, pendingID == review.id else { return }
        guard review.draftID == draftID, review.text.utf8.elementsEqual(text.utf8) else {
            pendingID = nil
            phase = .failed("The draft changed. Review it again.")
            return
        }
        let id = review.id
        attempted.insert(draftID)
        phase = .opening
        transport.open(text) { [weak self] result in
            guard let self, self.pendingID == id else { return }
            self.pendingID = nil
            switch result {
            case .unverified:
                self.phase = .unverified
            case .denied:
                self.phase = .failed("macOS denied permission to open a draft in TextEdit.")
            case .unavailable:
                self.phase = .failed("Open the bundled app to use TextEdit.")
            }
        }
    }

    /// Once an event has left the app its effects cannot be recalled.
    public func cancel() {
        pendingID = nil
        switch phase {
        case .reviewing: phase = .idle
        case .opening: phase = .unverified
        default: break
        }
    }

    public func endSession() {
        pendingID = nil
        attempted.removeAll()
        phase = .idle
    }
}

enum DeliveryResult: Sendable { case unavailable, denied, unverified }

@MainActor
protocol DeliveryTransport {
    func open(_ text: String, completion: @escaping @MainActor @Sendable (DeliveryResult) -> Void)
}

struct SystemTextEdit: DeliveryTransport {
    // TextEdit's document text property has the four-character code 'ctxt'.
    // Pass a literal property on creation. Never address an existing document.
    static func event(for text: String) -> NSAppleEventDescriptor {
        let event = NSAppleEventDescriptor(
            eventClass: AEEventClass(kAECoreSuite), eventID: AEEventID(kAECreateElement),
            targetDescriptor: nil, returnID: AEReturnID(kAutoGenerateReturnID),
            transactionID: AETransactionID(kAnyTransactionID)
        )
        event.setParam(NSAppleEventDescriptor(typeCode: OSType(cDocument)),
                       forKeyword: AEKeyword(keyAEObjectClass))
        let properties = NSAppleEventDescriptor.record()
        properties.setDescriptor(NSAppleEventDescriptor(string: text), forKeyword: AEKeyword(cText))
        event.setParam(properties, forKeyword: AEKeyword(keyAEPropData))
        return event
    }

    func open(_ text: String, completion: @escaping @MainActor @Sendable (DeliveryResult) -> Void) {
        guard let usage = Bundle.main.object(forInfoDictionaryKey: "NSAppleEventsUsageDescription") as? String,
              !usage.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            completion(.unavailable)
            return
        }
        let config = NSWorkspace.OpenConfiguration()
        config.allowsRunningApplicationSubstitution = false
        config.addsToRecentItems = false
        config.appleEvent = Self.event(for: text)
        let app = URL(fileURLWithPath: "/System/Applications/TextEdit.app")
        NSWorkspace.shared.openApplication(at: app, configuration: config) { _, error in
            // Launch success says nothing about document contents. Never inspect
            // the active window or a document selected by name to infer success.
            let denied = (error as NSError?)?.code == Int(errAEEventNotPermitted)
            Task { @MainActor in completion(denied ? .denied : .unverified) }
        }
    }
}
