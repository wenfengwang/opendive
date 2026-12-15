import Foundation

/// A piece of an utterance sent ahead while the user is still talking (staging).
public struct AudioFragment: Equatable, Sendable {
    /// 0 for the first fragment of an utterance, then 1, 2, …
    public var index: Int
    public var pcm16: Data
    public var sampleRate: Double

    public init(index: Int, pcm16: Data, sampleRate: Double = PCM16.sampleRate) {
        self.index = index
        self.pcm16 = pcm16
        self.sampleRate = sampleRate
    }

    public var duration: TimeInterval { PCM16.duration(ofBytes: pcm16.count, sampleRate: sampleRate) }
    public var wav: Data { WAV.encode(pcm16: pcm16, sampleRate: Int(sampleRate)) }
}

/// Everything the user said from speech start to speech end.
public struct Utterance: Equatable, Sendable {
    public var pcm16: Data
    public var sampleRate: Double
    /// The audio not yet sent as a fragment, for the request that asks for the reply.
    /// Nil when every remaining sample was already sent.
    public var finalFragment: AudioFragment?

    public init(pcm16: Data, sampleRate: Double = PCM16.sampleRate, finalFragment: AudioFragment?) {
        self.pcm16 = pcm16
        self.sampleRate = sampleRate
        self.finalFragment = finalFragment
    }

    public var duration: TimeInterval { PCM16.duration(ofBytes: pcm16.count, sampleRate: sampleRate) }
    public var wav: Data { WAV.encode(pcm16: pcm16, sampleRate: Int(sampleRate)) }
}

/// Keeps the audio of the utterance in progress.
///
/// Between utterances it holds the last `preRoll` seconds, because speech is only detected about
/// 120 ms after it starts; `begin()` keeps that lead-in so the first syllable is not cut. While
/// recording, every `fragmentInterval` of new audio comes back from `append` as a fragment to
/// stage. `end()` returns the whole utterance plus the part that was not staged yet.
public struct UtteranceRecorder: Sendable {
    public let sampleRate: Double
    private let preRollBytes: Int
    private let fragmentBytes: Int
    private let maximumBytes: Int

    private var preRoll = Data()
    private var recording: Data?
    private var sentBytes = 0
    private var nextIndex = 0

    public init(
        sampleRate: Double = PCM16.sampleRate,
        preRoll: TimeInterval = 0.3,
        fragmentInterval: TimeInterval = 0.4,
        maximumDuration: TimeInterval = 120
    ) {
        self.sampleRate = sampleRate
        preRollBytes = Int((preRoll * sampleRate).rounded()) * 2
        fragmentBytes = max(2, Int((fragmentInterval * sampleRate).rounded()) * 2)
        maximumBytes = max(2, Int((maximumDuration * sampleRate).rounded()) * 2)
    }

    public var isRecording: Bool { recording != nil }

    /// The utterance is as long as allowed; further audio is dropped until it ends.
    public var hasReachedLimit: Bool { (recording?.count ?? 0) >= maximumBytes }

    /// Adds microphone samples. Returns a fragment when enough new speech has accumulated.
    public mutating func append(_ samples: [Float]) -> AudioFragment? {
        let pcm = PCM16.encode(samples)
        guard let recorded = recording?.count else {
            preRoll.append(pcm)
            if preRoll.count > preRollBytes { preRoll = Data(preRoll.suffix(preRollBytes)) }
            return nil
        }
        // Mutated in place through the optional, so the buffer is never copied.
        recording?.append(pcm.prefix(max(0, maximumBytes - recorded)))
        guard let current = recording, current.count - sentBytes >= fragmentBytes else { return nil }
        let fragment = AudioFragment(
            index: nextIndex, pcm16: Data(current[sentBytes..<(sentBytes + fragmentBytes)]), sampleRate: sampleRate)
        sentBytes += fragmentBytes
        nextIndex += 1
        return fragment
    }

    /// Speech started: recording begins with the pre-roll.
    public mutating func begin() {
        guard recording == nil else { return }
        recording = preRoll
        preRoll = Data()
        sentBytes = 0
        nextIndex = 0
    }

    /// Speech ended. `trimmingTrailing` seconds of silence that confirmed the end are dropped.
    public mutating func end(trimmingTrailing: TimeInterval = 0) -> Utterance? {
        guard let current = recording else { return nil }
        recording = nil
        let trim = min(current.count, Int((max(0, trimmingTrailing) * sampleRate).rounded()) * 2)
        let kept = Data(current.prefix(current.count - trim))
        let rest = kept.count > sentBytes ? Data(kept[sentBytes...]) : nil
        return Utterance(
            pcm16: kept,
            sampleRate: sampleRate,
            finalFragment: rest.map { AudioFragment(index: nextIndex, pcm16: $0, sampleRate: sampleRate) })
    }

    /// Drops the utterance in progress (a false start). Pre-roll starts filling again.
    public mutating func cancel() {
        preRoll = Data()
        recording = nil
        sentBytes = 0
        nextIndex = 0
    }
}
