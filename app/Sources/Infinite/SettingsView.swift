import AppKit
import AVFoundation
import SwiftUI

@MainActor
final class SettingsController: NSObject, NSWindowDelegate {
    private var window: NSWindow?
    static let defaultSize = CGSize(width: 800, height: 704)
    static let minimumSize = CGSize(width: 416, height: 420)
    private let model: AppModel

    private let drafts = Drafts()

    init(model: AppModel) { self.model = model }

    func close() {
        drafts.clearKeys()
        window?.orderOut(nil)
    }

    func windowWillClose(_ notification: Notification) {
        drafts.clearKeys()
    }

    func windowDidBecomeKey(_ notification: Notification) {
        drafts.checkPermissions(model)
    }

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(origin: .zero, size: Self.defaultSize),
                             styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
            w.delegate = self
            w.minSize = Self.minimumSize
            w.collectionBehavior = [.fullScreenAuxiliary]
            w.title = "Infinite Settings"
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
            w.isMovableByWindowBackground = true
            w.isReleasedWhenClosed = false
            w.appearance = NSAppearance(named: .darkAqua)
            w.backgroundColor = .black
            let host = NSHostingView(rootView: SettingsView(model: model, drafts: drafts))
            host.sizingOptions = []
            w.contentView = host
            window = w
        }
        if let area = NSScreen.workingDisplay?.companionArea, let window, !window.isVisible {
            let size = window.frame.size
            let rect = DisplayLayout.window(in: area, requested: size,
                                            center: area.midX, top: area.midY + size.height / 2)
            window.setFrame(rect, display: true)
        }
        drafts.checkPermissions(model)
        if !model.microphoneGranted || !model.axTrusted { drafts.page = .voice }
        if window?.isMiniaturized == true { window?.deminiaturize(nil) }
        model.send(["type": "accounts"])
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
}

enum SettingsPage: String, CaseIterable {
    case voice = "Voice"
    case accounts = "Accounts"
    case models = "Models"
    case agent = "Agent"

    var symbol: String {
        switch self {
        case .voice: return "waveform"
        case .accounts: return "person.crop.circle"
        case .models: return "square.stack.3d.up"
        case .agent: return "slider.horizontal.3"
        }
    }
}

private enum CompactSettings: EnvironmentKey { static let defaultValue = false }

private extension EnvironmentValues {
    var compactSettings: Bool {
        get { self[CompactSettings.self] }
        set { self[CompactSettings.self] = newValue }
    }
}

@MainActor
@Observable
final class Drafts {
    static let ids = ["anthropic", "chatgpt", "openai", "openrouter", "ollama", "lmstudio", "vllm"]
    var keys: [String: String] = [:]
    var page = SettingsPage.voice
    var keyErrors: [String: String] = [:]

    func clearKeys() {
        keys.removeAll()
        keyErrors.removeAll()
    }

    func checkPermissions(_ model: AppModel) {
        let previous = model.microphoneGranted
        model.refreshPermissions()
        Self.resumeAfterGrant(previous: previous, granted: model.microphoneGranted, voice: .shared)
    }

    static func resumeAfterGrant(previous: Bool, granted: Bool, voice: Voice) {
        guard !previous, granted, !voice.enabled, !voice.active, !voice.preparing, !voice.finishing else { return }
        voice.resume() // Voice checks the existing hands-free opt-in.
    }

    static func budget(_ text: String) -> Double? {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty { return 0 }
        guard trimmed.allSatisfy({ $0.isNumber || $0 == "." }),
              let value = Double(trimmed), value.isFinite, value > 0 else { return nil }
        return value
    }

    func updateBudget(_ text: String, defaults: UserDefaults = .standard) {
        maxCost = text
        if let value = Self.budget(text) { defaults.set(value, forKey: "maxCost") }
    }

    var model: [String: String] = Dictionary(uniqueKeysWithValues: ids.map { ($0, UserDefaults.standard.string(forKey: "model.\($0)") ?? "") })
    var cascade: [String: String] = Dictionary(uniqueKeysWithValues: ids.map { ($0, UserDefaults.standard.string(forKey: "cascade.\($0)") ?? "") })
    var maxCost: String = {
        let v = UserDefaults.standard.double(forKey: "maxCost")
        return v > 0 ? String(v) : ""
    }()
}

