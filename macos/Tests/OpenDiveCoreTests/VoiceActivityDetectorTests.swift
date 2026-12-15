import Foundation
import Testing
@testable import OpenDiveCore

/// Synthetic 16 kHz signals cut into 20 ms frames, as the microphone pipeline delivers them.
struct SyntheticSignal {
    static let rate = 16_000.0
    static let frameLength = 320

    private(set) var samples: [Float] = []
    private var noise = DeterministicNoise(seed: 7)

    mutating func silence(_ seconds: Double) {
        samples += [Float](repeating: 0, count: Int(seconds * Self.rate))
    }

    /// A sine at `level` dBFS RMS, on top of noise at `noiseLevel` dBFS RMS (nil for none).
    mutating func tone(_ seconds: Double, level: Double, frequency: Double = 220, noiseLevel: Double? = nil) {
        let amplitude = Float(pow(10, level / 20) * 2.squareRoot())
        let start = samples.count
        for i in 0..<Int(seconds * Self.rate) {
            var s = amplitude * Float(sin(2 * Double.pi * frequency * Double(start + i) / Self.rate))
            if let noiseLevel { s += noise.next(level: noiseLevel) }
            samples.append(s)
        }
    }

    /// White noise at `level` dBFS RMS.
    mutating func noise(_ seconds: Double, level: Double) {
        for _ in 0..<Int(seconds * Self.rate) { samples.append(noise.next(level: level)) }
    }

    mutating func appendRaw(_ more: [Float]) { samples += more }

    mutating func mixRaw(_ other: [Float]) {
        for i in 0..<min(samples.count, other.count) { samples[i] += other[i] }
    }

    var frames: [[Float]] {
        stride(from: 0, to: samples.count - Self.frameLength + 1, by: Self.frameLength).map {
            Array(samples[$0..<($0 + Self.frameLength)])
        }
    }
}

/// Uniform noise scaled to an RMS level, reproducible across runs.
struct DeterministicNoise {
    private var state: UInt64
    init(seed: UInt64) { state = seed }

    mutating func next(level: Double) -> Float {
        state = state &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
        let unit = Double(state >> 11) / Double(1 << 53) * 2 - 1      // uniform in -1...1, RMS 1/√3
        return Float(unit * pow(10, level / 20) * 3.squareRoot())
    }
}

@Suite("Voice activity detector")
struct VoiceActivityDetectorTests {
    /// Runs the detector over a signal and returns the events with the time they were emitted.
    private func run(_ signal: SyntheticSignal, _ detector: inout VoiceActivityDetector)
        -> [(event: VoiceActivityDetector.Event, emittedAt: TimeInterval)]
    {
        var events: [(VoiceActivityDetector.Event, TimeInterval)] = []
        for (i, frame) in signal.frames.enumerated() {
            let end = Double(i + 1) * 0.02
            if let event = detector.process(frame, endingAt: end) { events.append((event, end)) }
        }
        return events
    }

    @Test func silenceProducesNothing() {
        var signal = SyntheticSignal()
        signal.silence(5)
        var vad = VoiceActivityDetector()
        #expect(run(signal, &vad).isEmpty)
        #expect(!vad.isSpeaking)
    }

    @Test func steadyRoomNoiseProducesNothing() {
        var signal = SyntheticSignal()
        signal.noise(6, level: -55)
        var vad = VoiceActivityDetector()
        #expect(run(signal, &vad).isEmpty)
    }

