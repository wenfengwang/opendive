import Foundation

/// Something that can run session model requests: the session backend, or a fake in tests.
public protocol GatewayResponding: Sendable {
    /// Streams one generating request. Ends after `.completed`; throws `GatewayError` on failure.
    /// Stop iterating (or cancel the iterating task) to cancel the request.
    func stream(_ request: GatewayRequest) -> AsyncThrowingStream<GatewayEvent, Error>
    /// Adds the input to the chain without a reply (`generate: false`) and returns the id to chain on.
    func stage(_ request: GatewayRequest) async throws -> String
}
