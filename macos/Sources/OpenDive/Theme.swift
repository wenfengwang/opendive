import SwiftUI

enum Theme {
    static let glass = LinearGradient(
        colors: [Color(hex: 0x4B668F), Color(hex: 0x395A8D), Color(hex: 0x44668E)],
        startPoint: .topLeading,
        endPoint: .bottomTrailing
    )
    static let barGlass = Color(hex: 0x54789C)
    static let steel = Color(hex: 0x4E6E8F)
    static let surface = Color.white
    static let hairline = Color.black.opacity(0.08)
    static let titleInk = Color(hex: 0x111111)
    static let secondaryInk = Color.secondary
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
