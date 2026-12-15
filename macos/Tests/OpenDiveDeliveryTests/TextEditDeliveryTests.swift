import Foundation
import Testing
@testable import OpenDiveDelivery

@MainActor
private final class FakeTextEdit: DeliveryTransport {
    var requests: [String] = []
    var replies: [@MainActor @Sendable (DeliveryResult) -> Void] = []

    func open(_ text: String, completion: @escaping @MainActor @Sendable (DeliveryResult) -> Void) {
        requests.append(text)
        replies.append(completion)
    }
}

@MainActor
struct TextEditDeliveryTests {
    private let id = UUID()
    private let transport = FakeTextEdit()
    private let text = "tell application \"TextEdit\"\n  say \"📄\"\nend tell\n中文 & <tags>"

    @Test func reviewAloneCannotSendAndCancelRevokesIt() throws {
        let delivery = TextEditDelivery(transport: transport)
        #expect(delivery.phase == .idle)
        #expect(delivery.prepare(draftID: id, text: " \n") == nil)
        let review = try #require(delivery.prepare(draftID: id, text: text))
        #expect(review.text == text)
        #expect(review.draftID == id)
        #expect(delivery.phase == .reviewing)
        #expect(delivery.prepare(draftID: UUID(), text: text) == nil)
        delivery.cancel()
        delivery.confirm(review, draftID: id, text: text)
        #expect(delivery.phase == .idle)
        #expect(transport.requests.isEmpty)
        #expect(delivery.canOpen(draftID: id, text: text))
    }

    @Test func differentDraftAndChangedBytesInvalidateReview() throws {
        let delivery = TextEditDelivery(transport: transport)
        let first = try #require(delivery.prepare(draftID: id, text: text))
        delivery.confirm(first, draftID: UUID(), text: text)
        #expect(transport.requests.isEmpty)
        let second = try #require(delivery.prepare(draftID: id, text: "é"))
        delivery.confirm(second, draftID: id, text: "e\u{301}")
        delivery.confirm(second, draftID: id, text: "é")
        #expect(transport.requests.isEmpty)
        guard case .failed = delivery.phase else { Issue.record("Expected stale review"); return }
    }

    @Test func confirmedReviewSendsOnlyOneLiteralDraftAndNeverRetries() throws {
        let delivery = TextEditDelivery(transport: transport)
        let review = try #require(delivery.prepare(draftID: id, text: text))
        delivery.confirm(review, draftID: id, text: text)
        delivery.confirm(review, draftID: id, text: text)
        #expect(delivery.phase == .opening)
        #expect(!delivery.canOpen(draftID: UUID(), text: text))
        #expect(transport.requests == [text])
        transport.replies[0](.unverified)
        #expect(delivery.phase == .unverified)
        #expect(delivery.prepare(draftID: id, text: text + " edit") == nil)
        #expect(delivery.canOpen(draftID: UUID(), text: text))
        #expect(transport.requests.count == 1)
    }

    @Test func postDispatchStopAndSessionEndIgnoreLateResults() throws {
        let delivery = TextEditDelivery(transport: transport)
        let review = try #require(delivery.prepare(draftID: id, text: text))
        delivery.confirm(review, draftID: id, text: text)
        delivery.cancel()
        #expect(delivery.phase == .unverified)
        transport.replies[0](.denied)
        #expect(delivery.phase == .unverified)
        #expect(!delivery.canOpen(draftID: id, text: text))
        let nextID = UUID()
        let next = try #require(delivery.prepare(draftID: nextID, text: "Two"))
        delivery.confirm(next, draftID: nextID, text: "Two")
        delivery.endSession()
        transport.replies[1](.unverified)
        #expect(delivery.phase == .idle)
        let later = try #require(delivery.prepare(draftID: nextID, text: "Two"))
        delivery.confirm(next, draftID: nextID, text: "Two")
        #expect(later.id != next.id)
        #expect(delivery.phase == .reviewing)
        #expect(transport.requests == [text, "Two"])
    }

    @Test func denialGivesSafeFeedbackWithoutRetrying() throws {
        let delivery = TextEditDelivery(transport: transport)
        let review = try #require(delivery.prepare(draftID: id, text: text))
        delivery.confirm(review, draftID: id, text: text)
        transport.replies[0](.denied)
        guard case .failed(let message) = delivery.phase else {
            Issue.record("Expected permission failure")
            return
        }
        #expect(!message.contains(text))
        #expect(transport.requests.count == 1)
    }

    @Test func eventCreatesOneDocumentWithLiteralTextAndNoExistingTarget() throws {
        let event = SystemTextEdit.event(for: text)
        #expect(event.eventClass == AEEventClass(kAECoreSuite))
        #expect(event.eventID == AEEventID(kAECreateElement))
        #expect(event.paramDescriptor(forKeyword: AEKeyword(keyDirectObject)) == nil)
        let type = event.paramDescriptor(forKeyword: AEKeyword(keyAEObjectClass))
        #expect(type?.typeCodeValue == OSType(cDocument))
        let properties = try #require(event.paramDescriptor(forKeyword: AEKeyword(keyAEPropData)))
        #expect(properties.numberOfItems == 1)
        #expect(properties.forKeyword(AEKeyword(cText))?.stringValue == text)
    }
}
