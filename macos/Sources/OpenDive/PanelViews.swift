import OpenDiveCore
import SwiftUI

/// Values the morph drives every frame.
@MainActor
final class PanelModel: ObservableObject {
    @Published var windowContent: Double = 1
    @Published var barContent: Double = 0
    @Published var barHovered = false
}

struct PanelActions {
    var start: () -> Void
    var stop: () -> Void
    var close: () -> Void
    var minimize: () -> Void
    var openSettings: () -> Void
    var barMoved: () -> Void
}

/// Contents of both forms. The surface itself (white fill, rounded corners, hairline) is the panel's
/// own layer, which the controller resizes in step with the window so it never lags the morph.
struct PanelRoot: View {
    @ObservedObject var model: PanelModel
    let actions: PanelActions

    var body: some View {
        Color.clear
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay {
                WindowContent(actions: actions, interactive: model.windowContent > 0.99)
                    .frame(width: Layout.windowSize.width, height: Layout.windowSize.height)
                    .opacity(model.windowContent)
                    .allowsHitTesting(model.windowContent > 0.99)
                    .accessibilityHidden(model.windowContent < 0.5)
            }
            .overlay {
                BarContent(hovered: model.barHovered)
                    .frame(width: Layout.barSize.width, height: Layout.barSize.height)
                    .opacity(model.barContent)
                    .overlay {
                        if model.barContent > 0.99 {
                            PointerArea(
                                onClick: actions.stop,
                                onHover: { model.barHovered = $0 },
                                onDragEnd: actions.barMoved
                            )
                            .accessibilityElement()
                            .accessibilityLabel("Stop session")
                            .accessibilityAddTraits(.isButton)
                            .accessibilityAction { actions.stop() }
                        }
                    }
                    .accessibilityHidden(model.barContent < 0.5)
            }
    }
}

// MARK: - Window

struct WindowContent: View {
    let actions: PanelActions
    /// AppKit views ignore SwiftUI hit-testing rules, so the drag area only exists while the window is at rest.
    let interactive: Bool

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                if interactive {
                    PointerArea()   // drag the window by its title bar
                }
                Text("OpenDive")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(Theme.titleInk)
                    .allowsHitTesting(false)
                HStack {
                    TrafficLights(close: actions.close, minimize: actions.minimize)
                    Spacer()
                    SettingsButton(action: actions.openSettings)
                }
                .padding(.leading, 23)
                .padding(.trailing, 25)
            }
            .frame(height: Layout.titleBarHeight)

            Rectangle().fill(Theme.divider).frame(height: 1)

            VStack(spacing: 16) {
                Text("Talk naturally and share your screen.")
                    .font(.system(size: 15))
                    .foregroundStyle(Theme.bodyInk)
                StartButton(action: actions.start)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .offset(y: -3)
        }
    }
}

struct TrafficLights: View {
    let close: () -> Void
    let minimize: () -> Void
    @State private var hovered = false

    var body: some View {
        HStack(spacing: 8) {
            light(Theme.close, symbol: "xmark", label: "Close", action: close)
            light(Theme.minimize, symbol: "minus", label: "Minimize", action: minimize)
            light(Theme.zoom, symbol: nil, label: "Zoom", action: nil)
        }
        .onHover { hovered = $0 }
    }

    private func light(_ color: Color, symbol: String?, label: String, action: (() -> Void)?) -> some View {
        Button {
            action?()
        } label: {
            Circle()
                .fill(color)
                .overlay(Circle().strokeBorder(Color.black.opacity(0.12), lineWidth: 0.5))
                .overlay {
                    if hovered, let symbol {
                        Image(systemName: symbol)
                            .font(.system(size: 6.5, weight: .heavy))
                            .foregroundStyle(Color.black.opacity(0.55))
                    }
                }
                .frame(width: 12, height: 12)
        }
        .buttonStyle(.plain)
        .allowsHitTesting(action != nil)   // zoom stays full colour, like the design, but does nothing
        .accessibilityLabel(label)
    }
}

struct SettingsButton: View {
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Text("Settings")
                .font(.system(size: 15))
                .foregroundStyle(hovered ? Theme.bodyInk : Theme.secondaryInk)
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

struct StartButton: View {
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 10) {
                Image(systemName: "play.fill").font(.system(size: 13))
                Text("Start session").font(.system(size: 16, weight: .semibold))
            }
            .foregroundStyle(.white)
            .frame(width: 157, height: 42)
        }
        .buttonStyle(StartButtonStyle(hovered: hovered))
        .onHover { hovered = $0 }
        .keyboardShortcut(.defaultAction)
    }
}

struct StartButtonStyle: ButtonStyle {
    let hovered: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(configuration.isPressed ? Theme.steelPressed : hovered ? Theme.steelHover : Theme.steel)
            )
            .scaleEffect(configuration.isPressed ? 0.98 : 1)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
            .animation(.easeOut(duration: 0.12), value: hovered)
            .contentShape(Rectangle())
    }
}

// MARK: - Bar

/// Listening, or Stop while the pointer is over the bar.
struct BarContent: View {
    let hovered: Bool

    var body: some View {
        ZStack {
            HStack(spacing: 10) {
                Circle().fill(Theme.steel).frame(width: 12, height: 12)
                Text("Listening")
            }
            .opacity(hovered ? 0 : 1)

            HStack(spacing: 10) {
                Circle()
                    .fill(Theme.steel)
                    .overlay(RoundedRectangle(cornerRadius: 0.8).fill(.white).frame(width: 5, height: 5))
                    .frame(width: 12, height: 12)
                Text("Stop")
            }
            .opacity(hovered ? 1 : 0)
        }
        .font(.system(size: 13, weight: .semibold))
        .foregroundStyle(Theme.barInk)
        .animation(.easeOut(duration: 0.15), value: hovered)
    }
}
