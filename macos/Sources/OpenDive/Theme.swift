import OpenDiveCore
import SwiftUI

enum Theme {
    static let steel = Color(hex: 0x4E6E8F)
    static let surface = Color.white
    static let hairline = Color.black.opacity(0.08)
    static let titleInk = Color(hex: 0x111111)
}

extension EnvironmentValues {
    var panelPalette: PanelPalette {
        PanelPalette(dark: colorScheme == .dark, increasedContrast: colorSchemeContrast == .increased)
    }
}

extension PanelPalette {
    var hairline: Color {
        (dark ? Color.white : .black).opacity(increasedContrast ? 0.4 : (dark ? 0.16 : 0.09))
    }
}

struct PanelSurface: View {
    let color: UInt32
    @Environment(\.accessibilityReduceTransparency) private var opaque

    var body: some View {
        if opaque {
            Color(hex: color)
        } else {
            Rectangle().fill(.regularMaterial)
                .overlay(Color(hex: color).opacity(0.72))
        }
    }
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
