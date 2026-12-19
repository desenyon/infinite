import SwiftUI

/// Settings use a single high-contrast action and neutral selections.
struct SettingsSectionLabel: View {
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(.system(size: 10.5, weight: .medium, design: .monospaced))
            .tracking(0.45).foregroundStyle(Color(hex: 0xA4A4A9))
            .accessibilityAddTraits(.isHeader)
    }
}

struct SettingsButtonStyle: ButtonStyle {
    var primary = false
    var selected = false
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduce
    private let hover = State(initialValue: false)

    func makeBody(configuration: Configuration) -> some View {
        let fill: Color = primary ? Color(hex: 0xF4F3F1)
            : selected ? Color(hex: 0x363639) : hover.wrappedValue ? .white.opacity(0.06) : .clear
        configuration.label
            .foregroundStyle(primary ? Color(hex: 0x19191B) : selected ? .white : Color(hex: 0xE2E1E5))
            .background(fill, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .opacity(enabled ? configuration.isPressed ? 0.7 : 1 : 0.46)
            .scaleEffect(!reduce && configuration.isPressed ? 0.984 : 1)
            .onHover { hover.wrappedValue = $0 }
            .animation(reduce ? nil : .easeOut(duration: 0.13), value: hover.wrappedValue)
            .animation(reduce ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

struct PreferenceSwitch: ToggleStyle {
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduce

    func makeBody(configuration: Configuration) -> some View {
        Button { configuration.isOn.toggle() } label: {
            Capsule().fill(configuration.isOn ? Color(hex: 0xF1F0EC) : Color(hex: 0x454549))
                .frame(width: 35, height: 20)
                .overlay(alignment: configuration.isOn ? .trailing : .leading) {
                    Circle().fill(configuration.isOn ? Color(hex: 0x202022) : Color(hex: 0xEEEEF0))
                        .padding(3)
                }
                .frame(width: 36, height: 32)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).opacity(enabled ? 1 : 0.38)
        .animation(reduce ? nil : .spring(response: 0.21, dampingFraction: 0.86), value: configuration.isOn)
        .accessibilityRepresentation {
            Toggle(isOn: configuration.$isOn) { configuration.label }.toggleStyle(.switch)
        }
    }
}

struct SettingsRail<Tabs: View>: View {
    let model: AppModel
    let drafts: Drafts
    let voice: Voice
    let closeRail: () -> Void
    let short: Bool
    @ViewBuilder let tabs: () -> Tabs

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 9) {
                Image(systemName: "infinity").font(.system(size: 24, weight: .bold))
                Text("Infinite").font(.system(size: 20, weight: .medium)).tracking(-0.25)
                Spacer()
                Button(action: closeRail) {
                    Image(systemName: "sidebar.left").font(.system(size: 14))
                        .foregroundStyle(Theme.dim).frame(width: 26, height: 28)
                        .contentShape(Rectangle())
                }.buttonStyle(SettingsButtonStyle()).help("Hide sidebar")
                    .accessibilityLabel("Hide sidebar")
            }
            .padding(.horizontal, 9).padding(.top, 39).padding(.bottom, short ? 12 : 20)

            Button(action: model.onNewInfinite) {
                HStack(spacing: 10) {
                    Image(systemName: "plus").font(.system(size: 14, weight: .medium)).frame(width: 17)
                    Text("New Infinite").font(.system(size: 14, weight: .regular))
                    Spacer()
                    Text("⌘ N").font(Theme.mono(11.5, .medium)).opacity(0.72)
                }
                .padding(.horizontal, 12).frame(height: 38).contentShape(Rectangle())
            }
            .disabled(voice.active || voice.checkingMic)
            .keyboardShortcut("n", modifiers: .command).buttonStyle(SettingsButtonStyle(primary: true))
            VStack(spacing: 2) { tabs() }.padding(.top, short ? 10 : 16)

            if !short {
                Hairline().padding(.vertical, 18)
                HStack {
                    SettingsSectionLabel(text: "Engines")
                    Spacer()
                    Button { drafts.page = .models } label: {
                        Image(systemName: "slider.horizontal.3").font(.system(size: 13))
                            .frame(width: 23, height: 24).foregroundStyle(Theme.dim)
                    }.buttonStyle(SettingsButtonStyle()).accessibilityLabel("Configure engines")
                        .help("Configure engines")
                }
                .padding(.leading, 11).padding(.trailing, 7).padding(.bottom, 5)
                engine(name: "On this Mac", icon: "cpu", page: .voice, ready: model.hostState == .ready,
                       detail: model.hostState == .ready ? "Ready" : model.hostState == .starting ? "Starting" : "Offline")
                if let provider = model.selectedProvider, provider.id != "native" {
                    engine(name: provider.label, icon: "bubble.left.and.bubble.right",
                           page: .accounts, ready: provider.ready,
                           detail: provider.ready ? (provider.id == "chatgpt" ? "Connected" : "Ready") : "Connect")
                }
            }
            Spacer(minLength: 8)
            if short {
                MicCheckView(compact: true, voice: voice).padding(.bottom, 10)
            } else {
                MicCheckView(compact: false, voice: voice).padding(.bottom, 16)
            }
            if !short {
                HStack(spacing: 6) {
                    Image(systemName: "keyboard").font(.system(size: 13))
                    Text("Hold to talk").font(.system(size: 12))
                    Spacer()
                    Text("⌥ Space").font(Theme.mono(11.5, .medium))
                }.foregroundStyle(Theme.dim).padding(.horizontal, 9).padding(.bottom, 19)
                    .help("Tap ⌥ Space to type or hold it to talk")
            }
        }
        .padding(.horizontal, 13)
        .frame(width: 248)
        .background(Color(hex: 0x1D1D1F))
    }

    private func engine(name: String, icon: String, page: SettingsPage, ready: Bool, detail: String) -> some View {
        Button { drafts.page = page } label: {
            HStack(spacing: 9) {
                Image(systemName: icon).font(.system(size: 14)).frame(width: 18)
                Text(name).font(.system(size: 14)).lineLimit(1)
                Spacer(minLength: 2)
                Circle().fill(Color(hex: ready ? 0xA0CAAC : 0xFBD095)).frame(width: 6, height: 6)
                Text(detail).font(.system(size: 11.5)).foregroundStyle(Theme.dim)
            }.padding(.horizontal, 11).frame(height: 35).contentShape(Rectangle())
        }.buttonStyle(SettingsButtonStyle())
    }
}

/// An explicitly started local check. No saved audio and no command handler.
struct MicCheckView: View {
    let compact: Bool
    let voice: Voice
    private let samples = State(initialValue: [Double]())
    @Environment(\.accessibilityReduceMotion) private var reduce
    private var checking: Bool { voice.checkingMic }

