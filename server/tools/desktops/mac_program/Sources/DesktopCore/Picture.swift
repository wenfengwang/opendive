import CZlib
import Foundation

/// What a screen shows: rows of blue, green, red and a fourth byte without a meaning. It was taken between `t` and `t + err`.
public struct Picture: Sendable {
    public let size: Point
    public let t: Double
    public let err: Double
    public let pixels: [UInt8]

    public init(size: Point, t: Double, err: Double, pixels: [UInt8]) {
        self.size = size
        self.t = t
        self.err = err
        self.pixels = pixels
    }
}

/// Sends only the rows from the first to the last that is different from the picture before, because most of a screen stays as it is.
struct Sender {
    private var last: [UInt8] = []

    /// The numbers of these rows, and red, green and blue of all their points, compressed.
    mutating func next(_ picture: Picture) -> (rows: Range<Int>, packed: Data) {
        let rows = changed(picture)
        last = picture.pixels
        return (rows, rows.isEmpty ? Data() : packed(picture, rows))
    }

    private func changed(_ picture: Picture) -> Range<Int> {
        let width = 4 * picture.size.x, height = picture.size.y
        if last.count != picture.pixels.count { return 0..<height }
        return last.withUnsafeBytes { old in
            picture.pixels.withUnsafeBytes { new in
                let same = { (row: Int) in memcmp(old.baseAddress! + row * width, new.baseAddress! + row * width, width) == 0 }
                guard let first = (0..<height).first(where: { !same($0) }) else { return 0..<0 }
                return first..<((first..<height).last { !same($0) }! + 1)
            }
        }
    }

    private func packed(_ picture: Picture, _ rows: Range<Int>) -> Data {
        let points = rows.count * picture.size.x
        var colors = [UInt8](repeating: 0, count: 3 * points)
        picture.pixels.withUnsafeBufferPointer { from in
            colors.withUnsafeMutableBufferPointer { to in
                var i = 4 * rows.lowerBound * picture.size.x
                for j in stride(from: 0, to: 3 * points, by: 3) {
                    to[j] = from[i + 2]
                    to[j + 1] = from[i + 1]
                    to[j + 2] = from[i]
                    i += 4
                }
            }
        }
        var size = compressBound(uLong(colors.count))
        var out = [UInt8](repeating: 0, count: Int(size))
        guard compress2(&out, &size, colors, uLong(colors.count), 1) == Z_OK else { fatalError("the picture could not be compressed") }
        return Data(out[..<Int(size)])
    }
}