struct SettingsView: View {
    @AppStorage("handsOffNavigation") private var handsOffNavigation = false
    @AppStorage("keepPanel") private var keepPanel = false
    @AppStorage("allowCode") private var allowCode = false
    @AppStorage("allowPointer") private var allowPointer = false
    @AppStorage("shareWindow") private var shareWindow = false
    let model: AppModel
    let drafts: Drafts
    var appURL = Bundle.main.bundleURL
    var hostURL = HostProcess.locate()

    static let strongHint: [String: String] = ["anthropic": "claude-sonnet-5-5", "openai": "gpt-6.1-sol",
                                                "chatgpt": "gpt-6.1-sol", "openrouter": "anthropic/claude-sonnet-5.5",
                                                "github": "openai/gpt-5"]

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let ice = Color(hex: 0xA9C7FF)

    var body: some View {
        GeometryReader { bounds in
            let sidebar = bounds.size.width >= 688
            let panelWidth = bounds.size.width - (sidebar ? 184 : 0)
            let compact = panelWidth < 500
            HStack(spacing: 0) {
                if sidebar {
                    navigationRail
                    Rectangle().fill(Theme.hair).frame(width: 1)
                }
                VStack(alignment: .leading, spacing: 0) {
                    if !sidebar {
                        HStack(spacing: 4) { tabs(horizontal: true) }
                            .padding(.horizontal, 12).padding(.top, 36).padding(.bottom, 12)
                            .background(Color(hex: 0x141518))
                        Hairline()
                    }
                    ScrollView {
                        VStack(alignment: .leading, spacing: 20) {
                            Text(drafts.page.rawValue)
                                .font(.system(size: 22, weight: .semibold))
                                .accessibilityAddTraits(.isHeader)
                            switch drafts.page {
                            case .voice: voiceOptions
                            case .accounts: accounts
                            case .models: models
                            case .agent: agentOptions
                            }
                        }
                        .frame(maxWidth: 672, alignment: .leading)
                        .padding(.horizontal, compact ? 16 : 28)
                        .padding(.top, sidebar ? 40 : 20)
                        .padding(.bottom, 24)
                        .frame(maxWidth: .infinity)
                    }
                    .id(drafts.page)
                    .transition(.opacity)
                    .environment(\.compactSettings, compact)
                }
            }
        }
        .ignoresSafeArea()
        .foregroundStyle(Theme.text)
        .background(Color(hex: 0x101114))
        .environment(\.colorScheme, .dark)
        .toggleStyle(SwitchToggleStyle(tint: ice))
        .tint(ice)
        .onChange(of: Voice.shared.armed) { drafts.checkPermissions(model) }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            drafts.checkPermissions(model)
        }
    }

    private var navigationRail: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Astra().frame(width: 40, height: 24)
                Text("Infinite").font(.system(size: 17, weight: .semibold))
            }
            .padding(.top, 40).padding(.horizontal, 8).padding(.bottom, 24)
            VStack(spacing: 4) { tabs(horizontal: false) }
            Spacer(minLength: 20)
            VStack(alignment: .leading, spacing: 8) {
                Text("Hold to speak").font(.system(size: 12)).foregroundStyle(Theme.dim)
                HStack(spacing: 4) {
                    Keycap(text: "⌥")
                    Keycap(text: "Space")
                }
                if !model.version.isEmpty {
                    Text("Infinite \(model.version)").font(.system(size: 11))
                        .foregroundStyle(Theme.faint).padding(.top, 12)
                }
            }.padding(.horizontal, 12).padding(.bottom, 20)
        }
        .padding(.horizontal, 12).frame(width: 184)
        .background(Color(hex: 0x17181B))
    }

    private func tabs(horizontal: Bool) -> some View {
        ForEach(Array(SettingsPage.allCases.enumerated()), id: \.element) { index, page in
            let selected = drafts.page == page
            Button {
                withAnimation(reduceMotion ? nil : Theme.quick) { drafts.page = page }
            } label: {
                HStack(spacing: 8) {
                    if !horizontal {
                        Image(systemName: page.symbol).font(.system(size: 14))
                            .frame(width: 20).accessibilityHidden(true)
                    }
                    Text(page.rawValue).font(.system(size: 13, weight: .medium)).lineLimit(1)
                    if !horizontal {
                        Spacer(minLength: 4)
                        Text("⌘\(index + 1)").font(.system(size: 11)).monospacedDigit()
                            .foregroundStyle(selected ? ice.opacity(0.8) : Theme.faint)
                            .accessibilityHidden(true)
                    }
                }
                .foregroundStyle(selected ? ice : Theme.dim)
                .padding(.horizontal, horizontal ? 4 : 10)
                .frame(maxWidth: .infinity, minHeight: 36)
                .contentShape(Rectangle())
            }
            .buttonStyle(SettingsTabStyle(selected: selected))
            .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
            .accessibilityAddTraits(selected ? .isSelected : [])
            .help("\(page.rawValue)  ⌘\(index + 1)")
        }
    }

    private func endpointHelp(_ endpoint: Voice.Endpoint) -> String {
        switch endpoint {
        case .automatic: return "Pause to send or click the pencil to edit"
        case .pause: return "Send after four seconds of quiet"
        case .explicit: return "Click ↑ or say “send it” separately"
        }
    }

    @ViewBuilder private var voiceOptions: some View {
        SettingsGroup(footer: "Wake detection runs locally and uses no tokens. Anyone nearby can start a request. Web and news searches open in your default browser and send the search terms to Google.") {
            let voice = Voice.shared
            Row(title: "Hey Infinite", detail: voice.active ? "Taking a command" : voice.armed ? "Listening on this Mac" : voice.preparing ? "Starting…" : "Listen for the wake phrase on this Mac") {
                Toggle("Hey Infinite", isOn: Binding(get: { voice.enabled }, set: voice.setEnabled))
                    .labelsHidden().help("Say “Hey Infinite, stop listening” to mute")
            }
            RowDivider()
            Row(title: "Hands-off navigation", detail: "Open supported apps, searches and news without asking. Voice requests still need approval for changes.") {
                Toggle("Hands-off navigation", isOn: $handsOffNavigation)
                    .labelsHidden().disabled(model.isRunning)
                    .help("Turn off to review navigation. Supported background reading can open an HTTPS link you specify.")
                    .onChange(of: handsOffNavigation) { model.sessionActive = false }
            }
            RowDivider()
            Row(title: "Send requests", detail: endpointHelp(voice.endpoint)) {
                Picker("Send requests", selection: Binding(get: { voice.endpoint }, set: { voice.endpoint = $0 })) {
                    ForEach(Voice.Endpoint.allCases, id: \.self) { option in Text(option.rawValue).tag(option) }
                }.labelsHidden().fixedSize().disabled(voice.active)
            }
            RowDivider()
            Row(title: "Recognition", detail: voice.recognition == .dictation ? "Fast on-device English dictation" : "On-device English for longer turns") {
                Picker("Recognition", selection: Binding(get: { voice.recognition }, set: { voice.recognition = $0 })) {
                    ForEach(Voice.Recognition.allCases, id: \.self) { option in Text(option.rawValue).tag(option) }
                }.labelsHidden().fixedSize().disabled(voice.active || voice.preparing)
            }
            if let notice = voice.notice {
                Text(notice).foregroundStyle(Theme.warn).padding(12)
            }
        }
        SettingsGroup(title: "Mac permissions") {
            PermissionRow(icon: "mic", title: "Microphone", detail: "Voice commands and hands-free listening", granted: model.microphoneGranted) {
                Task {
                    if !(await AVCaptureDevice.requestAccess(for: .audio)) { Permissions.open("Privacy_Microphone") }
                    drafts.checkPermissions(model)
                }
            }
            RowDivider()
            PermissionRow(icon: "accessibility", title: "Accessibility", detail: "Control apps and minimize individual windows", granted: model.axTrusted) {
                model.axBannerDismissed = false
                Permissions.requestAccessibility()
            }
            RowDivider()
            PermissionRow(icon: "display", title: "Screen Recording", detail: "Optional for reading text from images", granted: model.screenTrusted) {
                Permissions.requestScreen()
            }
            RowDivider()
            Row(icon: "app", title: "Running copy", detail: (appURL.path as NSString).abbreviatingWithTildeInPath) {
                Button("Show in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([appURL])
                }.buttonStyle(GlassButtonStyle())
            }
        }
    }

    @ViewBuilder private var accounts: some View {
        SettingsGroup(footer: "ChatGPT uses your plan limits. OpenRouter spends credits. Connections stay on this Mac.") {
            if let selected = model.selectedProvider {
                Row(title: "Current provider", detail: selected.id == "demo" ? "Demo runs a scripted task" : "For requests that need a model") {
                    Picker("Current provider", selection: Binding(get: { selected.id }, set: { model.provider = $0 })) {
                        ForEach(model.providers.filter { $0.ready || $0.id == selected.id }) { provider in
                            Text(provider.label).tag(provider.id).disabled(!provider.ready)
                        }
                    }
                    .disabled(model.isRunning || model.loginPending != nil)
                    .labelsHidden().frame(maxWidth: 180, alignment: .trailing)
                }
                RowDivider()
            }
            ForEach(Array(model.accounts.enumerated()), id: \.element.id) { i, a in
                if i > 0 { RowDivider() }
                AccountRow(account: a, model: model)
            }
            if !model.accountError.isEmpty {
                Text(model.accountError).foregroundStyle(Theme.err).textSelection(.enabled).padding(12)
            }
            if !model.modelChoices.isEmpty {
                RowDivider()
                chatGPTModel
            }
            if model.accounts.isEmpty && model.accountError.isEmpty {
                Row(title: "Loading…", detail: nil) { Spinner(size: 12) }
            }
        }

        SettingsGroup(title: "API keys", footer: "Keys come from your shell or login Keychain. Claude requires an Anthropic API key.") {
            ForEach(Array(Keychain.providers.enumerated()), id: \.element) { i, id in
                if i > 0 { RowDivider() }
                KeyRow(id: id, model: model, drafts: drafts)
            }
        }
    }

    private var chatGPTModel: some View {
        Row(title: "ChatGPT model", detail: "Available on this account") {
            Menu(drafts.model["chatgpt"].flatMap { model.modelChoices[$0] } ?? "Automatic") {
                ForEach(["auto"] + model.modelChoices.keys.filter { $0 != "auto" }.sorted(), id: \.self) { id in
                    Button(model.modelChoices[id] ?? "Automatic") {
                        drafts.model["chatgpt"] = id
                        UserDefaults.standard.set(id, forKey: "model.chatgpt")
                        model.sessionActive = false
                        model.send(["type": "providers"])
                    }
                }
            }.frame(maxWidth: 180, alignment: .trailing).disabled(model.isRunning)
        }
    }

    @ViewBuilder private var models: some View {
        if !model.modelChoices.isEmpty {
            SettingsGroup { chatGPTModel }
        }
        SettingsGroup(title: "Provider defaults", footer: "Leave a field blank for the default. After two stalled steps, Infinite can switch to the fallback model and keep the conversation.") {
            let providers = model.providers.filter { !["demo", "native", "chatgpt"].contains($0.id) }
            ModelHeadings()
            ForEach(Array(providers.enumerated()), id: \.element.id) { i, p in
                if i > 0 { RowDivider() }
                ModelRow(p: p, drafts: drafts, model: model)
            }
            .disabled(model.isRunning)
        }
    }

    @ViewBuilder private var agentOptions: some View {
        SettingsGroup {
            Row(title: "Keep panel open", detail: "Show the composer while working") {
                Toggle("Keep panel open", isOn: $keepPanel).labelsHidden()
            }
            RowDivider()
            Row(title: "Share active window", detail: "Include app context with typed requests") {
                Toggle("Share active window", isOn: $shareWindow).labelsHidden()
            }
            RowDivider()
            Row(title: "Reviewed pointer fallback", detail: "After a failed Accessibility search. Always asks before capture and click.") {
                Toggle("Reviewed pointer fallback", isOn: $allowPointer).labelsHidden().disabled(model.isRunning)
                    .onChange(of: allowPointer) { model.sessionActive = false }
            }
            RowDivider()
            Row(title: "Allow code execution", detail: "Shell and scripts can bypass desktop controls. Only for trusted tasks.") {
                Toggle("Allow code execution", isOn: $allowCode).labelsHidden().disabled(model.isRunning)
                    .onChange(of: allowCode) { model.sessionActive = false }
            }
            RowDivider()
            Row(title: "Typed requests", detail: "Auto uses your hands-off setting. Confirm asks first.") {
                Picker("Mode", selection: Binding(get: { model.mode }, set: { model.mode = $0 })) {
                    Text("Auto").tag("auto")
                    Text("Confirm").tag("confirm")
                }.pickerStyle(.segmented).labelsHidden().frame(width: 152).disabled(model.isRunning)
            }
        }
        SettingsGroup(title: "Workspace", footer: "~/.infinite/policy.toml adds command rules, off-limits apps and per-run limits.") {
            Row(title: "API budget per run", detail: "Estimated in USD, excluding ChatGPT plans") {
                HStack(spacing: 4) {
                    Text("$").foregroundStyle(Theme.faint)
                    Field(text: Binding(get: { drafts.maxCost }, set: { drafts.updateBudget($0) }),
                          prompt: "No limit").frame(width: 96)
                        .accessibilityLabel("API budget in US dollars")
                }
            }
            if Drafts.budget(drafts.maxCost) == nil {
                Text("Enter a positive amount or clear the field. The last valid limit still applies.")
                    .font(.system(size: 12)).foregroundStyle(Theme.warn).padding(.bottom, 8)
            }
            RowDivider()
            Row(title: "Working folder", detail: (model.workdir as NSString).abbreviatingWithTildeInPath) {
                Button("Choose…") { chooseFolder() }.buttonStyle(GlassButtonStyle()).disabled(model.isRunning)
            }
            RowDivider()
            Row(title: "Shortcut", detail: nil) {
                HStack(spacing: 6) {
                    Keycap(text: "⌥ Space")
                    Text("tap to open · hold to talk").font(.system(size: 11.5)).foregroundStyle(Theme.faint)
                }
            }
        }

        Text(hostURL?.path.replacingOccurrences(of: NSHomeDirectory(), with: "~") ?? "backend not found")
            .font(Theme.mono(10.5)).foregroundStyle(Theme.ghost).lineLimit(1).truncationMode(.middle)
            .padding(.bottom, 20)
    }

    private func chooseFolder() {
        let p = NSOpenPanel()
        p.canChooseDirectories = true
        p.canChooseFiles = false
        p.directoryURL = URL(fileURLWithPath: model.workdir)
        if p.runModal() == .OK, let url = p.url, url.path != model.workdir {
            model.workdir = url.path
            model.sessionActive = false
        }
    }
}

