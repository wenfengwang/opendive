import Foundation

extension SessionEngine {
    nonisolated static func isRecent(_ frame: ScreenFrame) -> Bool {
        let age = Date().timeIntervalSince1970 - frame.capturedAt
        return !frame.jpeg.isEmpty && (0...2).contains(age)
    }

    public nonisolated static func isFresh(
        _ command: SessionCommand, from original: (ScreenFrame, [UInt8]), to current: (ScreenFrame, [UInt8])
    ) -> Bool {
        let width = FrameSampling.thumbnailWidth
        let height = FrameSampling.thumbnailHeight
        guard current.0.geometry == original.0.geometry,
              current.0.capturedAt >= original.0.capturedAt,
              !original.0.jpeg.isEmpty, isRecent(current.0),
              original.1.count == width * height, current.1.count == width * height,
              ChangeGate.meanAbsoluteDifference(original.1, current.1) < 12 else { return false }

        func unchanged(_ x: Double, _ y: Double) -> Bool {
            guard (0...1000).contains(x), (0...1000).contains(y) else { return false }
            let column = min(width - 1, Int(x * Double(width) / FrameGeometry.gridSize))
            let row = min(height - 1, Int(y * Double(height) / FrameGeometry.gridSize))
            var difference = 0
            var count = 0
            for r in max(0, row - 1)...min(height - 1, row + 1) {
                for c in max(0, column - 1)...min(width - 1, column + 1) {
                    let index = r * width + c
                    let change = abs(Int(original.1[index]) - Int(current.1[index]))
                    if r == row, c == column, change >= 80 { return false }
                    difference += change
                    count += 1
                }
            }
            return difference < 24 * count
        }

        switch command {
        case .confirm(_, let x, let y), .action(.click(let x, let y, _, _)), .action(.move(let x, let y)),
             .action(.scroll(let x, let y, _, _)), .action(.point(let x, let y, _)),
             .action(.circle(let x, let y, _, _, _)):
            return unchanged(x, y)
        case .action(.drag(let x, let y, let toX, let toY)):
            return unchanged(x, y) && unchanged(toX, toY)
        default:
            return true
        }
    }
}