    @Test func toneBurstStartsAfterAbout120msAndEndsAfterAbout500msOfSilence() throws {
        var signal = SyntheticSignal()
        signal.noise(1, level: -65)
        signal.tone(1, level: -25, noiseLevel: -65)
        signal.noise(1.5, level: -65)
        var vad = VoiceActivityDetector()
        let events = run(signal, &vad)
        try #require(events.count == 2)

        guard case .speechStarted(let onset) = events[0].event else { Issue.record("no start"); return }
        #expect(abs(onset - 1.0) < 0.021)                          // onset dates back to the first voiced frame
        #expect(events[0].emittedAt >= 1.12 - 1e-9)
        #expect(events[0].emittedAt <= 1.16 + 1e-9)                // fired after ~120 ms, not later

        guard case .speechEnded(let lastVoice) = events[1].event else { Issue.record("no end"); return }
        #expect(abs(lastVoice - 2.0) < 0.021)
        #expect(events[1].emittedAt >= 2.5 - 1e-9)
        #expect(events[1].emittedAt <= 2.54 + 1e-9)
        #expect(!vad.isSpeaking)
    }

    @Test func shortClickDoesNotStartSpeech() {
        var signal = SyntheticSignal()
        signal.silence(0.5)
        signal.tone(0.06, level: -15)
        signal.silence(1)
        var vad = VoiceActivityDetector()
        #expect(run(signal, &vad).isEmpty)
    }

    @Test func briefPausesBetweenWordsKeepTheUtteranceOpen() {
        var signal = SyntheticSignal()
        signal.silence(0.5)
        for _ in 0..<4 {
            signal.tone(0.3, level: -28)
            signal.silence(0.25)
        }
        signal.silence(1)
        var vad = VoiceActivityDetector()
        let events = run(signal, &vad).map(\.event)
        #expect(events.count == 2)
        if case .speechStarted = events.first {} else { Issue.record("expected a start first") }
        if case .speechEnded = events.last {} else { Issue.record("expected an end last") }
    }

    @Test func aOneFrameDipDuringOnsetStillStarts() {
        var signal = SyntheticSignal()
        signal.silence(0.5)
        signal.tone(0.06, level: -25)
        signal.silence(0.02)
        signal.tone(0.3, level: -25)
        signal.silence(1)
        var vad = VoiceActivityDetector()
        let events = run(signal, &vad)
        guard case .speechStarted(let onset)? = events.first?.event else { Issue.record("no start"); return }
        #expect(abs(onset - 0.5) < 0.021)
        #expect(events[0].emittedAt < 0.5 + 0.2)
    }

    @Test func speechIsFoundInNoise() {
        var signal = SyntheticSignal()
        signal.noise(2, level: -48)
        signal.tone(0.8, level: -26, noiseLevel: -48)
        signal.noise(1, level: -48)
        var vad = VoiceActivityDetector()
        let events = run(signal, &vad).map(\.event)
        #expect(events.count == 2)
    }

    @Test func quietSoundsBelowTheAbsoluteMinimumAreIgnored() {
        var signal = SyntheticSignal()
        signal.silence(1)
        signal.tone(1, level: -70)            // far above digital silence, far below speech
        signal.silence(1)
        var vad = VoiceActivityDetector()
        #expect(run(signal, &vad).isEmpty)
    }

    @Test func noiseThatSwitchesOnIsLearnedAndEnds() {
        // A fan starts mid-session: it may look like speech at first, but it must not hold the
        // utterance open for ever.
        var signal = SyntheticSignal()
        signal.noise(1, level: -70)
        signal.noise(6, level: -40)
        var vad = VoiceActivityDetector()
        let events = run(signal, &vad)
        #expect(!vad.isSpeaking)
        if let end = events.last(where: { if case .speechEnded = $0.event { true } else { false } }) {
            #expect(end.emittedAt < 1 + VoiceActivityDetector.Configuration().floorWindow + 1)
        }
        // After it is learned, speech over the fan is still heard.
        signal.tone(0.6, level: -18, noiseLevel: -40)
        signal.noise(1, level: -40)
        var vad2 = VoiceActivityDetector()
        let all = run(signal, &vad2).map(\.event)
        guard case .speechStarted? = all.dropLast().last else {
            Issue.record("speech over the learned noise should start: \(all)"); return
        }
        if case .speechEnded = all.last {} else { Issue.record("expected an end: \(all)") }
    }

