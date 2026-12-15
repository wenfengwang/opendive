import Foundation
import Testing
@testable import OpenDiveCore

/// Local speech to files only. Run with OPENDIVE_VOICE_TESTS=1 swift test --filter VoiceEndpointTests
@Suite(.serialized, .enabled(if: ProcessInfo.processInfo.environment["OPENDIVE_VOICE_TESTS"] == "1"))
struct VoiceEndpointTests {
    @Test(arguments: [
        ("Samantha", "Point to the Send button on screen. Don't click anything."),
        ("Tingting", "请指一下屏幕上的发送按钮。不要点击。"),
    ])
    func pointOnlyRequest(voice: String, text: String) throws {
        let clip = try speech(text, voice: voice)
        for config in configurations {
            let result = try measure(clip, config)
            if config.endDuration == VoiceActivityDetector.Configuration().endDuration {
                #expect(result.turns == 1, "Keep the no-click constraint with the pointing request")
            }
            print("VAD \(voice) point wait=\(milliseconds(config.endDuration))ms turns=\(result.turns) "
                + "end=\(milliseconds(result.delay))ms lead=\(result.lead) samples tail=\(result.tail) samples")
        }
    }

    private var configurations: [VoiceActivityDetector.Configuration] {
        let baseline = VoiceActivityDetector.Configuration()
        return [baseline.endDuration, 0.4, 0.3, 0.2].map { wait in
            var config = baseline
            config.endDuration = wait
            return config
        }
    }

    @Test(arguments: [
        ("Samantha", "Open Notes.", "Open Calendar instead.", "Open Notes, no, open Calendar instead."),
        ("Tingting", "打开备忘录。", "改成打开日历。", "打开备忘录，不对，打开日历。"),
    ])
    func endDelayAndCorrections(voice: String, request: String, correction: String, natural: String) throws {
        let first = try Array(trimmed(speech(request, voice: voice)))
        let second = try Array(trimmed(speech(correction, voice: voice)))
        let spokenCorrection = try speech(natural, voice: voice)
        for config in configurations {
            let wait = config.endDuration
            let single = try measure(first, config)
            #expect(single.turns == 1)
            #expect(single.lead > 0)
            #expect(single.tail > 0)

            var splits: [Int] = []
            for gap in [150, 250, 350, 450, 550] {
                let pause = [Float](repeating: 0, count: gap * Int(PCM16.sampleRate) / 1_000)
                let result = try measure(first + pause + second, config)
                #expect(result.turns == (gap < milliseconds(wait) ? 1 : 2))
                if result.turns > 1 { splits.append(gap) }
            }
            let naturalTurns = try measure(spokenCorrection, config).turns
            if wait == VoiceActivityDetector.Configuration().endDuration {
                #expect(naturalTurns == 1, "Keep the correction with the first request")
            }
            print("VAD \(voice) wait=\(milliseconds(wait))ms end=\(milliseconds(single.delay))ms "
                + "lead=\(single.lead) samples tail=\(single.tail) samples "
                + "split gaps (ms)=\(splits) natural turns=\(naturalTurns)")
        }
    }

    private func milliseconds(_ seconds: TimeInterval) -> Int { Int((seconds * 1_000).rounded()) }

    private func speech(_ text: String, voice: String) throws -> [Float] {
        let wav = try GatewayLiveTests.speech(text, voice: voice)
        let pcm = try #require(GatewayLiveTests.pcmData(inWAV: wav))
        return PCM16.decode(pcm)
    }

    /// Remove the voice's variable padding so the silence between two clips is known.
    /// The reference is a single sample at -60 dBFS, independent of the detector's frame RMS.
    private func trimmed(_ samples: [Float]) throws -> ArraySlice<Float> {
        let start = try #require(samples.firstIndex { abs($0) >= 0.001 })
        let end = try #require(samples.lastIndex { abs($0) >= 0.001 })
        return samples[start...end]
    }

    private func measure(_ speech: [Float], _ config: VoiceActivityDetector.Configuration) throws
        -> (turns: Int, delay: TimeInterval, lead: Int, tail: Int)
    {
        let rate = PCM16.sampleRate
        let padding = [Float](repeating: 0, count: Int(rate))
        let input = padding + speech + padding
        let active = try trimmed(speech)
        let referenceEnd = Double(padding.count + active.endIndex) / rate
        var pipeline = MicrophonePipeline(inputRate: rate)
        var detector = VoiceActivityDetector(configuration: config)
        var recorder = UtteranceRecorder()
        var captures: [Data] = []
        var emittedAt: TimeInterval = 0
        for frame in pipeline.process(input, endingAt: Double(input.count) / rate) {
            let event = detector.process(frame.samples, endingAt: frame.endTime)
            // Mirror Listener.process and finishUtterance, including the 150 ms retained tail.
            _ = recorder.append(frame.samples)
            switch event {
            case .speechStarted:
                recorder.begin()
            case .speechEnded(let lastVoice):
                emittedAt = frame.endTime
                let trailing = max(0, emittedAt - lastVoice - 0.15)
                let utterance = recorder.end(trimmingTrailing: trailing)
                captures.append(try #require(utterance).pcm16)
            case nil:
                break
            }
        }
        #expect(!recorder.isRecording)
        let delay = emittedAt - referenceEnd
        #expect(abs(delay - config.endDuration) < 0.05)
        let first = try #require(captures.first)
        let last = try #require(captures.last)
        // Re-encoding models the recorder's PCM quantization. Match the first and last
        // syllables even if the gap split the request and its correction into two turns.
        let edge = captures.count == 1 ? active.count : min(active.count, Int(rate / 4))
        let start = try #require(first.range(of: PCM16.encode(Array(active.prefix(edge)))))
        let end = try #require(last.range(of: PCM16.encode(Array(active.suffix(edge))), options: .backwards))
        return (captures.count, delay, start.lowerBound / 2, (last.count - end.upperBound) / 2)
    }
}
