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

    @Test func explainsVideoThatWasNeverEncoded() {
        let summary = LiveMediaStatistics.summary([
            .init(type: "outbound-rtp", values: ["kind": "audio", "packetsSent": "10", "bytesSent": "800"]),
            .init(type: "outbound-rtp", values: [
                "kind": "video", "packetsSent": "2", "bytesSent": "0", "framesEncoded": "0", "keyFramesEncoded": "0",
                "qualityLimitationReason": "none", "encoderImplementation": "VideoToolbox", "active": "1", "targetBitrate": "250000",
            ]),
            .init(type: "media-source", values: ["kind": "video", "frames": "35", "framesPerSecond": "7", "width": "1280", "height": "720"]),
            .init(type: "candidate-pair", values: ["state": "succeeded", "nominated": "1", "availableOutgoingBitrate": "300000"]),
        ])
        #expect(summary == "audio out 10 pkts 800 B; video out 2 pkts 0 B frames 0 keyframes 0 (source 35 frames at 7 fps 1280x720, encoder VideoToolbox, active 1, target 250000 bps, uplink 300000 bps)")
    }

    @Test func readsEncodedVideoFrames() {
        #expect(LiveMediaStatistics.framesEncoded([
            .init(type: "outbound-rtp", values: ["kind": "audio", "packetsSent": "10"]),
            .init(type: "outbound-rtp", values: ["kind": "video", "framesEncoded": "42"]),
        ]) == 42)
        #expect(LiveMediaStatistics.framesEncoded([
            .init(type: "outbound-rtp", values: ["kind": "video", "framesEncoded": "0"]),
        ]) == 0)
        #expect(LiveMediaStatistics.framesEncoded([]) == nil)
    }

    @Test func reportsMissingMedia() {
        #expect(LiveMediaStatistics.summary([]) == "audio out none; video out none")
    }
}