// MARK: - Building blocks

private struct SettingsTabStyle: ButtonStyle {
    let selected: Bool
    private let hover = State(initialValue: false)

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(selected ? Color(hex: 0xA9C7FF, 0.14) : hover.wrappedValue ? Theme.cardHi : .clear))
            .opacity(configuration.isPressed ? 0.75 : 1)
            .onHover { hover.wrappedValue = $0 }
    }
}

private struct SettingsGroup<Content: View>: View {
    var title = ""
    var footer: String? = nil
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty {
                Text(title).font(.system(size: 14, weight: .medium)).accessibilityAddTraits(.isHeader)
            }
            VStack(alignment: .leading, spacing: 0) { content() }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 16).padding(.vertical, 4)
                .background(Color(hex: 0x1D1E22), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            if let footer {
                Text(footer).font(.system(size: 12.5)).foregroundStyle(Theme.dim).fixedSize(horizontal: false, vertical: true)
                    .lineSpacing(2)
            }
        }
    }
}

private struct RowDivider: View {
    var body: some View { Hairline() }
}

private struct Row<Trailing: View>: View {
    var icon: String? = nil
    let title: String
    let detail: String?
    @ViewBuilder var trailing: () -> Trailing
    var body: some View {
        HStack(spacing: 12) {
            if let icon {
                Image(systemName: icon).font(.system(size: 15))
                    .foregroundStyle(Theme.dim).frame(width: 20).accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.text)
                if let detail, !detail.isEmpty {
                    Text(detail).font(.system(size: 12.5)).foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                }
            }
            Spacer(minLength: 0)
            trailing()
        }
        .padding(.vertical, 10)
    }
}

