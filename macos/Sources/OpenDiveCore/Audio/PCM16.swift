import Foundation

/// The audio OpenDive listens with and sends to the model: 16-bit signed little-endian PCM,
/// mono, 16 kHz. Plenty for speech, and a third smaller to upload than 24 kHz.
public enum PCM16 {
    public static let sampleRate: Double = 16_000

    /// Float samples in -1...1 (clamped) to little-endian 16-bit PCM.
    public static func encode(_ samples: [Float]) -> Data {
        var data = Data(count: samples.count * 2)
        data.withUnsafeMutableBytes { (raw: UnsafeMutableRawBufferPointer) in
            for (i, sample) in samples.enumerated() {
                let clamped = min(max(sample, -1), 1)
                let value = UInt16(bitPattern: Int16((clamped * 32_767).rounded()))
                raw[i * 2] = UInt8(value & 0xFF)
                raw[i * 2 + 1] = UInt8(value >> 8)
            }
        }
        return data
    }

    /// Little-endian 16-bit PCM to float samples in -1...1. A trailing odd byte is ignored.
    public static func decode(_ data: Data) -> [Float] {
        let count = data.count / 2
        guard count > 0 else { return [] }
        return data.withUnsafeBytes { raw in
            (0..<count).map { i in
                let value = UInt16(raw[i * 2]) | UInt16(raw[i * 2 + 1]) << 8
                return Float(Int16(bitPattern: value)) / 32_768
            }
        }
    }

    public static func duration(ofBytes bytes: Int, sampleRate: Double = sampleRate) -> TimeInterval {
        Double(bytes / 2) / sampleRate
    }
}

/// Converts a mono float stream from a device rate to another rate, one chunk at a time.
/// Downsampling averages each output's span of input (a box filter, so it doesn't alias);
/// upsampling interpolates linearly. State carries across chunks, so splitting doesn't click.
public struct StreamingResampler: Sendable {
    public let inputRate: Double
    public let outputRate: Double

    // Downsampling: an input sample is `outputRate` wide and an output sample `inputRate` wide,
    // so with whole-number rates the bookkeeping is exact.
    private var sum: Double = 0
    private var covered: Double = 0
    // Upsampling: position of the next output, measured from `previous`.
    private var previous: Float?
    private var position: Double = 0

    public init(inputRate: Double, outputRate: Double = PCM16.sampleRate) {
        self.inputRate = inputRate
        self.outputRate = outputRate
    }

    public mutating func reset() {
        sum = 0
        covered = 0
        previous = nil
        position = 0
    }

    public mutating func process(_ input: [Float]) -> [Float] {
        if inputRate == outputRate { return input }
        return inputRate > outputRate ? downsample(input) : upsample(input)
    }

    private mutating func downsample(_ input: [Float]) -> [Float] {
        var output: [Float] = []
        output.reserveCapacity(Int(Double(input.count) * outputRate / inputRate) + 1)
        for sample in input {
            var remaining = outputRate
            while remaining > 0 {
                let take = min(inputRate - covered, remaining)
                sum += Double(sample) * take
                covered += take
                remaining -= take
                if covered >= inputRate {
                    output.append(Float(sum / inputRate))
                    sum = 0
                    covered = 0
                }
            }
        }
        return output
    }

    private mutating func upsample(_ input: [Float]) -> [Float] {
        guard !input.isEmpty else { return [] }
        let samples = previous.map { [$0] + input } ?? input
        let step = inputRate / outputRate
        let last = Double(samples.count - 1)
        var output: [Float] = []
        output.reserveCapacity(Int(Double(input.count) / step) + 1)
        while position <= last {
            let i = Int(position)
            let fraction = Float(position - Double(i))
            let a = samples[i]
            let b = i + 1 < samples.count ? samples[i + 1] : a
            output.append(a + (b - a) * fraction)
            position += step
        }
        position -= last
        previous = samples[samples.count - 1]
        return output
    }
}

/// A short slice of microphone audio at `PCM16.sampleRate`, and when its last sample was heard
/// (seconds on the audio host clock, the same clock as `ProcessInfo.systemUptime`).
public struct AudioFrame: Equatable, Sendable {
    public var samples: [Float]
    public var endTime: TimeInterval

    public init(samples: [Float], endTime: TimeInterval) {
        self.samples = samples
        self.endTime = endTime
    }
}

/// Microphone samples at the device rate in, fixed 20 ms frames at 16 kHz out.
///
/// Each frame is dated from the chunk it completes in: its end is the chunk's end minus the
/// samples that come after it. That follows the device clock exactly, so there is no drift to
/// correct even over hours, and a gap after a device hiccup shows up as a gap in the times.
public struct MicrophonePipeline: Sendable {
    public let outputRate: Double
    public let frameLength: Int
    private var resampler: StreamingResampler
    private var pending: [Float] = []

    public init(inputRate: Double, outputRate: Double = PCM16.sampleRate, frameDuration: TimeInterval = 0.02) {
        resampler = StreamingResampler(inputRate: inputRate, outputRate: outputRate)
        self.outputRate = outputRate
        frameLength = max(1, Int((outputRate * frameDuration).rounded()))
    }

    public var inputRate: Double { resampler.inputRate }

    /// Feeds one chunk whose last sample was heard at `time`.
    public mutating func process(_ samples: [Float], endingAt time: TimeInterval) -> [AudioFrame] {
        pending += resampler.process(samples)
        guard pending.count >= frameLength else { return [] }
        let count = pending.count / frameLength
        var frames: [AudioFrame] = []
        frames.reserveCapacity(count)
        for k in 0..<count {
            let after = pending.count - (k + 1) * frameLength
            frames.append(AudioFrame(
                samples: Array(pending[(k * frameLength)..<((k + 1) * frameLength)]),
                endTime: time - Double(after) / outputRate))
        }
        pending.removeFirst(count * frameLength)
        return frames
    }
}
