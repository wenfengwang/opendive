import CoreGraphics
import Foundation

public enum Phase: Equatable, Sendable {
    case window, toBar, bar, toWindow, hidden
}

public struct SessionMachine: Sendable {
    public private(set) var phase: Phase = .window

    public init() {}

    public var isInSession: Bool { phase == .toBar || phase == .bar }

    @discardableResult
    public mutating func start() -> Bool {
        guard phase == .window || phase == .toWindow else { return false }
        phase = .toBar
        return true
    }

    @discardableResult
    public mutating func stop() -> Bool {
        guard isInSession else { return false }
        phase = .toWindow
        return true
    }

    public mutating func finishTransition(from expected: Phase) {
        guard phase == expected else { return }
        switch phase {
        case .toBar: phase = .bar
        case .toWindow: phase = .window
        default: break
        }
    }

    @discardableResult
    public mutating func close() -> Bool {
        guard phase == .window else { return false }
        phase = .hidden
        return true
    }

    @discardableResult
    public mutating func reopen() -> Bool {
        guard phase == .hidden else { return false }
        phase = .window
        return true
    }
}

public enum Layout {
    public static let windowSize = CGSize(width: 378, height: 299)
    public static let windowRadius: CGFloat = 14
    public static let titleBarHeight: CGFloat = 27
    public static let playFrame = CGRect(x: windowSize.width / 2 - 37, y: 106.5, width: 74, height: 74)
    public static let hintCenterY: CGFloat = 206
    public static func utilityCenterY(titleHeight: CGFloat) -> CGFloat { titleHeight + 24 }
    public static let barSize = CGSize(width: 329, height: 55)
    public static let barRadius = barSize.height / 2
    public static let barTopMargin: CGFloat = 27
    public static let waveFrame = CGRect(x: 43, y: (barSize.height - 32) / 2, width: 22, height: 32)
    public static let stopFrame = CGRect(x: barSize.width - 16 - 58, y: waveFrame.minY, width: 58, height: 32)
    public static let detailsFrame = CGRect(x: stopFrame.minX - 4 - 32, y: waveFrame.minY, width: 32, height: 32)
    public static let transcriptFrame = CGRect(
        x: waveFrame.maxX + 8, y: (barSize.height - 22) / 2,
        width: detailsFrame.minX - waveFrame.maxX - 16, height: 22
    )

    public static func windowFrame(in display: CGRect) -> CGRect {
        CGRect(x: display.midX - windowSize.width / 2, y: display.midY - windowSize.height / 2,
               width: windowSize.width, height: windowSize.height)
    }

    public static func barFrame(in visible: CGRect, savedOrigin: CGPoint?) -> CGRect {
        let fallback = CGPoint(x: visible.midX - barSize.width / 2, y: visible.maxY - barTopMargin - barSize.height)
        let origin = savedOrigin.flatMap { $0.x.isFinite && $0.y.isFinite ? $0 : nil } ?? fallback
        let x = min(max(origin.x, visible.minX), visible.maxX - barSize.width)
        let y = min(max(origin.y, visible.minY), visible.maxY - barSize.height)
        return CGRect(origin: CGPoint(x: x, y: y), size: barSize)
    }
}

public enum Morph {
    public static let pressDuration: TimeInterval = 0.1
    public static let startDelay: TimeInterval = pressDuration + 0.15
    public static let crossfadeDuration: TimeInterval = 0.15
}
