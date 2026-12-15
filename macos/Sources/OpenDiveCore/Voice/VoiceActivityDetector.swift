import Foundation

/// Decides when the user starts and stops talking, from the energy of 20 ms microphone frames.
///
/// The noise floor is the quietest frame of the last couple of seconds (minimum statistics), so it
/// follows a room that gets louder or quieter while speech, which always has short dips, does not
/// pull it up. A frame is voiced when it is clearly above both the floor and an absolute minimum.
/// Starting needs about 120 ms of voice (one dip allowed); ending needs about 500 ms without.
/// While speaking, the bar to stay voiced is lower than the bar to start (hysteresis).
///
/// The microphone runs with echo cancellation, but the canceller can lose track for seconds at a
/// time (a laptop's speakers sit right next to its microphone), and then OpenDive hears itself
/// almost as loud as it plays. So while OpenDive is speaking, the caller passes the level of what
/// is playing, and a frame only counts as the user if it is clearly louder than the echo that
/// level predicts. How loud the echo is relative to the playback (`echoGain`) is learned from the
/// frames that look like echo: it rises quickly when the canceller lets more through and falls
/// slowly when it recovers. It starts high, at 0 dB, so early echo can't interrupt OpenDive.
public struct VoiceActivityDetector: Sendable {
    public struct Configuration: Sendable {
        /// Length of one frame, in seconds.
        public var frameDuration: TimeInterval = 0.02
        /// Voice needed before speech counts as started.
        public var startDuration: TimeInterval = 0.12
        /// Silence needed before speech counts as ended.
        public var endDuration: TimeInterval = 0.5
        /// How far above the noise floor a frame must be to start speech, in dB.
        public var startMargin: Double = 9
        /// How far above the noise floor a frame must be to keep speech going, in dB.
        public var continueMargin: Double = 5
        /// Nothing quieter than this counts as voice to start, in dBFS.
        public var minimumLevel: Double = -55
        /// How far above the predicted echo a frame must be to count as the user, in dB.
        public var echoMargin: Double = 6
        /// Echo gain before anything is learned, in dB relative to the playback level.
        public var initialEchoGain: Double = 0
        /// Fastest rise and fall of the learned echo gain, in dB per frame.
        public var echoGainAttack: Double = 1
        public var echoGainRelease: Double = 0.25
        /// Playback quieter than this (pauses between words) predicts no echo, in dBFS.
        public var audiblePlayback: Double = -60
        /// How far back the noise floor looks, in seconds.
        public var floorWindow: TimeInterval = 2

        public init() {}
    }

    public enum Event: Equatable, Sendable {
        /// Speech started. `at` is the start of the first voiced frame, before detection delay.
        case speechStarted(at: TimeInterval)
        /// Speech ended. `at` is the end of the last voiced frame, before the silence that confirmed it.
        case speechEnded(at: TimeInterval)
    }

    /// The level of digital silence; also the lowest level reported.
    public static let silenceLevel: Double = -100

    public let configuration: Configuration
    public private(set) var isSpeaking = false
    /// How loud the echo of OpenDive's voice reaches the microphone, relative to the playback, in dB.
    public private(set) var echoGain: Double

    private let startFrames: Int
    private let onsetWindow: Int
    private let endFrames: Int
    private let blockFrames: Int
    private let blockCount: Int

    // Onset: whether each recent frame was voiced, and when it started.
    private var recent: [(voiced: Bool, start: TimeInterval)] = []
    // Ending: silent frames in a row, and the end of the last voiced frame.
    private var silentFrames = 0
    private var lastVoiceEnd: TimeInterval = 0
    // Noise floor: minimum level of each finished block, plus the block in progress.
    private var blockMinima: [Double] = []
    private var currentBlockMinimum = Double.infinity
    private var framesInBlock = 0

    public init(configuration: Configuration = Configuration()) {
        self.configuration = configuration
        let frame = configuration.frameDuration
        startFrames = max(1, Int((configuration.startDuration / frame).rounded()))
        onsetWindow = startFrames + 2
        endFrames = max(1, Int((configuration.endDuration / frame).rounded()))
        // Eight blocks span the window, so the floor forgets old quiet in steps of a quarter second.
        blockCount = 8
        blockFrames = max(1, Int((configuration.floorWindow / frame / Double(blockCount)).rounded()))
        echoGain = configuration.initialEchoGain
    }