struct Field: View {
    @Binding var text: String
    var prompt: String
    var secure = false
    private let focus = FocusState<Bool>()

    var body: some View {
        Group {
            if secure {
                SecureField("", text: $text, prompt: Text(prompt).foregroundStyle(Theme.ghost))
            } else {
                TextField("", text: $text, prompt: Text(prompt).foregroundStyle(Theme.ghost))
            }
        }
        .textFieldStyle(.plain)
        .font(.system(size: 12.5))
        .foregroundStyle(Theme.text)
        .focused(focus.projectedValue)
        .padding(.horizontal, 9).padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(Color.white.opacity(0.045)))
        .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous)
            .stroke(focus.wrappedValue ? Color.white.opacity(0.35) : Theme.hair, lineWidth: 0.8))
        .animation(Theme.quick, value: focus.wrappedValue)
    }
}

// MARK: - Rows

private struct AccountRow: View {
    @Environment(\.compactSettings) private var compact
    let account: AccountInfo
    let model: AppModel

    var body: some View {
        let pending = model.loginPending == account.label
        let layout = compact ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
                             : AnyLayout(HStackLayout(spacing: 12))
        layout {
            HStack(spacing: 12) {
                Image(systemName: icon).font(.system(size: 15)).frame(width: 20).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 6) {
                        Text(account.label).font(.system(size: 13, weight: .medium))
                        if account.kind == "subscription" {
                            Text("Subscription").font(.system(size: 11)).foregroundStyle(Theme.dim)
                        }
                    }
                    if account.connected {
                        Text(account.who.isEmpty ? "Connected" : "Connected as \(account.who)")
                            .font(.system(size: 12)).foregroundStyle(Theme.dim)
                            .lineLimit(2).truncationMode(.middle)
                    } else {
                        Text(account.detail.prefix(1).uppercased() + account.detail.dropFirst())
                            .font(.system(size: 12)).foregroundStyle(Theme.dim)
                    }
                }
            }
            if !compact { Spacer(minLength: 0) }
            if pending {
                HStack(spacing: 7) {
                    Spinner(size: 11)
                    Text("Waiting for browser").font(.system(size: 11.5)).foregroundStyle(Theme.dim)
                }
                .transition(.opacity)
            } else if account.connected {
                Button("Disconnect") { model.disconnect(account.id) }.buttonStyle(GlassButtonStyle()).transition(.opacity)
            } else {
                if account.id == "chatgpt" {
                    Button("Different account") { model.connect(account.id, new: true) }.buttonStyle(GlassButtonStyle())
                }
                Button("Connect") { model.connect(account.id) }.buttonStyle(GlassButtonStyle(prominent: true)).transition(.opacity)
            }
        }
        .padding(.vertical, 10)
        .disabled(model.isRunning || model.loginPending != nil)
        .animation(Theme.snappy, value: pending)
        .animation(Theme.snappy, value: account.connected)
    }

    private var icon: String {
        switch account.id {
        case "chatgpt": return "bubble.left"
        case "github": return "chevron.left.forwardslash.chevron.right"
        default: return "point.3.connected.trianglepath.dotted"
        }
    }
}

