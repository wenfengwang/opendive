import Foundation
import Testing
@testable import OpenDiveCore

@Suite("PCM16")
struct AudioPCM16Tests {
    @Test func encodesLittleEndianAndClamps() {
        let data = PCM16.encode([0, 1, -1, 2, -2, 0.5])
        #expect(data.count == 12)
        let bytes = [UInt8](data)
        #expect(bytes[0] == 0 && bytes[1] == 0)
        #expect(bytes[2] == 0xFF && bytes[3] == 0x7F)      // 32767
        #expect(bytes[4] == 0x01 && bytes[5] == 0x80)      // -32767
        #expect(bytes[6] == 0xFF && bytes[7] == 0x7F)      // clamped to 1
        #expect(bytes[8] == 0x01 && bytes[9] == 0x80)      // clamped to -1
    }

    @Test func roundTripsWithinOneStep() {
        let samples: [Float] = [0, 0.25, -0.25, 0.9, -0.9, 0.001]
        let decoded = PCM16.decode(PCM16.encode(samples))
        #expect(decoded.count == samples.count)
        for (a, b) in zip(samples, decoded) {
            #expect(abs(a - b) < 2.0 / 32_767)
        }
    }

    @Test func decodeIgnoresATrailingOddByte() {
        var data = PCM16.encode([0.5, -0.5])
        data.append(0x12)
        #expect(PCM16.decode(data).count == 2)
        #expect(PCM16.decode(Data()).isEmpty)
    }

    @Test func decodesFromASlicedData() {
        let data = PCM16.encode([0.1, 0.2, 0.3])
        let slice = data.dropFirst(2)      // non-zero startIndex
        let decoded = PCM16.decode(slice)
        #expect(decoded.count == 2)
        #expect(abs(decoded[0] - 0.2) < 0.001)
    }

    @Test func durationOfBytes() {
        #expect(PCM16.duration(ofBytes: 32_000) == 1.0)                  // 16 kHz by default
        #expect(PCM16.duration(ofBytes: 1_920, sampleRate: 24_000) == 0.04)
    }
}

@Suite("Resampler")
struct AudioResamplerTests {
    @Test func passesThroughAtTheSameRate() {
        var r = StreamingResampler(inputRate: 24_000, outputRate: 24_000)
        #expect(r.process([0.1, 0.2, 0.3]) == [0.1, 0.2, 0.3])
    }

