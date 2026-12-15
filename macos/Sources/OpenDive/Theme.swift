import SwiftUI

/// Colours and type measured from the Figma design.
enum Theme {
    static let steel = Color(hex: 0x4E6E8F)
    static let steelHover = Color(hex: 0x45637F)
    static let steelPressed = Color(hex: 0x3C5770)

    static let surface = Color.white
    static let hairline = Color.black.opacity(0.08)
    static let divider = Color(hex: 0xEAEAEA)

    static let titleInk = Color(hex: 0x111111)
    static let bodyInk = Color(hex: 0x4A4F57)
    static let secondaryInk = Color(hex: 0x6B7079)
    static let barInk = Color(hex: 0x3A4B5D)

    static let close = Color(hex: 0xEC6A5E)
    static let minimize = Color(hex: 0xF4BF4F)
    static let zoom = Color(hex: 0x61C554)
}

extension Color {
    init(hex: UInt32) {
        self.init(
            .sRGB,
            red: Double((hex >> 16) & 0xFF) / 255,
            green: Double((hex >> 8) & 0xFF) / 255,
            blue: Double(hex & 0xFF) / 255,
            opacity: 1
        )
    }
}
