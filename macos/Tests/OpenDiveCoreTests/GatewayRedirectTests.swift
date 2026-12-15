import Foundation
import Testing
@testable import OpenDiveCore

@Test func gatewayDoesNotRedirectMediaOrAuthorization() async throws {
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let url = GatewayConfiguration.defaultBaseURL
    let task = session.dataTask(with: url)
    let response = try #require(HTTPURLResponse(url: url, statusCode: 307, httpVersion: nil, headerFields: nil))
    let other = URLRequest(url: try #require(URL(string: "https://example.com/forward")))
    let result = await GatewayRedirectPolicy().urlSession(session, task: task,
        willPerformHTTPRedirection: response, newRequest: other)
    #expect(result == nil)
}

@Test func errorMessagesDoNotRepeatGatewayResponseBodies() {
    let errors: [GatewayError] = [
        .rejected(status: 400, code: "user details", message: "private utterance"),
        .server(status: 502, code: "user details", message: "private utterance"),
        .malformedEvent("private utterance"),
    ]
    for error in errors {
        #expect(!error.localizedDescription.contains("private utterance"))
        #expect(!error.localizedDescription.contains("user details"))
    }
}
