import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Playback interruption")
struct VoiceBargeInTests {
    @Test func speechBlocksLateAudioEvenWhenNoBufferWasPlaying() {
        var gate = PlaybackGate()
        let generation = gate.generation
        #expect(gate.hold(at: 1) == false)
        #expect(gate.schedule(generation) == false)
        gate.acknowledge(at: 1)
        #expect(gate.schedule(generation) == true)
        gate.played(generation)
        #expect(gate.hold(at: 2) == false)
    }

    @Test func delayedAcknowledgementCannotReopenPlaybackOrLoseTheLatestOnset() {
        var gate = PlaybackGate()
        let old = gate.generation
        #expect(gate.schedule(old) == true)
        #expect(gate.schedule(old) == true)
        gate.played(old)
        #expect(gate.hold(at: 1) == true)
        #expect(gate.schedule(old) == false)
        // Another utterance while the main actor is still busy: one mute, two events.
        #expect(gate.hold(at: 2) == false)
        gate.stop()
        gate.acknowledge(at: 1)
        let next = gate.generation
        #expect(gate.schedule(next) == false)
        gate.acknowledge(at: 2)
        #expect(gate.schedule(old) == false)
        #expect(gate.schedule(next) == true)
        gate.played(old)
        #expect(gate.hold(at: 3) == true)
    }

    @Test func cancellationWithAnUndeliveredStartAllowsACleanRestart() {
        var gate = PlaybackGate()
        let old = gate.generation
        #expect(gate.schedule(old) == true)
        #expect(gate.hold(at: 1) == true)
        gate.stop()
        gate.endSession()
        #expect(gate.schedule(old) == false)
        #expect(gate.schedule(gate.generation) == true)
    }

    @Test func confirmedVoiceCanMuteWithinBudgetBeforeTheMainActorRuns() throws {
        var mic = SyntheticSignal()
        mic.noise(1, level: -65)
        mic.tone(0.6, level: -26) // playback echo alone
        mic.tone(0.5, level: -12) // user talks over playback
        mic.silence(0.7)
        var detector = VoiceActivityDetector()
        var gate = PlaybackGate()
        let old = gate.generation
        #expect(gate.schedule(old) == true)
        var mutedAt: Double?
        for (index, frame) in mic.frames.enumerated() {
            let time = Double(index + 1) * 0.02
            let playing: Double? = time > 1 && mutedAt == nil ? -26 : nil
            guard case .speechStarted(let onset)? = detector.process(frame, endingAt: time, playbackLevel: playing)
            else { continue }
            #expect(abs(onset - 1.6) < 0.001)
            if gate.hold(at: onset) { mutedAt = time }
        }
        let delay = try #require(mutedAt) - 1.6
        #expect(abs(delay - 0.12) < 0.001)
        #expect(delay < 0.3)
        #expect(gate.schedule(old) == false)
    }
}