private struct KeyRow: View {
    let id: String
    let model: AppModel
    let drafts: Drafts
    @Environment(\.compactSettings) private var compact

    var body: some View {
        let p = model.providers.first { $0.id == id }
        let has = model.keyed.contains(id)
        let name = p?.label ?? id.capitalized
        let draft = (drafts.keys[id] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let layout = compact ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
                             : AnyLayout(HStackLayout(spacing: 12))
        layout {
            VStack(alignment: .leading, spacing: 2) {
                Text(name).font(.system(size: 13, weight: .medium))
                if has || p?.ready == true {
                    Text(has ? "Stored in Keychain" : "From your shell")
                        .font(.system(size: 12)).foregroundStyle(Theme.dim)
                }
            }.frame(width: compact ? nil : 120, alignment: .leading)
                .help(p?.keyEnv ?? name)
            HStack(spacing: 8) {
                Field(text: Binding(get: { drafts.keys[id] ?? "" }, set: {
                    drafts.keys[id] = $0
                    drafts.keyErrors[id] = nil
                }), prompt: has ? "••••••••••••" : "Paste key", secure: true)
                .accessibilityLabel("\(name) API key")
                .onSubmit { if !draft.isEmpty { save(draft) } }
                if !(drafts.keys[id] ?? "").isEmpty {
                    Button("Save") { save(draft) }
                        .buttonStyle(GlassButtonStyle(prominent: true)).disabled(draft.isEmpty)
                        .accessibilityLabel("Save \(name) key")
                } else if has {
                    Button("Remove") { save(nil) }.buttonStyle(GlassButtonStyle())
                        .accessibilityLabel("Remove \(name) key")
                }
            }
        }
        .padding(.vertical, 10)
        .disabled(model.isRunning)
        if let error = drafts.keyErrors[id] {
            Text(error).font(.system(size: 12)).foregroundStyle(Theme.err).padding(.bottom, 8)
        }
    }

    private func save(_ value: String?) {
        guard !model.isRunning else { return }
        if Keychain.set(id, value) {
            drafts.keys[id] = nil
            drafts.keyErrors[id] = nil
            model.sessionActive = false
            model.keysChanged()
        } else {
            drafts.keyErrors[id] = value == nil ? "Keychain could not remove the key." : "Keychain could not save the key. Try again."
        }
    }
}

private struct ModelHeadings: View {
    @Environment(\.compactSettings) private var compact