    var body: some View {
        Button {
            if checking { voice.cancel() }
            else {
                samples.wrappedValue = []
                voice.begin(.micCheck)
            }
        } label: {
            VStack(alignment: .leading, spacing: 11) {
                HStack(spacing: 10) {
                    Image(systemName: checking ? "stop.fill" : "play.fill")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(Color(hex: 0x202023))
                        .frame(width: 29, height: 29).background(Color(hex: 0xF6F5F1), in: Circle())
                    VStack(alignment: .leading, spacing: 3) {
                        Text(checking ? "Listening…" : "Mic check")
                            .font(.system(size: 13.5, weight: .medium))
                        Text(checking ? "Click to stop" : "Local only · No credits")
                            .font(.system(size: 11.5)).foregroundStyle(Theme.dim)
                    }
                    Spacer(minLength: 0)
                }
                if !compact {
                    SignalBars(levels: samples.wrappedValue, active: checking)
                        .frame(height: 34).accessibilityHidden(true)
                }
                if checking {
                    Text(voice.text.isEmpty ? "Say a few words" : voice.text)
                        .font(.system(size: 12)).foregroundStyle(Theme.output)
                        .lineLimit(2).truncationMode(.head)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(hex: 0x29292C), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Theme.hair, lineWidth: 0.8))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!checking && (voice.active || voice.finishing))
        .help(checking ? "Stop mic check" : "Test transcription for 20 seconds without sending a task")
        .onChange(of: voice.level) {
            guard checking && !reduce else { return }
            var history = samples.wrappedValue
            history.append(voice.level)
            if history.count > 108 { history.removeFirst(history.count - 108) }
            samples.wrappedValue = history
        }
        .onDisappear { if checking { voice.cancel() } }
    }
}

private struct SignalBars: View {
    let levels: [Double]
    let active: Bool

    var body: some View {
        Canvas { context, size in
            let count = max(1, min(108, Int(size.width / 3.6)))
            let step = size.width / CGFloat(count)
            for n in 0..<count {
                let i = levels.count - count + n
                let x = Double(n)
                // Idle icon is static. Measured levels appear only during a check.
                let wave = 0.54 + 0.20 * sin(0.39 * x) + 0.19 * sin(0.145 * x + 0.6)
                let contour = wave * (0.73 + 0.24 * sin(2.31 * x) + 0.12 * cos(0.85 * x))
                let value = active ? (i < 0 ? 0 : min(1, levels[i] * 1.3)) : contour
                let h = max(3, size.height * value)
                let rect = CGRect(x: x * step, y: (size.height - h) / 2, width: min(2.2, step), height: h)
                let ink = active ? Color(hex: 0xBBDAFF) : n < count / 3 ? Color(hex: 0xE4CAB0) : Color(hex: 0x79797E)
                context.fill(Path(roundedRect: rect, cornerRadius: 1.1), with: .color(ink))
            }
        }
    }
}
