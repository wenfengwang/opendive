import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Utterance recorder")
struct VoiceUtteranceRecorderTests {
    /// 20 ms at 16 kHz whose samples all carry `value`, so positions can be told apart.
    private func frame(_ value: Float) -> [Float] { [Float](repeating: value, count: 320) }

    private func values(_ pcm: Data) -> [Float] {
        stride(from: 0, to: PCM16.decode(pcm).count, by: 320).map { (PCM16.decode(pcm)[$0] * 100).rounded() / 100 }
    }

    @Test func recordsNothingUntilBegun() {
        var recorder = UtteranceRecorder()
        for _ in 0..<100 { recorder.append(frame(0.1)) }
        #expect(!recorder.isRecording)
        #expect(recorder.end() == nil)
    }

    @Test func includesAbout300msOfPreRoll() throws {
        var recorder = UtteranceRecorder()
        for i in 0..<30 { recorder.append(frame(Float(i) / 100)) }     // 600 ms before speech
        recorder.begin()
        for _ in 0..<10 { recorder.append(frame(0.5)) }                // 200 ms of speech
        let ended = recorder.end()
        let utterance = try #require(ended)
        // The last 15 frames (300 ms) before begin, then the speech.
        #expect(values(utterance.pcm16) == (15..<30).map { Float($0) / 100 } + [Float](repeating: 0.5, count: 10))
        #expect(abs(utterance.duration - 0.5) < 1e-9)
        #expect(!recorder.isRecording)
    }

    @Test func utterancesAreStandaloneWAVFiles() throws {
        var recorder = UtteranceRecorder()
        recorder.begin()
        for _ in 0..<10 { recorder.append(frame(0.25)) }
        let ended = recorder.end()
        let utterance = try #require(ended)
        let parsed = try #require(WAV.decode(utterance.wav))
        #expect(parsed.sampleRate == 16_000)
        #expect(parsed.pcm16 == utterance.pcm16)
    }

    @Test func trimsTheSilenceThatConfirmedTheEnd() throws {
        var recorder = UtteranceRecorder(preRoll: 0)
        recorder.begin()
        for _ in 0..<10 { recorder.append(frame(0.5)) }                 // 200 ms speech
        for _ in 0..<25 { recorder.append(frame(0)) }                   // 500 ms silence
        let ended = recorder.end(trimmingTrailing: 0.35)
        let utterance = try #require(ended)
        #expect(abs(utterance.duration - 0.35) < 1e-9)                      // 150 ms of tail kept
    }

    @Test func cancelDiscardsTheUtteranceButKeepsListening() throws {
        var recorder = UtteranceRecorder()
        recorder.begin()
        for _ in 0..<10 { recorder.append(frame(0.5)) }
        recorder.cancel()
        #expect(!recorder.isRecording)
        #expect(recorder.end() == nil)
        // Pre-roll keeps filling for the next utterance.
        for _ in 0..<15 { recorder.append(frame(0.2)) }
        recorder.begin()
        let ended = recorder.end()
        let utterance = try #require(ended)
        #expect(abs(utterance.duration - 0.3) < 1e-9)
    }

    @Test func deviceChangeDiscardsIdleAudioAndIncompleteSpeech() throws {
        for recording in [false, true] {
            var recorder = UtteranceRecorder()
            for _ in 0..<15 { recorder.append(frame(0.1)) }
            if recording {
                recorder.begin()
                for _ in 0..<25 { recorder.append(frame(0.2)) }
            }
            recorder.cancel()
            #expect(!recorder.isRecording)
            #expect(recorder.end() == nil)

            recorder.append(frame(0.3))
            recorder.begin()
            recorder.append(frame(0.4))
            let ended = recorder.end()
            let next = try #require(ended)
            #expect(values(next.pcm16) == [0.3, 0.4])
        }
    }

    @Test func reportsWhenTheLengthLimitIsReached() {
        var recorder = UtteranceRecorder(preRoll: 0, maximumDuration: 1)
        recorder.begin()
        for _ in 0..<49 { recorder.append(frame(0.5)) }
        #expect(!recorder.hasReachedLimit)
        recorder.append(frame(0.5))
        #expect(recorder.hasReachedLimit)
        // Never grows past the limit.
        for _ in 0..<50 { recorder.append(frame(0.5)) }
        #expect(recorder.end().map { abs($0.duration - 1) < 1e-9 } == true)
    }
}
