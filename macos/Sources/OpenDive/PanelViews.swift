import AppKit
import OpenDiveCore
import SwiftUI

@MainActor
final class PanelModel: ObservableObject {
    @Published var pinned = false
    @Published var preparing = false
    @Published var pressed = false
}

struct WindowContent: View {
    @ObservedObject var model: PanelModel
    let titleBarHeight: CGFloat
    let start: () -> Void
    let pin: () -> Void
    let settings: () -> Void

    @Environment(\.accessibilityReduceTransparency) private var opaque
    @Environment(\.colorSchemeContrast) private var contrast
    @State private var showProgress = false
    @State private var hovering = false

    var body: some View {
        ZStack(alignment: .topLeading) {
            Theme.glass.opacity(opaque ? 1 : 0.92)

            Text("OpenDive")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: Layout.windowSize.width, height: titleBarHeight)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            Rectangle()
                .fill(.black.opacity(0.13))
                .frame(height: 1)
                .offset(y: titleBarHeight - 1)

            HStack(spacing: 0) {
                UtilityButton(
                    symbol: model.pinned ? "pin.fill" : "pin",
                    label: model.pinned ? "Unpin window" : "Keep window on top",
                    action: pin
                )
                .accessibilityValue(model.pinned ? "On" : "Off")
                UtilityButton(symbol: "gearshape", label: "Settings", action: settings)
            }
            .position(x: Layout.windowSize.width - 46, y: Layout.utilityCenterY(titleHeight: titleBarHeight))

            Button(action: start) {
                Group {
                    if showProgress && model.preparing {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "play.fill")
                            .resizable().scaledToFit()
                            .frame(width: 18, height: 20)
                            .offset(x: 2)
                    }
                }
                .foregroundStyle(.white)
                .frame(width: Layout.playFrame.width, height: Layout.playFrame.height)
            }
            .buttonStyle(PlayStyle(pressed: model.pressed || model.preparing, hovering: hovering))
            .keyboardShortcut(.defaultAction)
            .onHover { hovering = $0 }
            .accessibilityLabel(model.preparing ? "Preparing session" : "Start session")
            .accessibilityIdentifier("startSession")
            .help("Start session (Return)")
            .position(x: Layout.playFrame.midX, y: Layout.playFrame.midY)

            Text(showProgress && model.preparing ? "Preparing session…" : "Click to start a session")
                .font(.system(size: 12))
                .foregroundStyle(.white.opacity(contrast == .increased ? 1 : 0.73))
                .accessibilityHidden(true)
                .position(x: Layout.playFrame.midX, y: Layout.hintCenterY)
        }
        .frame(width: Layout.windowSize.width, height: Layout.windowSize.height)
        .clipShape(RoundedRectangle(cornerRadius: Layout.windowRadius, style: .continuous))
        .task(id: model.preparing) {
            showProgress = false
            guard model.preparing else { return }
            try? await Task.sleep(for: .milliseconds(200))
            if !Task.isCancelled { showProgress = true }
        }
    }
}

private struct UtilityButton: View {
    let symbol: String
    let label: String
    let action: () -> Void
    @Environment(\.colorSchemeContrast) private var contrast
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 16, weight: .light))
                .foregroundStyle(.white.opacity(hovering || contrast == .increased ? 1 : 0.67))
                .frame(width: 32, height: 32)
                .background(.white.opacity(hovering ? 0.1 : 0), in: Circle())
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(label)
        .accessibilityLabel(label)
    }
}

private struct PlayStyle: ButtonStyle {
    let pressed: Bool
    let hovering: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        let down = pressed || configuration.isPressed
        let top = down ? 0.13 : (hovering ? 0.26 : 0.21)
        let bottom = down ? 0.06 : (hovering ? 0.15 : 0.095)
        configuration.label
            .background {
                Circle().fill(
                    LinearGradient(colors: [.white.opacity(top), .white.opacity(bottom)],
                                   startPoint: .top, endPoint: .bottom)
                )
                if down {
                    let radius = Layout.playFrame.width / 2
                    Circle().fill(RadialGradient(
                        colors: [.clear, .black.opacity(0.12)],
                        center: UnitPoint(x: 0.5, y: 0.52), startRadius: radius - 6, endRadius: radius
                    ))
                }
            }
            .overlay(Circle().strokeBorder(.white.opacity(down ? 0.21 : 0.28), lineWidth: 1))
            .contentShape(Circle())
            .animation(reduceMotion ? nil : .easeOut(duration: Morph.pressDuration), value: down)
            .animation(reduceMotion ? nil : .easeOut(duration: Morph.pressDuration), value: hovering)
    }
}

@MainActor
final class SessionBarModel: ObservableObject {
    @Published private(set) var transcript = BarTranscript()
    @Published private(set) var levels = Array(repeating: 0.0, count: 6)

