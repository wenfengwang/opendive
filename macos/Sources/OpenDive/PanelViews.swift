import AppKit
import OpenDiveCore
import SwiftUI

@MainActor
final class PanelModel: ObservableObject {
    @Published var preparing = false
    @Published var pressed = false
    /// Why the last session ended, shown until the next one starts.
    @Published var notice: String?
}

struct WindowContent: View {
    @ObservedObject var model: PanelModel
    let titleBarHeight: CGFloat
    let start: () -> Void
    let history: () -> Void
    let settings: () -> Void

    @Environment(\.panelPalette) private var palette
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var showProgress = false
    @State private var hovering = false
    @State private var utilityHint: String?

    var body: some View {
        let outline = RoundedRectangle(cornerRadius: Layout.windowRadius, style: .continuous)
        ZStack(alignment: .topLeading) {
            PanelSurface(color: palette.launcher)
                .overlay(RadialGradient(
                    colors: [Color(hex: palette.accent).opacity(0.07), .clear],
                    center: .center, startRadius: 0, endRadius: 230
                ))

            Text("OpenDive")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Color(hex: palette.text))
                .frame(width: Layout.windowSize.width, height: titleBarHeight)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            Rectangle()
                .fill(palette.hairline)
                .frame(height: 1)
                .offset(y: titleBarHeight - 1)

            HStack(spacing: 0) {
                UtilityButton(symbol: "clock.arrow.circlepath", color: palette.accent, label: "Session History",
                              hint: $utilityHint, action: history)
                UtilityButton(symbol: "gearshape", color: palette.accent, label: "Settings", hint: $utilityHint, action: settings)
            }
            .position(x: Layout.windowSize.width - 46, y: Layout.utilityCenterY(titleHeight: titleBarHeight))
            if let utilityHint {
                Text(utilityHint)
                    .font(.system(size: 11))
                    .foregroundStyle(Color(hex: palette.hint))
                    .fixedSize()
                    .frame(width: 160, alignment: .trailing)
                    .position(x: Layout.windowSize.width - 16 - 80, y: Layout.utilityCenterY(titleHeight: titleBarHeight) + 26)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }

            Button(action: start) {
                Group {
                    if showProgress && model.preparing {
                        TimelineView(.animation(minimumInterval: 1 / 30, paused: reduceMotion)) { context in
                            let turn = context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1)
                            Circle().trim(from: 0, to: 0.74)
                                .stroke(style: StrokeStyle(lineWidth: 2.2, lineCap: .round))
                                .frame(width: 16, height: 16)
                                .rotationEffect(.degrees(reduceMotion ? 0 : turn * 360))
                        }
                    } else {
                        Image(systemName: "play.fill")
                            .resizable().scaledToFit()
                            .frame(width: 18, height: 20)
                            .offset(x: 2)
                            .opacity(model.preparing ? 0.6 : 1)
                    }
                }
                .foregroundStyle(Color(hex: palette.playInk))
                .frame(width: Layout.playFrame.width, height: Layout.playFrame.height)
                .contentShape(Circle())
            }
            .buttonStyle(PanelButtonStyle(kind: .play, hovering: hovering, pressed: model.pressed))
            .keyboardShortcut(.defaultAction)
            .disabled(model.preparing)
            .onHover { hovering = $0 }
            .accessibilityLabel(model.preparing ? "Preparing session" : "Start session")
            .accessibilityIdentifier("startSession")
            .help("Start session (Return)")
            .position(x: Layout.playFrame.midX, y: Layout.playFrame.midY)

            Text(showProgress && model.preparing ? "Preparing session…" : (model.notice ?? "Click to start a session"))
                .font(.system(size: model.notice == nil ? 12 : 11))
                .foregroundStyle(Color(hex: palette.hint))
                .multilineTextAlignment(.center)
                .lineLimit(2)
                .frame(width: Layout.windowSize.width - 48)
                .help(model.notice ?? "")
                .accessibilityHidden(model.notice == nil)
                .position(x: Layout.playFrame.midX, y: Layout.hintCenterY)
        }
        .frame(width: Layout.windowSize.width, height: Layout.windowSize.height)
        .clipShape(outline)
        .overlay(outline.strokeBorder(palette.hairline, lineWidth: 0.6).allowsHitTesting(false))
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
    let color: UInt32
    let label: String
    @Binding var hint: String?
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 16))
                .foregroundStyle(Color(hex: color))
                .frame(width: 32, height: 32)
                .contentShape(Rectangle())
        }
        .buttonStyle(PanelButtonStyle(kind: .utility, hovering: hovering))
        .onHover { inside in
            hovering = inside
            if inside { hint = label } else if hint == label { hint = nil }
        }
        .help(label)
        .accessibilityLabel(label)
    }
}

