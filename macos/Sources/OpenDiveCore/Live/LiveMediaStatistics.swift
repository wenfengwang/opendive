import Foundation

/// A one-line summary of what the WebRTC session has actually sent, from its stats report.
public enum LiveMediaStatistics {
    public struct Entry: Sendable {
        public let type: String
        public let values: [String: String]

        public init(type: String, values: [String: String]) {
            self.type = type
            self.values = values
        }
    }

    public static func framesEncoded(_ entries: [Entry]) -> Int? {
        entries.first { $0.type == "outbound-rtp" && $0.values["kind"] == "video" }?
            .values["framesEncoded"].flatMap(Int.init)
    }

    public static func summary(_ entries: [Entry]) -> String {
        let outbound = entries.filter { $0.type == "outbound-rtp" }
        let source = entries.first { $0.type == "media-source" && $0.values["kind"] == "audio" }
        var parts: [String] = []

        if let audio = outbound.first(where: { $0.values["kind"] == "audio" }) {
            var text = "audio out \(audio.values["packetsSent"] ?? "?") pkts \(audio.values["bytesSent"] ?? "?") B"
            if let level = source?.values["audioLevel"] { text += " level \(level)" }
            if let energy = source?.values["totalAudioEnergy"] { text += " energy \(energy)" }
            parts.append(text)
        } else {
            parts.append("audio out none")
        }

        if let video = outbound.first(where: { $0.values["kind"] == "video" }) {
            var text = "video out \(video.values["packetsSent"] ?? "?") pkts \(video.values["bytesSent"] ?? "?") B"
            text += " frames \(video.values["framesEncoded"] ?? "?") keyframes \(video.values["keyFramesEncoded"] ?? "?")"
            if let reason = video.values["qualityLimitationReason"], reason != "none" { text += " limited by \(reason)" }
            if (video.values["framesEncoded"].flatMap(Int.init) ?? 0) == 0 {
                let source = entries.first { $0.type == "media-source" && $0.values["kind"] == "video" }?.values ?? [:]
                let uplink = entries.first { $0.type == "candidate-pair" && $0.values["state"] == "succeeded" }?.values["availableOutgoingBitrate"]
                text += " (source \(source["frames"] ?? "?") frames at \(source["framesPerSecond"] ?? "?") fps \(source["width"] ?? "?")x\(source["height"] ?? "?")"
                text += ", encoder \(video.values["encoderImplementation"] ?? "?"), active \(video.values["active"] ?? "?")"
                text += ", target \(video.values["targetBitrate"] ?? "?") bps, uplink \(uplink ?? "?") bps)"
            }
            parts.append(text)
        } else {
            parts.append("video out none")
        }

        let pair = entries.first { $0.type == "candidate-pair" && $0.values["state"] == "succeeded" && $0.values["nominated"] != "0" }
        if let rtt = pair?.values["currentRoundTripTime"].flatMap(Double.init) {
            parts.append("rtt \(Int((rtt * 1000).rounded())) ms")
        }
        return parts.joined(separator: "; ")
    }
}
