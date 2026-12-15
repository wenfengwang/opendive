import Foundation

/// RIFF/WAVE files holding 16-bit PCM, the container the model accepts for audio input.
public enum WAV {
    /// Wraps little-endian 16-bit PCM in a canonical 44-byte WAV header.
    /// A trailing odd byte is dropped.
    public static func encode(pcm16: Data, sampleRate: Int = Int(PCM16.sampleRate), channels: Int = 1) -> Data {
        let dataSize = pcm16.count & ~1
        let blockAlign = channels * 2
        var wav = Data(capacity: 44 + dataSize)
        wav.append(contentsOf: Array("RIFF".utf8))
        append32(&wav, 36 + dataSize)
        wav.append(contentsOf: Array("WAVEfmt ".utf8))
        append32(&wav, 16)                       // fmt chunk size
        append16(&wav, 1)                        // PCM
        append16(&wav, channels)
        append32(&wav, sampleRate)
        append32(&wav, sampleRate * blockAlign)  // byte rate
        append16(&wav, blockAlign)
        append16(&wav, 16)                       // bits per sample
        wav.append(contentsOf: Array("data".utf8))
        append32(&wav, dataSize)
        wav.append(pcm16.prefix(dataSize))
        return wav
    }

    /// Reads back a 16-bit PCM WAV written by `encode`. Nil for anything else.
    public static func decode(_ wav: Data) -> (pcm16: Data, sampleRate: Int, channels: Int)? {
        let bytes = [UInt8](wav)
        guard bytes.count >= 44,
              String(decoding: bytes[0..<4], as: UTF8.self) == "RIFF",
              String(decoding: bytes[8..<16], as: UTF8.self) == "WAVEfmt ",
              read16(bytes, 20) == 1, read16(bytes, 34) == 16,
              String(decoding: bytes[36..<40], as: UTF8.self) == "data"
        else { return nil }
        let size = min(read32(bytes, 40), bytes.count - 44)
        return (Data(bytes[44..<(44 + size)]), read32(bytes, 24), read16(bytes, 22))
    }

    private static func append16(_ data: inout Data, _ value: Int) {
        data.append(UInt8(value & 0xFF))
        data.append(UInt8((value >> 8) & 0xFF))
    }

    private static func append32(_ data: inout Data, _ value: Int) {
        append16(&data, value & 0xFFFF)
        append16(&data, (value >> 16) & 0xFFFF)
    }

    private static func read16(_ b: [UInt8], _ i: Int) -> Int { Int(b[i]) | Int(b[i + 1]) << 8 }
    private static func read32(_ b: [UInt8], _ i: Int) -> Int { read16(b, i) | read16(b, i + 2) << 16 }
}
