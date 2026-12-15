package enum PanelControlState: Sendable {
    case normal, hovered, pressed, disabled

    package init(enabled: Bool, hovering: Bool, pressed: Bool) {
        if !enabled { self = .disabled }
        else if pressed { self = .pressed }
        else { self = hovering ? .hovered : .normal }
    }
}

/// sRGB colors for the launcher and session bar. The play disc stays white in both appearances.
package struct PanelPalette: Sendable, Equatable {
    package let dark: Bool
    package let increasedContrast: Bool

    package init(dark: Bool, increasedContrast: Bool) {
        self.dark = dark
        self.increasedContrast = increasedContrast
    }

    package var launcher: UInt32 { dark ? 0x27292B : 0xF3F3F4 }
    package var bar: UInt32 { dark ? 0x212426 : 0xFAFAFA }
    package var text: UInt32 {
        if increasedContrast { return dark ? 0xFFFFFF : 0x000000 }
        return dark ? 0xEFF3F4 : 0x313638
    }
    package var hint: UInt32 { increasedContrast ? text : (dark ? 0xC0CBCC : 0x565D60) }
    package var pin: UInt32 { dark || increasedContrast ? hint : 0x50575A }
    package var playInk: UInt32 { increasedContrast ? 0x005C5A : 0x088A87 }
    package var accent: UInt32 { dark ? (increasedContrast ? 0x86ECE3 : 0x57D6CC) : playInk }
    package var stopInk: UInt32 { increasedContrast ? text : (dark ? 0x86ECE3 : 0x046B69) }

    package func stopFill(_ state: PanelControlState) -> UInt32 {
        switch state {
        case .normal: dark ? 0x233E40 : 0xEAF4F3
        case .hovered: dark ? 0x28494C : 0xD8ECEB
        case .pressed: dark ? 0x305454 : 0xC6E4E2
        case .disabled: launcher
        }
    }
}