    @Test func tunableDurations() {
        var config = VoiceActivityDetector.Configuration()
        config.startDuration = 0.2
        config.endDuration = 0.3
        var signal = SyntheticSignal()
        signal.silence(1)
        signal.tone(1, level: -25)
        signal.silence(1)
        var vad = VoiceActivityDetector(configuration: config)
        let events = run(signal, &vad)
        #expect(events.count == 2)
        #expect(events[0].emittedAt >= 1.2 - 1e-9 && events[0].emittedAt <= 1.24 + 1e-9)
        #expect(events[1].emittedAt >= 2.3 - 1e-9 && events[1].emittedAt <= 2.34 + 1e-9)
    }

    @Test func resetForgetsAnOpenUtterance() {
        var signal = SyntheticSignal()
        signal.silence(0.5)
        signal.tone(0.5, level: -25)
        var vad = VoiceActivityDetector()
        _ = run(signal, &vad)
        #expect(vad.isSpeaking)
        vad.reset()
        #expect(!vad.isSpeaking)
    }

    @Test func levelOfAFrame() {
        #expect(VoiceActivityDetector.level(of: [Float](repeating: 0, count: 320)) == -100)
        var signal = SyntheticSignal()
        signal.tone(0.02, level: -20, frequency: 1_000)
        #expect(abs(VoiceActivityDetector.level(of: signal.samples) + 20) < 0.2)
        // A DC offset is not sound.
        #expect(VoiceActivityDetector.level(of: [Float](repeating: 0.3, count: 320)) == -100)
    }
}

@Suite("Playback levels")
struct VoicePlaybackLevelsTests {
    @Test func recordsTwentyMillisecondSlotsOnTheHostClock() {
        var levels = PlaybackLevels()
        var signal = SyntheticSignal()
        signal.tone(0.1, level: -20, frequency: 1_000)
        signal.silence(0.1)
        levels.record(signal.samples, sampleRate: 16_000, startingAt: 10)
        #expect(abs((levels.peak(from: 10, to: 10.1) ?? 0) + 20) < 0.5)
        #expect((levels.peak(from: 10.12, to: 10.2) ?? 0) == VoiceActivityDetector.silenceLevel)
        #expect(levels.peak(from: 11, to: 12) == nil)        // nothing playing then
        #expect(levels.peak(from: 9, to: 9.9) == nil)
    }

    @Test func cancelDropsWhatWouldHavePlayed() {
        var levels = PlaybackLevels()
        levels.record([Float](repeating: 0.1, count: 16_000), sampleRate: 16_000, startingAt: 0)
        levels.cancel(after: 0.5)
        #expect(levels.peak(from: 0.3, to: 0.45) != nil)
        #expect(levels.peak(from: 0.52, to: 1) == nil)
    }

    @Test func forgetsOldHistory() {
        var levels = PlaybackLevels(history: 2)
        levels.record([Float](repeating: 0.1, count: 1_600), sampleRate: 16_000, startingAt: 0)
        levels.record([Float](repeating: 0.1, count: 1_600), sampleRate: 16_000, startingAt: 10)
        #expect(levels.peak(from: 0, to: 0.1) == nil)
        #expect(levels.peak(from: 10, to: 10.1) != nil)
    }
}

@Suite("Voice activity detector with playback")
struct VoiceActivityDetectorEchoTests {
    /// OpenDive's voice: bursts like words, at `level` dBFS digitally.
    private func speech(seconds: Double, level: Double) -> SyntheticSignal {
        var s = SyntheticSignal()
        var t = 0.0
        while t < seconds {
            s.tone(0.25, level: level, frequency: 180)
            s.tone(0.1, level: level - 30, frequency: 180)
            t += 0.35
        }
        return s
    }