    func updateTranscript(_ text: String, isFinal: Bool) {
        transcript.update(text, isFinal: isFinal, at: ProcessInfo.processInfo.systemUptime)
    }

    func updateLevel(_ level: Double) {
        let sample = level.isFinite ? min(1, max(0, level)) : 0
        guard sample > 0 || levels.contains(where: { $0 > 0 }) else { return }
        levels = Array(levels.dropFirst()) + [sample]
    }

    func reset() {
        transcript = BarTranscript()
        levels = Array(repeating: 0, count: levels.count)
    }
}

struct BarContent: View {
    @ObservedObject var model: SessionBarModel
    let stop: () -> Void
    let moved: () -> Void
    @Environment(\.accessibilityReduceTransparency) private var opaque
    @State private var hovering = false

    var body: some View {
        ZStack(alignment: .topLeading) {
            Capsule().fill(Theme.barGlass.opacity(opaque ? 1 : 0.91))
            Waveform(levels: model.levels)
                .position(x: Layout.waveFrame.midX, y: Layout.waveFrame.midY)
            TranscriptLine(transcript: model.transcript)
                .frame(width: Layout.transcriptFrame.width, height: Layout.transcriptFrame.height)
                .position(x: Layout.transcriptFrame.midX, y: Layout.transcriptFrame.midY)
            PointerArea(onDragEnd: moved)
                .frame(width: Layout.stopFrame.minX - 4, height: Layout.barSize.height)
                .accessibilityHidden(true)
            Button(action: stop) {
                Text("Stop")
                    .font(.system(size: 14))
                    .foregroundStyle(.white)
                    .frame(width: Layout.stopFrame.width, height: Layout.stopFrame.height)
                    .background(.white.opacity(hovering ? 0.27 : 0.17), in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .onHover { hovering = $0 }
            .accessibilityLabel("Stop session")
            .accessibilityIdentifier("stopSession")
            .help("Stop session")
            .position(x: Layout.stopFrame.midX, y: Layout.stopFrame.midY)
        }
        .frame(width: Layout.barSize.width, height: Layout.barSize.height)
        .overlay(Capsule().strokeBorder(.white.opacity(0.12), lineWidth: 0.5).allowsHitTesting(false))
    }
}

private struct Waveform: View {
    let levels: [Double]
    private let idle: [CGFloat] = [5, 13, 20, 9, 15, 5]
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 2) {
            ForEach(levels.indices, id: \.self) { index in
                Capsule()
                    .fill(.white)
                    .frame(width: 2, height: idle[index] + (reduceMotion ? 0 : levels[index] * 10))
            }
        }
        .frame(width: Layout.waveFrame.width, height: Layout.waveFrame.height)
        .animation(.linear(duration: 0.075), value: levels)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Session active. Microphone and screen sharing on.")
    }
}

private struct TranscriptLine: View {
    let transcript: BarTranscript
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var expired = false

    var body: some View {
        Color.clear
            .frame(height: 22)
            .overlay(alignment: .leading) {
                if !expired && !transcript.text.isEmpty {
                    if reduceMotion {
                        Text(verbatim: transcript.latest)
                            .lineLimit(1)
                            .truncationMode(.head)
                    } else {
                        scrollingText
                    }
                }
            }
            .font(.system(size: 13))
            .foregroundStyle(.white)
            .clipped()
            .mask {
                LinearGradient(
                    stops: [
                        .init(color: .clear, location: 0), .init(color: .white, location: 0.09),
                        .init(color: .white, location: 0.91), .init(color: .clear, location: 1)
                    ],
                    startPoint: .leading, endPoint: .trailing
                )
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Conversation")
            .accessibilityValue(transcript.latest)
            .accessibilityHidden(expired || transcript.text.isEmpty)
            .task(id: transcript.updatedAt) {
                expired = false
                guard !transcript.text.isEmpty else { return }
                try? await Task.sleep(for: .seconds(BarTranscript.duration))
                if !Task.isCancelled { expired = true }
            }
    }

    private var scrollingText: some View {
        let attributes: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 13)]
        let width = (transcript.text as NSString).size(withAttributes: attributes).width
        let latest = (transcript.latest as NSString).size(withAttributes: attributes).width
        return GeometryReader { geo in
            TimelineView(.animation(minimumInterval: 1 / 30)) { _ in
                let x = transcript.offset(
                    width: width, latestWidth: latest, viewport: geo.size.width,
                    at: ProcessInfo.processInfo.systemUptime
                )
                Text(verbatim: transcript.text)
                    .fixedSize()
                    .frame(height: geo.size.height)
                    .offset(x: x)
            }
        }
    }
}