    /// The current noise floor in dBFS, or nil before the first frame.
    public var noiseFloor: Double? {
        let floor = min(blockMinima.min() ?? .infinity, currentBlockMinimum)
        return floor.isFinite ? floor : nil
    }

    /// Feeds one frame that ended at `time` (seconds). `playbackLevel` is the loudest level OpenDive
    /// played around that time (dBFS), or nil when it was silent. Returns an event when speech
    /// starts or ends.
    public mutating func process(_ frame: [Float], endingAt time: TimeInterval, playbackLevel: Double? = nil) -> Event? {
        let level = Self.level(of: frame)
        updateFloor(with: level)
        let floor = noiseFloor ?? level
        let start = time - configuration.frameDuration
        let echo = predictedEcho(playbackLevel)

        if isSpeaking {
            let bar = max(floor + configuration.continueMargin, configuration.minimumLevel - 5, echo ?? -.infinity)
            if level > bar {
                silentFrames = 0
                lastVoiceEnd = time
                return nil
            }
            silentFrames += 1
            guard silentFrames >= endFrames else { return nil }
            isSpeaking = false
            silentFrames = 0
            recent.removeAll()
            return .speechEnded(at: lastVoiceEnd)
        }

        var bar = max(floor + configuration.startMargin, configuration.minimumLevel)
        if let echo, let playbackLevel {
            let gate = echo + configuration.echoMargin
            if level <= gate { learnEcho(level - playbackLevel) }
            bar = max(bar, gate)
        }
        recent.append((level > bar, start))
        if recent.count > onsetWindow { recent.removeFirst(recent.count - onsetWindow) }
        // The window must begin with voice, so the onset is its first frame.
        while let first = recent.first, !first.voiced { recent.removeFirst() }
        guard recent.filter(\.voiced).count >= startFrames, let onset = recent.first?.start else { return nil }
        isSpeaking = true
        silentFrames = 0
        lastVoiceEnd = time
        recent.removeAll()
        return .speechStarted(at: onset)
    }

    /// The echo level the playback predicts, or nil when nothing audible is playing.
    private func predictedEcho(_ playbackLevel: Double?) -> Double? {
        guard let playbackLevel, playbackLevel > configuration.audiblePlayback else { return nil }
        return playbackLevel + echoGain
    }

    /// Learns from a frame that looks like echo: `gain` is its level relative to the playback.
    private mutating func learnEcho(_ gain: Double) {
        if gain > echoGain {
            echoGain = min(gain, echoGain + configuration.echoGainAttack)
        } else {
            echoGain = max(gain, echoGain - configuration.echoGainRelease)
        }
    }

    /// Forgets any utterance in progress. The noise floor and echo gain are kept.
    public mutating func reset() {
        isSpeaking = false
        silentFrames = 0
        recent.removeAll()
    }

    /// RMS level of a frame in dBFS, ignoring any DC offset. Digital silence is `silenceLevel`.
    public static func level(of frame: [Float]) -> Double {
        guard !frame.isEmpty else { return silenceLevel }
        var sum: Double = 0
        for s in frame { sum += Double(s) }
        let mean = sum / Double(frame.count)
        var energy: Double = 0
        for s in frame {
            let d = Double(s) - mean
            energy += d * d
        }
        let rms = (energy / Double(frame.count)).squareRoot()
        guard rms > 0 else { return silenceLevel }
        return max(silenceLevel, 20 * log10(rms))
    }

    private mutating func updateFloor(with level: Double) {
        currentBlockMinimum = min(currentBlockMinimum, level)
        framesInBlock += 1
        guard framesInBlock >= blockFrames else { return }
        blockMinima.append(currentBlockMinimum)
        if blockMinima.count > blockCount { blockMinima.removeFirst() }
        currentBlockMinimum = .infinity
        framesInBlock = 0
    }
}