private struct PanelButtonStyle: ButtonStyle {
    enum Kind { case utility, play, stop }
    let kind: Kind
    let hovering: Bool
    var pressed = false
    @Environment(\.isEnabled) private var enabled
    @Environment(\.panelPalette) private var palette
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        let state = PanelControlState(enabled: enabled, hovering: hovering, pressed: pressed || configuration.isPressed)
        configuration.label
            .opacity(enabled || kind == .play ? 1 : 0.6)
            .background { background(state) }
            .animation(reduceMotion ? nil : .easeOut(duration: Morph.pressDuration), value: state)
    }

    @ViewBuilder
    private func background(_ state: PanelControlState) -> some View {
        let down = state == .pressed
        let hot = state == .hovered
        let accent = Color(hex: palette.accent)
        switch kind {
        case .utility:
            if down || hot {
                let shape = RoundedRectangle(cornerRadius: 8, style: .continuous)
                shape.fill(down ? accent.opacity(0.12) : Color.white.opacity(palette.dark ? 0.1 : 0.85))
                    .overlay(shape.strokeBorder(palette.hairline, lineWidth: 0.5))
                    .padding(2)
            }
        case .play:
            let teal = Color(hex: palette.playInk)
            let inset = down || state == .disabled
            Circle().fill(LinearGradient(colors: [.white, Color(hex: 0xF9FCFC)], startPoint: .top, endPoint: .bottom))
                .shadow(color: .black.opacity(inset ? 0.02 : 0.075), radius: inset ? 1 : 2, y: 1)
                .shadow(color: teal.opacity(inset ? 0.04 : hot ? 0.17 : 0.12), radius: inset ? 2 : 7, y: inset ? 1 : 4)
            Circle().fill(teal.opacity(inset ? 0.11 : hot ? 0.04 : 0))
            if down {
                let radius = Layout.playFrame.width / 2
                Circle().fill(RadialGradient(
                    colors: [.clear, .black.opacity(0.12)],
                    center: UnitPoint(x: 0.5, y: 0.52), startRadius: radius - 6, endRadius: radius
                ))
            }
            Circle().strokeBorder(.white.opacity(0.95), lineWidth: 2)
            Circle().strokeBorder(teal.opacity(palette.increasedContrast ? 0.8 : hot || down ? 0.35 : 0.15), lineWidth: 0.7)
        case .stop:
            let pill = RoundedRectangle(cornerRadius: Layout.stopFrame.height / 2, style: .circular)
            pill.fill(Color(hex: palette.stopFill(state)))
                .overlay(pill.strokeBorder(accent.opacity(palette.increasedContrast ? 0.75 : hot ? 0.19 : 0.08), lineWidth: 0.5))
        }
    }
}

@MainActor
final class SessionBarModel: ObservableObject {
    @Published private(set) var transcript = BarTranscript()
    @Published private(set) var levels = Array(repeating: 0.0, count: 6)
    @Published private(set) var status: String?
    @Published var detailsShown = false

    func updateTranscript(_ text: String, isFinal: Bool) {
        transcript.update(text, isFinal: isFinal, at: ProcessInfo.processInfo.systemUptime)
    }

    func updateStatus(_ text: String?) {
        let next = text?.isEmpty == true ? nil : text
        if status != next { status = next }
    }

    func updateLevel(_ level: Double) {
        let sample = level.isFinite ? min(1, max(0, level)) : 0
        guard sample > 0 || levels.contains(where: { $0 > 0 }) else { return }
        levels = Array(levels.dropFirst()) + [sample]
    }

    func reset() {
        transcript = BarTranscript()
        levels = Array(repeating: 0, count: levels.count)
        status = nil
    }
}

struct BarContent: View {
    @ObservedObject var model: SessionBarModel
    let stop: () -> Void
    let details: () -> Void
    let moved: () -> Void
    @Environment(\.panelPalette) private var palette
    @State private var hovering = false
    @State private var hoveringDetails = false

    private var hint: String? {
        if hoveringDetails { return model.detailsShown ? "Hide live details" : "Show live details" }
        if hovering { return "Stop the session" }
        return nil
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            PanelSurface(color: palette.bar).clipShape(Capsule())
            Waveform(levels: model.levels)
                .foregroundStyle(Color(hex: palette.accent))
                .position(x: Layout.waveFrame.midX, y: Layout.waveFrame.midY)
            Group {
                if let hint {
                    Text(hint).font(.system(size: 13)).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    TranscriptLine(transcript: model.transcript, status: model.status)
                }
            }
                .foregroundStyle(Color(hex: palette.text))
                .frame(width: Layout.transcriptFrame.width, height: Layout.transcriptFrame.height)
                .position(x: Layout.transcriptFrame.midX, y: Layout.transcriptFrame.midY)
            PointerArea(onDragEnd: moved)
                .frame(width: Layout.detailsFrame.minX - 4, height: Layout.barSize.height)
                .accessibilityHidden(true)
            Button(action: details) {
                Image(systemName: model.detailsShown ? "chevron.up" : "chevron.down")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(Color(hex: palette.accent))
                    .frame(width: Layout.detailsFrame.width, height: Layout.detailsFrame.height)
                    .contentShape(Circle())
            }
            .buttonStyle(PanelButtonStyle(kind: .utility, hovering: hoveringDetails))
            .onHover { hoveringDetails = $0 }
            .accessibilityLabel(model.detailsShown ? "Hide live details" : "Show live details")
            .help(model.detailsShown ? "Hide live details" : "Show what was said and done")
            .position(x: Layout.detailsFrame.midX, y: Layout.detailsFrame.midY)
            Button(action: stop) {
                Text("Stop")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(Color(hex: palette.stopInk))
                    .frame(width: Layout.stopFrame.width, height: Layout.stopFrame.height)
                    .contentShape(Capsule())
            }
            .buttonStyle(PanelButtonStyle(kind: .stop, hovering: hovering))
            .onHover { hovering = $0 }
            .accessibilityLabel("Stop session")
            .accessibilityIdentifier("stopSession")
            .help("Stop session")
            .position(x: Layout.stopFrame.midX, y: Layout.stopFrame.midY)
        }
        .frame(width: Layout.barSize.width, height: Layout.barSize.height)
        .overlay(Capsule().strokeBorder(palette.hairline, lineWidth: 0.6).allowsHitTesting(false))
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
    let status: String?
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
                } else if let status {
                    Text(verbatim: status)
                        .lineLimit(1)
                        .foregroundStyle(.secondary)
                }
            }
            .font(.system(size: 13))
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
            .accessibilityValue(!expired && !transcript.text.isEmpty ? transcript.latest : (status ?? ""))
            .accessibilityHidden((expired || transcript.text.isEmpty) && status == nil)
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