    /// Runs mic frames with the reference of what was playing; returns starts.
    private func starts(mic: SyntheticSignal, reference: SyntheticSignal?, detector: inout VoiceActivityDetector) -> [TimeInterval] {
        var levels = PlaybackLevels()
        if let reference { levels.record(reference.samples, sampleRate: 16_000, startingAt: 0) }
        var result: [TimeInterval] = []
        for (i, frame) in mic.frames.enumerated() {
            let end = Double(i + 1) * 0.02
            let playing = levels.peak(from: end - 0.25, to: end + 0.05)
            if case .speechStarted? = detector.process(frame, endingAt: end, playbackLevel: playing) { result.append(end) }
        }
        return result
    }

    /// The microphone hears the reference attenuated by `gain` dB, plus room noise.
    private func echo(of reference: SyntheticSignal, gain: Double) -> SyntheticSignal {
        var noise = DeterministicNoise(seed: 3)
        var s = SyntheticSignal()
        let factor = Float(pow(10, gain / 20))
        s.append(reference.samples.map { $0 * factor + noise.next(level: -68) })
        return s
    }

    @Test func weakEchoNeverStartsSpeech() {
        let reference = speech(seconds: 6, level: -20)
        var vad = VoiceActivityDetector()
        #expect(starts(mic: echo(of: reference, gain: -30), reference: reference, detector: &vad).isEmpty)
    }

    @Test func strongEchoFromADivergedCancellerIsIgnored() {
        // Echo as loud as the voice itself (a laptop's speakers next to its microphone).
        let reference = speech(seconds: 6, level: -20)
        var vad = VoiceActivityDetector()
        #expect(starts(mic: echo(of: reference, gain: 3), reference: reference, detector: &vad).isEmpty)
        // Without the reference the same audio looks like speech.
        var blind = VoiceActivityDetector()
        #expect(!starts(mic: echo(of: reference, gain: 3), reference: nil, detector: &blind).isEmpty)
    }

    @Test func echoThatGrowsSlowlyIsLearned() {
        let reference = speech(seconds: 10, level: -20)
        var mic = SyntheticSignal()
        var noise = DeterministicNoise(seed: 5)
        let n = reference.samples.count
        mic.append(reference.samples.enumerated().map { i, s in
            let gain = -40 + 45 * Double(i) / Double(n)      // -40 dB to +5 dB over ten seconds
            return s * Float(pow(10, gain / 20)) + noise.next(level: -68)
        })
        var vad = VoiceActivityDetector()
        #expect(starts(mic: mic, reference: reference, detector: &vad).isEmpty)
    }

    @Test func userTalkingOverOpenDiveStillBargesInQuickly() {
        let reference = speech(seconds: 6, level: -20)
        var mic = echo(of: reference, gain: -25)
        // The user starts talking at 3 s, clearly louder than the echo.
        var user = SyntheticSignal()
        user.silence(3)
        user.tone(1, level: -24, frequency: 300)
        user.silence(Double(mic.samples.count) / 16_000 - 4)
        mic.mix(user)
        var vad = VoiceActivityDetector()
        let found = starts(mic: mic, reference: reference, detector: &vad)
        #expect(found.count == 1)
        if let first = found.first {
            #expect(first >= 3.1 && first <= 3.3)                 // within 300 ms, the barge-in budget
        }
    }

    @Test func afterPlaybackTheNormalBarApplies() {
        var reference = speech(seconds: 3, level: -20)
        reference.silence(3)
        var mic = echo(of: reference, gain: 3)
        var user = SyntheticSignal()
        user.silence(4.5)
        user.tone(0.6, level: -35, frequency: 300)
        user.silence(Double(mic.samples.count) / 16_000 - 5.1)
        mic.mix(user)
        var vad = VoiceActivityDetector()
        let found = starts(mic: mic, reference: reference, detector: &vad)
        #expect(found.count == 1)
        if let first = found.first { #expect(first >= 4.6 && first <= 4.7) }
    }
}

extension SyntheticSignal {
    mutating func append(_ more: [Float]) { appendRaw(more) }
    mutating func mix(_ other: SyntheticSignal) {
        mixRaw(other.samples)
    }
}
