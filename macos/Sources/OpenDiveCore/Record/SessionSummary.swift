import Foundation

public struct LatencyStats: Equatable, Sendable {
    public let values: [Int]

    public init(values: [Int]) {
        self.values = values
    }

    public var median: Int? { percentile(50) }
    public var p90: Int? { percentile(90) }
    public var maximum: Int? { values.max() }

    private func percentile(_ p: Int) -> Int? {
        guard !values.isEmpty else { return nil }
        let sorted = values.sorted()
        if p == 50, sorted.count % 2 == 0 {
            return (sorted[sorted.count / 2 - 1] + sorted[sorted.count / 2]) / 2
        }
        let index = min(sorted.count - 1, Int((Double(p) / 100 * Double(sorted.count - 1)).rounded()))
        return sorted[index]
    }
}

/// Counts and delays for one session record.
public struct SessionSummary: Equatable, Sendable {
    public let durationMilliseconds: Int?
    public let endReason: String?
    public let utterances: Int
    public let replies: Int
    public let transcripts: Int
    public let transcriptFailures: Int
    public let actionsByStatus: [String: Int]
    public let actionsByCode: [String: Int]
    /// From the end of each utterance to the first service event that follows it.
    public let firstServerEvent: LatencyStats
    /// From the end of each utterance to the first reply that follows it.
    public let firstReply: LatencyStats
    /// From a reply appearing to its voice becoming audible.
    public let voice: LatencyStats

    public init(events: [SessionEvent]) {
        let started = events.first { $0.kind == SessionEventKind.sessionStarted }?.ms
        let ended = events.last { $0.kind == SessionEventKind.sessionEnded }
        durationMilliseconds = ended.map { $0.ms - (started ?? 0) } ?? events.last.map { $0.ms - (started ?? 0) }
        endReason = ended?.meta["reason"]?.stringValue
        utterances = events.filter { $0.kind == SessionEventKind.userSpeechEnded }.count
        replies = events.filter { $0.kind == SessionEventKind.assistantReply }.count
        let transcriptEvents = events.filter { $0.kind == SessionEventKind.userTranscript }
        transcriptFailures = transcriptEvents.filter { $0.meta["error"] != nil }.count
        transcripts = transcriptEvents.count - transcriptFailures

        var byStatus: [String: Int] = [:]
        var byCode: [String: Int] = [:]
        for event in events where event.kind == SessionEventKind.actionFinished {
            if let status = event.meta["status"]?.stringValue { byStatus[status, default: 0] += 1 }
            if let code = event.meta["code"]?.stringValue { byCode[code, default: 0] += 1 }
        }
        actionsByStatus = byStatus
        actionsByCode = byCode

        firstServerEvent = LatencyStats(values: Self.delaysAfterSpeech(events, until: SessionEventKind.serverEvent))
        firstReply = LatencyStats(values: Self.delaysAfterSpeech(events, until: SessionEventKind.assistantReply))
        voice = LatencyStats(values: events
            .filter { $0.kind == SessionEventKind.voiceAudible }
            .compactMap { $0.meta["latency_ms"]?.doubleValue.map(Int.init) })
    }

    private static func delaysAfterSpeech(_ events: [SessionEvent], until kind: String) -> [Int] {
        var delays: [Int] = []
        var speechEnd: Int?
        for event in events {
            if event.kind == SessionEventKind.userSpeechEnded {
                speechEnd = event.ms
            } else if event.kind == kind, let end = speechEnd {
                delays.append(event.ms - end)
                speechEnd = nil
            }
        }
        return delays
    }
}

/// What the user and the assistant said, in order. Each transcript is placed where its utterance
/// ended rather than where the transcript arrived.
public enum SessionConversation {
    public static func lines(_ events: [SessionEvent]) -> [String] {
        let transcripts = Dictionary(
            events.filter { $0.kind == SessionEventKind.userTranscript }.compactMap { event in
                event.meta["utterance"]?.doubleValue.map { (Int($0), event) }
            },
            uniquingKeysWith: { first, _ in first }
        )
        var lines: [(ms: Int, text: String)] = []
        for event in events {
            switch event.kind {
            case SessionEventKind.userSpeechEnded:
                let transcript = event.meta["utterance"]?.doubleValue.flatMap { transcripts[Int($0)] }
                lines.append((event.ms, "user       " + said(transcript)))
            case SessionEventKind.assistantReply:
                lines.append((event.ms, "assistant  " + (event.content.map { $0["text"]?.stringValue ?? "" } ?? "(content not recorded)")))
            default:
                break
            }
        }
        return lines.map { "\(SessionTimeline.clock($0.ms))  \($0.text)" }
    }

    private static func said(_ transcript: SessionEvent?) -> String {
        guard let transcript else { return "(no transcript)" }
        if let error = transcript.meta["error"]?.stringValue { return "(transcription failed: \(error))" }
        return transcript.content?["text"]?.stringValue ?? "(content not recorded)"
    }
}

/// Human-readable lines for a session timeline.
public enum SessionTimeline {
    public static func lines(_ events: [SessionEvent], kindPrefix: String? = nil) -> [String] {
        events
            .filter { kindPrefix.map($0.kind.hasPrefix) ?? true }
            .map { "\(clock($0.ms))  \($0.kind.padding(toLength: 20, withPad: " ", startingAt: 0)) \(detail($0))" }
    }

    static func clock(_ ms: Int) -> String {
        let minutes = ms / 60_000
        let seconds = (ms % 60_000) / 1000
        return String(format: "+%02d:%02d.%03d", minutes, seconds, ms % 1000)
    }

    private static func detail(_ event: SessionEvent) -> String {
        let meta = event.meta
        func text(_ key: String = "text") -> String {
            guard let content = event.content else { return "(content not recorded)" }
            return content[key]?.stringValue ?? ""
        }
        switch event.kind {
        case SessionEventKind.assistantReply:
            return text()
        case SessionEventKind.userTranscript:
            if let error = meta["error"]?.stringValue { return "transcription failed: \(error)" }
            return text()
        case SessionEventKind.actionFinished:
            let keys = meta["key"]?.stringValue ?? meta["keys"]?.stringValue
            let parts = [meta["action"]?.stringValue, keys, "→", meta["status"]?.stringValue, meta["code"]?.stringValue]
            let outcome = parts.compactMap { $0 }.joined(separator: " ")
            return meta["frame"]?.stringValue.map { "\(outcome)  \($0)" } ?? outcome
        case SessionEventKind.serverEvent, SessionEventKind.clientMessage:
            return [meta["type"]?.stringValue, meta["commands"]?.stringValue].compactMap { $0 }.joined(separator: " ")
        default:
            return meta.keys.sorted().compactMap { key in
                guard let value = meta[key] else { return nil }
                return "\(key)=\(describe(value))"
            }.joined(separator: " ")
        }
    }

    private static func describe(_ value: LiveJSON) -> String {
        switch value {
        case .null: "null"
        case .bool(let bool): String(bool)
        case .number(let number): number.rounded() == number ? String(Int(number)) : String(number)
        case .string(let string): string
        case .array(let array): "[" + array.map(describe).joined(separator: ",") + "]"
        case .object: "{…}"
        }
    }
}
