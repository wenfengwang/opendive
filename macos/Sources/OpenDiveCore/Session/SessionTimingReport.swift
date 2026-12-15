import Foundation

package struct SessionTimingReport {
    enum Metric: String, CaseIterable {
        case endpoint = "Speech end to detector event"
        case capture = "First frame capture"
        case created = "Request to response created"
        case gateway = "Request to first text"
        case ready = "First text to complete command or speech"
        case validation = "First validation frame"
        case dispatch = "Speech end to successful action dispatch"
        case playback = "Speech end to scheduled playback"
        case onset = "Speech end to earlier dispatch or playback"
        case mute = "Speech onset to playback mute"
        case release = "Takeover to held input release"

        var limitMS: Int? {
            switch self {
            case .mute: 300
            case .release: 100
            default: nil
            }
        }
    }

    private var durations: [Metric: [Int]] = [:]
    private(set) var turns = 0
    private(set) var blocked = 0
    private(set) var failed = 0

    package init() {}

    func samples(_ metric: Metric) -> [Int] { durations[metric] ?? [] }

    package mutating func addSession(_ text: String) throws {
        let decoder = JSONDecoder()
        let entries = try text.split(whereSeparator: \.isNewline).map {
            try decoder.decode(TimingLog.Entry.self, from: Data($0.utf8))
        }
        for turn in Dictionary(grouping: entries, by: \.turn).values {
            blocked += turn.filter { $0.event == .actionBlocked }.count
            failed += turn.filter { $0.event == .actionFailed }.count
            measureInterruptions(turn)
            guard let end = turn.firstIndex(where: { $0.event == .speechEnded }) else { continue }
            turns += 1
            measure(turn[end...])
        }
    }

    /// A turn can have several takeovers and no completed utterance. Consume each start
    /// once, even for a malformed pair. Older bargeIn entries say nothing about actual muting.
    private mutating func measureInterruptions(_ rows: [TimingLog.Entry]) {
        var speech: Int?
        var takeover: Int?
        for row in rows {
            switch row.event {
            case .speechStarted: speech = row.ms
            case .playbackMuted:
                record(.mute, from: speech, to: row.ms)
                speech = nil
            case .takeover: takeover = row.ms
            case .inputReleased:
                record(.release, from: takeover, to: row.ms)
                takeover = nil
            case .stopped: return
            default: break
            }
        }
    }

    private mutating func record(_ metric: Metric, from start: Int?, to finish: Int?) {
        guard let start, let finish, start >= 0, finish >= start else { return }
        durations[metric, default: []].append(finish - start)
    }

    private mutating func measure(_ rows: ArraySlice<TimingLog.Entry>) {
        let end = rows.first?.ms
        let requests = rows.indices.filter { rows[$0].event == .requestSent }
        let first = rows.prefix(upTo: requests.dropFirst().first ?? rows.endIndex)
        func time(_ event: TimingLog.Event) -> Int? {
            first.first { $0.event == event }?.ms
        }
        record(.endpoint, from: end, to: time(.vadCommitted))
        record(.capture, from: time(.captureStarted), to: time(.captureReady))
        record(.created, from: time(.requestSent), to: time(.responseCreated))
        record(.gateway, from: time(.requestSent), to: time(.firstText))
        let ready = [time(.speechReady), time(.commandReady)].compactMap { $0 }.min()
        record(.ready, from: time(.firstText), to: ready)
        record(.validation, from: time(.validationStarted), to: time(.validationReady))

        var pending: Int?
        var dispatch: Int?
        for row in rows {
            switch row.event {
            case .action: pending = row.ms
            case .actionFinished:
                if dispatch == nil { dispatch = pending }
                pending = nil
            case .actionFailed, .actionBlocked, .interrupted: pending = nil
            default: break
            }
        }
        let playback = rows.first { $0.event == .playbackStarted }?.ms
        record(.dispatch, from: end, to: dispatch)
        record(.playback, from: end, to: playback)
        record(.onset, from: end, to: [dispatch, playback].compactMap { $0 }.min())
    }

    package var description: String {
        var lines = [
            "\(turns) ended utterances, \(blocked) blocked actions, \(failed) failed actions",
            "Software events only. Dispatch and scheduled playback are estimates.",
        ]
        for metric in Metric.allCases {
            let values = samples(metric).sorted()
            guard let worst = values.last else {
                lines.append("\(metric.rawValue)   no samples")
                continue
            }
            let median = (Double(values[(values.count - 1) / 2]) + Double(values[values.count / 2])) / 2
            var line = "\(metric.rawValue)   median \(median) ms   n=\(values.count)"
            if let limit = metric.limitMS {
                let over = values.count { $0 > limit }
                line += "   worst \(worst) ms   \(over) over \(limit) ms"
            }
            lines.append(line)
        }
        return lines.joined(separator: "\n")
    }
}
