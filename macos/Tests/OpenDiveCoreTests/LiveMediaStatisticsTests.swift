import Testing
@testable import OpenDiveCore

@Suite("Live media statistics")
struct LiveMediaStatisticsTests {
    @Test func summarizesOutboundMediaAndAudioLevel() {
        let summary = LiveMediaStatistics.summary([
            .init(type: "outbound-rtp", values: ["kind": "audio", "packetsSent": "1500", "bytesSent": "120000"]),
            .init(type: "outbound-rtp", values: [
                "kind": "video", "packetsSent": "900", "bytesSent": "2400000",
                "framesEncoded": "300", "keyFramesEncoded": "2", "qualityLimitationReason": "bandwidth",
            ]),
            .init(type: "media-source", values: ["kind": "audio", "audioLevel": "0.0213", "totalAudioEnergy": "0.42"]),
            .init(type: "candidate-pair", values: ["state": "succeeded", "nominated": "1", "currentRoundTripTime": "0.081"]),
            .init(type: "codec", values: ["mimeType": "audio/opus"]),
        ])
        #expect(summary == "audio out 1500 pkts 120000 B level 0.0213 energy 0.42; video out 900 pkts 2400000 B frames 300 keyframes 2 limited by bandwidth; rtt 81 ms")
    }

    @Test func reportsMissingMedia() {
        #expect(LiveMediaStatistics.summary([]) == "audio out none; video out none")
    }
}
