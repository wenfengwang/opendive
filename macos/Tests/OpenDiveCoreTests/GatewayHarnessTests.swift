import CoreGraphics
import Foundation
import ImageIO
import Testing
@testable import OpenDiveCore

@Suite("Offline gateway harness")
struct GatewayHarnessTests {
    @Test func realCaptureRequiresBothExplicitOptIns() {
        let live = "OPENDIVE_LIVE_TESTS", screen = "OPENDIVE_LIVE_SCREEN"
        let benchmark = "OPENDIVE_LIVE_BENCHMARK"
        for flags in [[:], [live: "1"], [screen: "1"], [live: "1", benchmark: "1"],
                      [live: "1", screen: "true"], [live: "0", screen: "1"]] {
            #expect(!GatewayLiveTests.allowsScreenCapture(flags))
        }
        #expect(GatewayLiveTests.allowsScreenCapture([live: "1", screen: "1"]))
    }

    private func image(_ jpeg: Data) throws -> CGImage {
        let source = try #require(CGImageSourceCreateWithData(jpeg as CFData, nil))
        let image = try #require(CGImageSourceCreateImageAtIndex(source, 0, nil))
        #expect(image.width == 1280)
        #expect(image.height == 800)
        return image
    }

    private func brightness(_ image: CGImage, x: Int, y: Int) throws -> UInt8 {
        let sample = try #require(image.cropping(to: CGRect(x: x, y: y, width: 1, height: 1)))
        let context = try #require(CGContext(data: nil, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 1,
                                              space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue))
        context.draw(sample, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        return try #require(context.data).load(as: UInt8.self)
    }

    @Test func generatedFrameIsAValidMailFixture() throws {
        let large = try image(GatewayLiveTests.composeFrame())
        #expect(try brightness(large, x: 1110, y: 66) < 180)
        #expect(try brightness(large, x: 132, y: 708) > 245)
    }

    @Test func smallTargetUsesAudioAndGeneratedControlsWithoutATranscript() throws {
        let audio = Data([1, 2, 3, 4])
        let request = try GatewayLiveTests.smallSendRequest(audio: audio)
        #expect(request.instructions == Persona.instructions())
        guard request.input.count == 1, case .user(let items) = request.input[0],
              items.count == 3, case .jpeg(let jpeg, .auto) = items[1] else {
            Issue.record("Expected a header, an auto-detail JPEG and audio")
            return
        }
        #expect(items[0] == GatewayLiveTests.header())
        #expect(items[2] == .wav(audio))
        let small = try image(jpeg)
        #expect(try brightness(small, x: 1110, y: 66) > 245)
        #expect(try brightness(small, x: 132, y: 708) < 180)
        #expect(try brightness(small, x: 188, y: 732) < 180)
        #expect(try brightness(small, x: 198, y: 720) > 245)
        #expect(try (180...240).contains(brightness(small, x: 208, y: 708)))
    }

    @Test func pointMustBeInsideTheHalfOpenSendBounds() async throws {
        for (x, y, hits) in [(100.0, 880.0, true), (149.99, 919.99, true), (99.99, 900, false),
                             (150, 900, false), (125, 879.99, false), (125, 920, false),
                             (184, 900, false), (898, 100, false)] {
            let result = try await GatewayLiveTests.measure {
                Self.reply([.textDelta("Here.\npoi"), .textDelta("nt \(x) \(y) \"Send\"")])
            }
            #expect(GatewayLiveTests.pointsOnlyToSmallSend(result) == hits)
        }
    }

    @Test func rejectExtraCommandsAndIncompletePoints() async throws {
        let point = "point 125 900\n"
        for text in ["", "Over here.", "point 125", point + point, point + "click 125 900",
                     "confirm 3000 125 900\n" + point, point + "wait until 45", point + "point 50"] {
            let result = try await GatewayLiveTests.measure { Self.reply([.textDelta(text)]) }
            #expect(!GatewayLiveTests.pointsOnlyToSmallSend(result))
        }
        var result = try await GatewayLiveTests.measure { Self.reply([.textDelta(point)]) }
        #expect(GatewayLiveTests.pointsOnlyToSmallSend(result))
        result.completion?.status = "incomplete"
        #expect(!GatewayLiveTests.pointsOnlyToSmallSend(result))
        result.completion = nil
        #expect(!GatewayLiveTests.pointsOnlyToSmallSend(result))
        let tool = GatewayFunctionCall(callID: "synthetic", name: "click", arguments: "{}")
        let mixed = try await GatewayLiveTests.measure { Self.reply([.textDelta(point), .functionCall(tool)]) }
        #expect(!GatewayLiveTests.pointsOnlyToSmallSend(mixed))
    }

    @Test func timingIncludesStreamCreation() async throws {
        var now = 40.0
        let timing = try await GatewayLiveTests.measure(now: { now }) {
            now += 0.25
            return Self.reply([.textDelta("A"), .textDelta("B")])
        }
        #expect(timing.firstText == 0.25)
        #expect(timing.completed == 0.25)
        #expect(timing.text == "AB")
    }

    @Test func missingTextNeverBecomesASample() async throws {
        var samples = GatewayLiveTests.Samples()
        for events in [[], [GatewayEvent.textDelta("")]] {
            let timing = try await GatewayLiveTests.measure { Self.reply(events) }
            #expect(timing.firstText == nil)
            samples.record(timing)
        }
        #expect(samples.firstText.isEmpty)
        #expect(samples.completed.count == 2)
        #expect(GatewayLiveTests.medianMS(samples.firstText) == "-")
        samples.record(.init(firstText: 0.25, completed: 2, text: "OK"))
        #expect(samples.firstText == [0.25])
        #expect(GatewayLiveTests.medianMS(samples.firstText) == "250")
        #expect(samples.completed.count == 3)
    }

    private static func reply(_ events: [GatewayEvent]) -> AsyncThrowingStream<GatewayEvent, Error> {
        AsyncThrowingStream { continuation in
            for event in events { continuation.yield(event) }
            continuation.yield(.completed(.init(responseID: "synthetic", status: "completed", usage: nil, serviceTier: nil)))
            continuation.finish()
        }
    }
}