    @Test func halvesFrom48kByAveragingPairs() {
        var r = StreamingResampler(inputRate: 48_000, outputRate: 24_000)
        let out = r.process([0, 1, 1, 1, 0.5, 0.5, -1, 0])
        #expect(out.count == 4)
        let expected: [Float] = [0.5, 1, 0.5, -0.5]
        for (a, b) in zip(out, expected) { #expect(abs(a - b) < 1e-6) }
    }

    @Test func downsamplingIsContinuousAcrossOddChunks() {
        let input = (0..<4410).map { Float(sin(Double($0) * 0.01)) }
        var whole = StreamingResampler(inputRate: 44_100, outputRate: 24_000)
        let a = whole.process(input)
        var split = StreamingResampler(inputRate: 44_100, outputRate: 24_000)
        let b = split.process(Array(input[0..<1001])) + split.process(Array(input[1001..<3333]))
            + split.process(Array(input[3333...]))
        #expect(a.count == 2400)            // 100 ms at 24 kHz
        #expect(b.count == a.count)
        for (x, y) in zip(a, b) { #expect(abs(x - y) < 1e-4) }
    }

    @Test func downsamplingKillsANyquistTone() {
        // A 24 kHz tone sampled at 48 kHz (+1, -1, ...) would alias without filtering.
        var r = StreamingResampler(inputRate: 48_000, outputRate: 24_000)
        let out = r.process((0..<480).map { $0 % 2 == 0 ? 1 : -1 })
        #expect(out.allSatisfy { abs($0) < 1e-6 })
    }

    @Test func upsamplesFrom16kWithLinearInterpolation() {
        var r = StreamingResampler(inputRate: 16_000, outputRate: 24_000)
        let out = r.process([0, 1, 0, -1, 0])
        // Output steps are 2/3 of an input sample: 0, 0.667, 1.333, 2, 2.667, 3.333, 4
        let expected: [Float] = [0, 2.0 / 3, 2.0 / 3, 0, -2.0 / 3, -2.0 / 3, 0]
        #expect(out.count == expected.count)
        for (a, b) in zip(out, expected) { #expect(abs(a - b) < 1e-5) }
    }

    @Test func upsamplingIsContinuousAcrossChunks() {
        let input = (0..<1600).map { Float(sin(Double($0) * 0.05)) }
        var whole = StreamingResampler(inputRate: 16_000, outputRate: 24_000)
        let a = whole.process(input)
        var split = StreamingResampler(inputRate: 16_000, outputRate: 24_000)
        let b = split.process(Array(input[0..<7])) + split.process(Array(input[7..<900]))
            + split.process(Array(input[900...]))
        #expect(b.count == a.count)
        #expect(abs(a.count - 2400) <= 2)
        for (x, y) in zip(a, b) { #expect(abs(x - y) < 1e-5) }
    }

    @Test func resetForgetsState() {
        var r = StreamingResampler(inputRate: 48_000, outputRate: 24_000)
        _ = r.process([1])                  // half an output sample pending
        r.reset()
        #expect(r.process([0, 0]) == [0])
    }
}

@Suite("Microphone pipeline")
struct AudioMicrophonePipelineTests {
    @Test func turns48kRenderQuantaInto20msFramesAt16k() {
        var p = MicrophonePipeline(inputRate: 48_000)
        var frames: [AudioFrame] = []
        // 10 ms render quanta, as an audio device delivers them; the chunk ends at `time`.
        for i in 1...10 {
            frames += p.process([Float](repeating: 0.5, count: 480), endingAt: Double(i) * 0.01)
        }
        #expect(frames.count == 5)
        #expect(frames.allSatisfy { $0.samples.count == 320 })
        #expect(frames.allSatisfy { $0.samples.allSatisfy { abs($0 - 0.5) < 1e-6 } })
        for (i, frame) in frames.enumerated() {
            #expect(abs(frame.endTime - Double(i + 1) * 0.02) < 1e-9)
        }
    }

    @Test func frameTimesFollowTheChunkClockAcrossOddChunks() {
        var p = MicrophonePipeline(inputRate: 44_100)
        // 1 s in uneven chunks; a frame ending inside a chunk is dated by the samples after it.
        var frames: [AudioFrame] = []
        var consumed = 0
        for size in [441, 1_000, 7_000, 12_659, 23_000] {
            consumed += size
            frames += p.process([Float](repeating: 0, count: size), endingAt: 100 + Double(consumed) / 44_100)
        }
        #expect(frames.count == 50)
        for (i, frame) in frames.enumerated() {
            #expect(abs(frame.endTime - (100 + Double(i + 1) * 0.02)) < 0.001)
        }
    }

    @Test func aRateChangeNeedsANewPipeline() {
        let p = MicrophonePipeline(inputRate: 48_000)
        #expect(p.inputRate == 48_000)
        #expect(p.frameLength == 320)
    }
}

@Suite("WAV")
struct AudioWAVTests {
    @Test func writesACanonicalPCMHeader() {
        let pcm = PCM16.encode([0, 0.5, -0.5])
        let wav = WAV.encode(pcm16: pcm, sampleRate: 16_000)
        #expect(wav.count == 44 + 6)
        let bytes = [UInt8](wav)
        #expect(String(decoding: bytes[0..<4], as: UTF8.self) == "RIFF")
        #expect(le32(bytes, 4) == 36 + 6)
        #expect(String(decoding: bytes[8..<16], as: UTF8.self) == "WAVEfmt ")
        #expect(le32(bytes, 16) == 16)              // fmt chunk size
        #expect(le16(bytes, 20) == 1)               // PCM
        #expect(le16(bytes, 22) == 1)               // mono
        #expect(le32(bytes, 24) == 16_000)
        #expect(le32(bytes, 28) == 32_000)          // byte rate
        #expect(le16(bytes, 32) == 2)               // block align
        #expect(le16(bytes, 34) == 16)              // bits per sample
        #expect(String(decoding: bytes[36..<40], as: UTF8.self) == "data")
        #expect(le32(bytes, 40) == 6)
        #expect(Data(bytes[44...]) == pcm)
    }

    @Test func dropsATrailingOddByte() {
        let wav = WAV.encode(pcm16: Data([1, 2, 3]))
        #expect(wav.count == 46)
        #expect(le32([UInt8](wav), 40) == 2)
    }

    @Test func parsesItsOwnOutput() throws {
        let pcm = PCM16.encode((0..<1_600).map { Float(sin(Double($0) * 0.1)) * 0.5 })
        let parsed = try #require(WAV.decode(WAV.encode(pcm16: pcm, sampleRate: 16_000)))
        #expect(parsed.sampleRate == 16_000)
        #expect(parsed.pcm16 == pcm)
        #expect(WAV.decode(Data("not a wav".utf8)) == nil)
    }

    private func le16(_ b: [UInt8], _ i: Int) -> Int { Int(b[i]) | Int(b[i + 1]) << 8 }
    private func le32(_ b: [UInt8], _ i: Int) -> Int { le16(b, i) | le16(b, i + 2) << 16 }
}
