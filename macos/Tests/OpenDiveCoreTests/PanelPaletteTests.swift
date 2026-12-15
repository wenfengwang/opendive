import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Launcher and session bar palette")
struct PanelPaletteTests {
    @Test func disabledControlsIgnoreHoverAndPress() {
        #expect(PanelControlState(enabled: true, hovering: false, pressed: false) == .normal)
        #expect(PanelControlState(enabled: true, hovering: true, pressed: false) == .hovered)
        #expect(PanelControlState(enabled: true, hovering: true, pressed: true) == .pressed)
        #expect(PanelControlState(enabled: false, hovering: true, pressed: true) == .disabled)
    }

    @Test(arguments: [false, true], [false, true])
    func controlsRemainLegible(dark: Bool, increasedContrast: Bool) {
        let colors = PanelPalette(dark: dark, increasedContrast: increasedContrast)
        #expect(contrast(colors.hint, colors.launcher) >= 4.5)
        #expect(contrast(colors.text, colors.bar) >= 4.5)
        #expect(contrast(colors.pin, colors.launcher) >= 3)
        #expect(contrast(colors.accent, colors.launcher) >= 3)
        #expect(contrast(colors.accent, colors.bar) >= 3)
        #expect(contrast(colors.playInk, 0xF9FCFC) >= 3)

        let active: [PanelControlState] = [.normal, .hovered, .pressed]
        let fills = active.map { colors.stopFill($0) }
        #expect(Set(fills).count == active.count)
        for fill in fills {
            #expect(contrast(colors.stopInk, fill) >= 4.5)
        }
    }

    @Test func playKeepsTheSameTealOnWhiteInBothAppearances() {
        for dark in [true, false] {
            let colors = PanelPalette(dark: dark, increasedContrast: false)
            #expect(colors.playInk == 0x088A87)
            #expect(colors.accent != colors.pin)
        }
    }

    private func contrast(_ first: UInt32, _ second: UInt32) -> Double {
        func luminance(_ rgb: UInt32) -> Double {
            func channel(_ shift: Int) -> Double {
                let s = Double((rgb >> shift) & 255) / 255
                return s <= 0.04045 ? s / 12.92 : pow((s + 0.055) / 1.055, 2.4)
            }
            return 0.2126 * channel(16) + 0.7152 * channel(8) + 0.0722 * channel(0)
        }
        let a = luminance(first), b = luminance(second)
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}