    var body: some View {
        if !compact {
            HStack(spacing: 12) {
                Text("Provider").frame(width: 104, alignment: .leading)
                Text("Model").frame(maxWidth: .infinity, alignment: .leading)
                Text("Fallback model").frame(maxWidth: .infinity, alignment: .leading)
            }
            .font(.system(size: 12)).foregroundStyle(Theme.dim)
            .padding(.vertical, 8)
            RowDivider()
        }
    }
}

private struct ModelRow: View {
    let p: ProviderInfo
    let drafts: Drafts
    let model: AppModel
    @Environment(\.compactSettings) private var compact

    var body: some View {
        let layout = compact ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
                             : AnyLayout(HStackLayout(spacing: 12))
        layout {
            Text(p.label).font(.system(size: 13, weight: .medium))
                .foregroundStyle(p.ready ? Theme.text : Theme.dim)
                .frame(width: compact ? nil : 104, alignment: .leading)
            modelField("Model", prompt: p.model, cascade: false)
            modelField("Fallback model", prompt: SettingsView.strongHint[p.id] ?? "Optional", cascade: true)
        }
        .padding(.vertical, 8)
    }

    private func modelField(_ label: String, prompt: String, cascade: Bool) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            if compact { Text(label).font(.system(size: 12)).foregroundStyle(Theme.dim) }
            Field(text: Binding(get: { (cascade ? drafts.cascade[p.id] : drafts.model[p.id]) ?? "" }, set: { value in
                if cascade { drafts.cascade[p.id] = value }
                else { drafts.model[p.id] = value }
                let key = (cascade ? "cascade." : "model.") + p.id
                UserDefaults.standard.set(value.trimmingCharacters(in: .whitespaces), forKey: key)
                if model.provider == p.id { model.sessionActive = false }
            }), prompt: prompt)
            .accessibilityLabel("\(p.label) \(label)")
        }
    }
}

private struct PermissionRow: View {
    let icon: String
    let title: String
    let detail: String
    let granted: Bool
    let action: () -> Void

    var body: some View {
        Row(icon: icon, title: title, detail: detail) {
            if granted {
                HStack(spacing: 5) {
                    Image(systemName: "checkmark").font(.system(size: 9.5, weight: .bold))
                    Text("Granted")
                }
                .font(.system(size: 12, weight: .medium)).foregroundStyle(Color(hex: 0x89D7B1))
            } else {
                Button("Grant…", action: action).buttonStyle(GlassButtonStyle(prominent: true))
                    .accessibilityLabel("Grant \(title) access")
            }
        }
    }
}
