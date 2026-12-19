import AppKit
import AVFoundation
import SwiftUI

@MainActor
final class SettingsController: NSObject, NSWindowDelegate {
    private var window: NSWindow?
    static let defaultSize = CGSize(width: 870, height: 734)
    static let minimumSize = CGSize(width: 416, height: 420)
    private let model: AppModel

    private let drafts = Drafts()

    init(model: AppModel) { self.model = model }

    func close() {
        if Voice.shared.checkingMic { Voice.shared.cancel() }
        drafts.clearKeys()
        window?.orderOut(nil)
    }

    func windowWillClose(_ notification: Notification) {
        if Voice.shared.checkingMic { Voice.shared.cancel() }
        drafts.clearKeys()
    }

    func windowWillMiniaturize(_ notification: Notification) {
        if Voice.shared.checkingMic { Voice.shared.cancel() }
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
    @AppStorage("parallelVoice") private var parallelVoice = false
    @AppStorage("keepPanel") private var keepPanel = false
    @AppStorage("allowCode") private var allowCode = false
    @AppStorage("allowPointer") private var allowPointer = false
    @AppStorage("shareWindow") private var shareWindow = false
    let model: AppModel
    let drafts: Drafts
    var voice = Voice.shared
    var appURL = Bundle.main.bundleURL
    var buildNumber = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String
    var hostURL = HostProcess.locate()

    static let strongHint: [String: String] = ["anthropic": "claude-sonnet-5-5", "openai": "gpt-6.1-sol",
                                                "chatgpt": "gpt-6.1-sol", "openrouter": "anthropic/claude-sonnet-5.5",
                                                "github": "openai/gpt-5"]

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @AppStorage("hideSettingsSidebar") private var hideSidebar = false

    var body: some View {
        GeometryReader { bounds in
            let wide = bounds.size.width >= 748
            let sidebar = wide && !hideSidebar
            let compact = bounds.size.width - (sidebar ? 249 : 0) < 516
            HStack(spacing: 0) {
                if sidebar {
                    SettingsRail(model: model, drafts: drafts, voice: voice, closeRail: { hideSidebar = true },
                                 short: bounds.size.height < 650) { tabs(horizontal: false) }
                    Rectangle().fill(Theme.hair).frame(width: 1)
                }
                VStack(alignment: .leading, spacing: 0) {
                    if !sidebar {
                        HStack(spacing: 4) {
                            if wide {
                                Button { hideSidebar = false } label: {
                                    Image(systemName: "sidebar.left").frame(width: 34, height: 34)
                                }.buttonStyle(SettingsButtonStyle()).accessibilityLabel("Show sidebar")
                            }
                            tabs(horizontal: true)
                            Button(action: model.onNewInfinite) {
                                Image(systemName: "plus").frame(width: 32, height: 32)
                            }
                            .buttonStyle(SettingsButtonStyle(primary: true))
                            .disabled(voice.active || voice.checkingMic)
                            .keyboardShortcut("n", modifiers: .command).accessibilityLabel("New Infinite")
                        }
                        .padding(.horizontal, 14).padding(.top, 36).padding(.bottom, 12)
                        .background(Color(hex: 0x1D1D1F))
                        Hairline()
                    }
                    ScrollView {
                        VStack(alignment: .leading, spacing: 24) {
                            heading
                            switch drafts.page {
                            case .voice:
                                if !sidebar { MicCheckView(compact: false, voice: voice) }
                                voiceOptions
                            case .accounts: accounts
                            case .models: models
                            case .agent: agentOptions
                            }
                        }
                        .frame(maxWidth: 680, alignment: .leading)
                        .padding(.horizontal, compact ? 18 : 34)
                        .padding(.top, sidebar ? 38 : 20)
                        .padding(.bottom, 28)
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
        .background(Color(hex: 0x161618))
        .environment(\.colorScheme, .dark)
        .toggleStyle(PreferenceSwitch())
        .tint(Color(hex: 0xD3D2D7))
        .onChange(of: voice.armed) { drafts.checkPermissions(model) }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            drafts.checkPermissions(model)
        }
    }

    private var heading: some View {
        HStack(alignment: .center) {
            Text(drafts.page.rawValue).font(.system(size: 25, weight: .semibold))
                .tracking(-0.6).accessibilityAddTraits(.isHeader)
            Spacer()
            if drafts.page == .voice {
                let status = voice.preparing ? "Starting…" : voice.checkingMic ? "Checking mic"
                    : voice.active ? "Listening" : voice.armed ? "Listening locally" : "Wake phrase off"
                HStack(spacing: 7) {
                    Circle().fill(voice.armed || voice.active ? Color(hex: 0xA0CAAC) : Theme.faint)
                        .frame(width: 6, height: 6)
                    Text(status).font(.system(size: 12)).foregroundStyle(Theme.dim)
                }
            } else if drafts.page == .agent && !model.version.isEmpty {
                Text("Infinite \(model.version)").font(Theme.mono(11)).foregroundStyle(Theme.faint)
            }
        }
    }

    private func tabs(horizontal: Bool) -> some View {
        ForEach(Array(SettingsPage.allCases.enumerated()), id: \.element) { index, page in
            let selected = drafts.page == page
            Button {
                withAnimation(reduceMotion ? nil : Theme.quick) { drafts.page = page }
            } label: {
                HStack(spacing: 10) {
                    if !horizontal {
                        Image(systemName: page.symbol).font(.system(size: 15))
                            .frame(width: 18).foregroundStyle(selected ? Theme.text : Theme.dim)
                            .accessibilityHidden(true)
                    }
                    Text(page.rawValue).font(.system(size: horizontal ? 13 : 14, weight: .regular))
                        .lineLimit(1)
                    if !horizontal {
                        Spacer(minLength: 4)
                        Text("⌘ \(index + 1)").font(Theme.mono(11.5))
                            .foregroundStyle(selected ? Theme.dim : Theme.faint).accessibilityHidden(true)
                    }
                }
                .padding(.horizontal, horizontal ? 2 : 11)
                .frame(maxWidth: .infinity, minHeight: horizontal ? 34 : 37)
                .contentShape(Rectangle())
            }
            .buttonStyle(SettingsButtonStyle(selected: selected))
            .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
            .accessibilityAddTraits(selected ? .isSelected : [])
            .help("\(page.rawValue)  ⌘\(index + 1)")
        }
    }

    private func endpointHelp(_ endpoint: Voice.Endpoint) -> String {
        switch endpoint {
        case .automatic: return "Send when you pause"
        case .pause: return "Send after four seconds of quiet"
        case .explicit: return "Click ↑ or say “send it” separately"
        }
    }

    @ViewBuilder private var voiceOptions: some View {
        SettingsGroup(title: "Voice control", footer: "Anyone nearby can wake Infinite. Changes still need review. Web and news searches send your terms to Google.") {
            Row(title: "Hey Infinite", detail: "Start a request with your voice") {
                Toggle("Hey Infinite", isOn: Binding(get: { voice.enabled }, set: voice.setEnabled))
                    .labelsHidden().disabled(voice.checkingMic).help("Say “Hey Infinite, stop listening” to mute")
            }
            RowDivider()
            Row(title: "Hands-off navigation", detail: "Open supported apps and searches without asking") {
                Toggle("Hands-off navigation", isOn: $handsOffNavigation)
                    .labelsHidden().disabled(model.isRunning)
                    .help("Turn off to review navigation. Supported background reading can open an HTTPS link you specify.")
            }
            RowDivider()
            Row(title: "Send requests", detail: endpointHelp(voice.endpoint)) {
                SettingsMenu(title: "Send requests", selected: voice.endpoint,
                             values: Voice.Endpoint.allCases, label: \.rawValue) {
                    voice.endpoint = $0
                }.disabled(voice.active)
            }
            RowDivider()
            Row(title: "Recognition", detail: voice.recognition == .dictation ? "Short English requests" : "Longer English requests") {
                SettingsMenu(title: "Recognition", selected: voice.recognition,
                             values: Voice.Recognition.allCases, label: \.rawValue) {
                    voice.recognition = $0
                }.disabled(voice.active || voice.preparing)
            }
            if let notice = voice.notice {
                Text(notice).foregroundStyle(Theme.warn).padding(12)
            }
        }
        SettingsGroup(title: "Mac permissions") {
            PermissionRow(icon: "mic", title: "Microphone", detail: "Hear requests and the wake phrase", granted: model.microphoneGranted) {
                Task {
                    if !(await AVCaptureDevice.requestAccess(for: .audio)) { Permissions.open("Privacy_Microphone") }
                    drafts.checkPermissions(model)
                }
            }
            RowDivider()
            PermissionRow(icon: "accessibility", title: "Accessibility", detail: "Control apps and tuck windows away", granted: model.axTrusted) {
                model.axBannerDismissed = false
                Permissions.requestAccessibility()
            }
            RowDivider()
            PermissionRow(icon: "display", title: "Screen Recording", detail: "Optional for reading images", granted: model.screenTrusted, optional: true) {
                Permissions.requestScreen()
            }
            RowDivider()
            Row(icon: "folder", title: buildNumber.map { "App location · Build \($0)" } ?? "App location",
                detail: (appURL.path as NSString).abbreviatingWithTildeInPath) {
                Button("Show in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([appURL])
                }.buttonStyle(GlassButtonStyle())
            }
        }
    }

    @ViewBuilder private var accounts: some View {
        SettingsGroup(title: "Connections", footer: "ChatGPT uses your subscription. OpenRouter spends account credits.") {
            if let selected = model.selectedProvider {
                Row(title: "Current provider", detail: selected.id == "demo" ? "Demo runs a scripted task" : "For tasks that need a model") {
                    let providers = model.providers.filter { $0.ready || $0.id == selected.id }
                    SettingsMenu(title: "Current provider", selected: selected.id,
                                 values: providers.map(\.id),
                                 label: { id in providers.first(where: { $0.id == id })?.label ?? id },
                                 unavailable: Set(providers.filter { !$0.ready }.map(\.id))) {
                        model.provider = $0
                    }.disabled(model.isRunning || model.loginPending != nil)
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
            let choices = model.modelChoices
            let current = (drafts.model["chatgpt"] ?? "").trimmingCharacters(in: .whitespaces)
            SettingsMenu(title: "ChatGPT model", selected: choices[current] == nil ? "auto" : current,
                         values: ["auto"] + choices.keys.filter { $0 != "auto" }.sorted(),
                         label: { choices[$0] ?? "Automatic" }) { id in
                drafts.model["chatgpt"] = id
                UserDefaults.standard.set(id, forKey: "model.chatgpt")
                model.sessionActive = false
                model.send(["type": "providers"])
            }.disabled(model.isRunning)
        }
    }

    @ViewBuilder private var models: some View {
        if !model.modelChoices.isEmpty {
            SettingsGroup { chatGPTModel }
        }
        SettingsGroup(title: "Provider defaults", footer: "Leave a field blank to use the default. After two stalled steps, a fallback model can take over the same conversation.") {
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
        SettingsGroup(title: "Behavior") {
            Row(title: "Parallel voice requests", detail: "Start a new Infinite for independent searches and launches when busy") {
                Toggle("Parallel voice requests", isOn: $parallelVoice).labelsHidden()
                    .help("Up to three running tasks. New tasks have their own context and can use your plan.")
            }
            RowDivider()
            Row(title: "Keep panel open", detail: "Show the composer while working") {
                Toggle("Keep panel open", isOn: $keepPanel).labelsHidden()
            }
            RowDivider()
            Row(title: "Share active window", detail: "Include app context with typed requests") {
                Toggle("Share active window", isOn: $shareWindow).labelsHidden()
            }
            RowDivider()
            Row(title: "Pointer as a last resort", detail: "Ask to use the pointer if Accessibility can’t find a target.") {
                Toggle("Pointer as a last resort", isOn: $allowPointer).labelsHidden().disabled(model.isRunning)
                    .onChange(of: allowPointer) { model.sessionActive = false }
            }
            RowDivider()
            Row(title: "Allow code execution", detail: "Scripts can bypass desktop controls. Use for trusted tasks only.") {
                Toggle("Allow code execution", isOn: $allowCode).labelsHidden().disabled(model.isRunning)
                    .onChange(of: allowCode) { model.sessionActive = false }
            }
            RowDivider()
            Row(title: "Typed requests", detail: model.mode == "auto" ? "Use your hands-off navigation setting" : "Ask before navigating") {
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
        }

        Text(hostURL?.path.replacingOccurrences(of: NSHomeDirectory(), with: "~") ?? "backend not found")
            .font(Theme.mono(10.5)).foregroundStyle(Theme.ghost).lineLimit(1).truncationMode(.middle)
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

/// Let AppKit own one checked menu. Nesting a SwiftUI picker in a menu
/// produces a redundant submenu on some macOS versions.
private struct SettingsMenu<Value: Hashable>: View {
    let title: String
    let selected: Value
    let values: [Value]
    let label: (Value) -> String
    var unavailable: Set<Value> = []
    let select: (Value) -> Void
    @Environment(\.compactSettings) private var compact

    var body: some View {
        PreferencePopUp(menu: self)
            .padding(.horizontal, 7).frame(width: compact ? 148 : 164, height: 29)
            .background(Color(hex: 0x272729), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(Theme.hair, lineWidth: 0.8)
                .allowsHitTesting(false))
    }
}

private struct PreferencePopUp<Value: Hashable>: NSViewRepresentable {
    let menu: SettingsMenu<Value>

    final class Coordinator: NSObject {
        var menu: SettingsMenu<Value>
        init(_ menu: SettingsMenu<Value>) { self.menu = menu }

        @MainActor @objc func choose(_ control: NSPopUpButton) {
            let index = control.indexOfSelectedItem
            guard menu.values.indices.contains(index) else { return }
            let choice = menu.values[index]
            if choice != menu.selected && !menu.unavailable.contains(choice) { menu.select(choice) }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(menu) }

    func makeNSView(context: Context) -> NSPopUpButton {
        let control = NSPopUpButton(frame: .zero, pullsDown: false)
        control.isBordered = false
        control.font = .systemFont(ofSize: 12.5)
        control.lineBreakMode = .byTruncatingMiddle
        control.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        control.autoenablesItems = false
        control.target = context.coordinator
        control.action = #selector(Coordinator.choose(_:))
        return control
    }

    func updateNSView(_ control: NSPopUpButton, context: Context) {
        context.coordinator.menu = menu
        let titles = menu.values.map(menu.label)
        if titles != control.itemTitles {
            control.removeAllItems()
            for title in titles {
                control.menu?.addItem(withTitle: title, action: nil, keyEquivalent: "")
            }
        }
        for (index, value) in menu.values.enumerated() {
            control.item(at: index)?.isEnabled = !menu.unavailable.contains(value)
        }
        control.selectItem(at: menu.values.firstIndex(of: menu.selected) ?? -1)
        control.setAccessibilityLabel(menu.title)
        control.toolTip = menu.label(menu.selected)
        control.isEnabled = context.environment.isEnabled
    }
}

private struct SettingsGroup<Content: View>: View {
    var title = ""
    var footer: String? = nil
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty {
                SettingsSectionLabel(text: title)
            }
            VStack(alignment: .leading, spacing: 0) { content() }
                .frame(maxWidth: .infinity, alignment: .leading)
            if let footer {
                Text(footer).font(.system(size: 12)).foregroundStyle(Color(hex: 0xA4A4AB)).fixedSize(horizontal: false, vertical: true)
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
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.system(size: 14, weight: .regular)).foregroundStyle(Theme.text)
                if let detail, !detail.isEmpty {
                    Text(detail).font(.system(size: 12.5)).foregroundStyle(Color(hex: 0xAAA9AF))
                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                }
            }
            Spacer(minLength: 0)
            trailing()
        }
        .padding(.vertical, 12)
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
                        Text(account.label).font(.system(size: 14))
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
        .padding(.vertical, 12)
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
                Text(name).font(.system(size: 14))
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
        .padding(.vertical, 12)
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
            Text(p.label).font(.system(size: 13.5))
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
    var optional = false
    let action: () -> Void

    var body: some View {
        Row(icon: icon, title: title, detail: detail) {
            if granted {
                HStack(spacing: 5) {
                    Image(systemName: "checkmark").font(.system(size: 9.5, weight: .bold))
                    Text("Granted")
                }
                .font(.system(size: 12, weight: .medium)).foregroundStyle(Color(hex: 0xA0CAAC))
            } else {
                Button("Grant…", action: action).buttonStyle(GlassButtonStyle(prominent: !optional))
                    .accessibilityLabel("Grant \(title) access")
            }
        }
    }
}
