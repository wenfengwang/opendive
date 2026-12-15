import SwiftUI

enum Theme {
    static let glass = LinearGradient(
        stops: [
            .init(color: Color(hex: 0x657689), location: 0),
            .init(color: Color(hex: 0x385D90), location: 0.34),
            .init(color: Color(hex: 0x31558F), location: 0.55),
            .init(color: Color(hex: 0x4B6D94), location: 0.86),
            .init(color: Color(hex: 0x3E618E), location: 1)
        ],
        startPoint: UnitPoint(x: 0.15, y: 0),
        endPoint: UnitPoint(x: 0.78, y: 1)
    )
    static let barGlass = LinearGradient(
        colors: [Color(hex: 0x5080A6), Color(hex: 0x6586A6)],
        startPoint: .top, endPoint: .bottom
    )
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
