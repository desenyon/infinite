import AppKit
import AVFoundation
import SwiftUI

@MainActor
final class SettingsController {
    private var window: NSWindow?
    private let model: AppModel

    init(model: AppModel) { self.model = model }

    func close() { window?.orderOut(nil) }

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 620, height: 700),
                             styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: false)
            w.title = "Infinite Settings"
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
            w.isMovableByWindowBackground = true
            w.isReleasedWhenClosed = false
            w.appearance = NSAppearance(named: .darkAqua)
            w.backgroundColor = .black
            let host = NSHostingView(rootView: SettingsView(model: model, drafts: Drafts()))
            host.sizingOptions = []
            w.contentView = host
            window = w
        }
        if let area = NSScreen.workingDisplay?.companionArea, let window, !window.isVisible {
            let rect = DisplayLayout.window(in: area, requested: CGSize(width: 620, height: 700),
                                            center: area.midX, top: area.midY + 350)
            window.setFrame(rect, display: true)
        }
        model.refreshPermissions()
        model.send(["type": "accounts"])
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
}

@MainActor
@Observable
final class Drafts {
    static let ids = ["anthropic", "chatgpt", "openai", "openrouter", "ollama", "lmstudio", "vllm"]
    var keys: [String: String] = [:]
    var saved: [String: Bool] = [:]
    var model: [String: String] = Dictionary(uniqueKeysWithValues: ids.map { ($0, UserDefaults.standard.string(forKey: "model.\($0)") ?? "") })
    var cascade: [String: String] = Dictionary(uniqueKeysWithValues: ids.map { ($0, UserDefaults.standard.string(forKey: "cascade.\($0)") ?? "") })
    var maxCost: String = {
        let v = UserDefaults.standard.double(forKey: "maxCost")
        return v > 0 ? String(format: "%.2f", v) : ""
    }()
}

struct SettingsView: View {
    @AppStorage("keepPanel") private var keepPanel = false
    @AppStorage("allowCode") private var allowCode = false
    @AppStorage("allowPointer") private var allowPointer = false
    @AppStorage("shareWindow") private var shareWindow = false
    let model: AppModel
    let drafts: Drafts

    static let strongHint: [String: String] = ["anthropic": "claude-sonnet-5-5", "openai": "gpt-6.1-sol",
                                                "chatgpt": "gpt-6.1-sol", "openrouter": "anthropic/claude-sonnet-5.5",
                                                "github": "openai/gpt-5"]

    var body: some View {
        ScrollView(.vertical, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 28) {
                HStack(spacing: 12) {
                    Astra().frame(width: 38, height: 24)
                    VStack(alignment: .leading, spacing: 1) {
                        Text("Settings").font(.system(size: 20, weight: .semibold)).foregroundStyle(Theme.text)
                        Text("Infinite \(model.version)").font(.system(size: 11.5)).foregroundStyle(Theme.faint)
                    }
                }
                .padding(.top, 8)

                Group_(title: "Voice", footer: "With Hey Infinite on, this Mac listens continuously for English commands. Anyone nearby can trigger a task. Listening uses no plan tokens. Automatic sends a request after a natural pause and waits longer for unfinished phrases. Click the pencil to edit first. Local controls like “stop listening” work immediately.") {
                    let voice = Voice.shared
                    Row(title: "Hey Infinite", detail: voice.armed ? "Listening on this Mac" : voice.preparing ? "Starting…" : "Hold ⌥ Space to talk anytime") {
                        Toggle("Hey Infinite", isOn: Binding(get: { voice.enabled }, set: voice.setEnabled))
                            .toggleStyle(.switch).labelsHidden()
                    }
                    RowDivider()
                    Row(title: "Send requests", detail: "Automatic adapts to speech and pauses") {
                        Picker("Send requests", selection: Binding(get: { voice.endpoint }, set: { voice.endpoint = $0 })) {
                            ForEach(Voice.Endpoint.allCases, id: \.self) { option in Text(option.rawValue).tag(option) }
                        }.labelsHidden().frame(width: 171).disabled(voice.active)
                    }
                    RowDivider()
                    Row(title: "Recognition", detail: "Use installed English models on this Mac") {
                        Picker("Recognition", selection: Binding(get: { voice.recognition }, set: { voice.recognition = $0 })) {
                            ForEach(Voice.Recognition.allCases, id: \.self) { option in Text(option.rawValue).tag(option) }
                        }.labelsHidden().frame(width: 171).disabled(voice.active || voice.preparing)
                    }
                    if let notice = voice.notice {
                        Text(notice).foregroundStyle(Theme.warn).padding(12)
                    }
                    RowDivider()
                    PermissionRow(title: "Microphone", detail: "Voice commands and hands-free listening", granted: model.microphoneGranted) {
                        Task {
                            if !(await AVCaptureDevice.requestAccess(for: .audio)) { Permissions.open("Privacy_Microphone") }
                            model.refreshPermissions()
                        }
                    }
                    RowDivider()
                    PermissionRow(title: "Accessibility", detail: "Read and operate apps as text", granted: model.axTrusted) {
                        model.axBannerDismissed = false
                        Permissions.requestAccessibility()
                    }
                    RowDivider()
                    Row(title: "Running copy", detail: (Bundle.main.bundlePath as NSString).abbreviatingWithTildeInPath) {
                        Button("Show in Finder") {
                            NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                        }.buttonStyle(GlassButtonStyle())
                    }
                }

                Group_(title: "Accounts", footer: "ChatGPT uses your plan limits. OpenRouter spends credits. Connections use a private file on this Mac. Reconnect accounts from earlier versions.") {
                    ForEach(Array(model.accounts.enumerated()), id: \.element.id) { i, a in
                        if i > 0 { RowDivider() }
                        AccountRow(account: a, model: model)
                    }
                    if !model.accountError.isEmpty {
                        Text(model.accountError).foregroundStyle(Theme.err).textSelection(.enabled).padding(12)
                    }
                    if !model.modelChoices.isEmpty {
                        Row(title: "ChatGPT model", detail: "Available on this account") {
                            Menu(drafts.model["chatgpt"].flatMap { model.modelChoices[$0] } ?? "Automatic") {
                                ForEach(["auto"] + model.modelChoices.keys.sorted(), id: \.self) { id in
                                    Button(model.modelChoices[id] ?? "Automatic") {
                                        drafts.model["chatgpt"] = id
                                        UserDefaults.standard.set(id, forKey: "model.chatgpt")
                                        model.sessionActive = false
                                        model.send(["type": "providers"])
                                    }
                                }
                            }.frame(width: 180)
                        }
                    }
                    if model.accounts.isEmpty {
                        Row(title: "Loading…", detail: nil) { Spinner(size: 12) }
                    }
                    RowDivider()
                    Row(title: "Claude", detail: model.refused["anthropic"] ?? "Anthropic doesn't allow Claude subscriptions in third-party apps. Add an API key below.") {
                        Text("API key only").font(.system(size: 11.5)).foregroundStyle(Theme.faint)
                    }
                }

                Group_(title: "API keys", footer: "Stored in your login Keychain. Keys exported in your shell profile are picked up automatically.") {
                    ForEach(Array(Keychain.providers.enumerated()), id: \.element) { i, id in
                        if i > 0 { RowDivider() }
                        KeyRow(id: id, model: model, drafts: drafts)
                    }
                }

                Group_(title: "Models", footer: "Escalate to: runs start on the first model and move to the second, history intact, only after two stalled steps.") {
                    HStack {
                        Text("").frame(width: 120, alignment: .leading)
                        Text("Model").frame(maxWidth: .infinity, alignment: .leading)
                        Text("Escalate to").frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .font(.system(size: 10, weight: .semibold)).tracking(0.8).foregroundStyle(Theme.ghost)
                    .textCase(.uppercase)
                    .padding(.horizontal, 14).padding(.top, 10).padding(.bottom, 2)
                    ForEach(model.providers.filter { !["demo", "native", "chatgpt"].contains($0.id) }) { p in
                        ModelRow(p: p, drafts: drafts)
                    }
                    .padding(.bottom, 4)
                }

                Group_(title: "Agent", footer: "~/.infinite/policy.toml adds command rules, off-limits apps and per-run limits.") {
                    Row(title: "Keep panel open", detail: "Otherwise the floating control shows task progress.") {
                        Toggle("", isOn: $keepPanel).labelsHidden()
                    }
                    RowDivider()
                    Row(title: "Share active window", detail: "Include app context with model requests") {
                        Toggle("", isOn: Binding(get: { shareWindow }, set: { shareWindow = $0 })).labelsHidden()
                    }
                    RowDivider()
                    Row(title: "Reviewed pointer fallback", detail: "After a failed Accessibility search. Always asks before capture and click.") {
                        Toggle("", isOn: $allowPointer).labelsHidden().disabled(model.isRunning)
                            .onChange(of: allowPointer) { model.sessionActive = false }
                    }
                    RowDivider()
                    Row(title: "Allow code execution", detail: "Shell and scripts can bypass desktop controls. Only for trusted tasks.") {
                        Toggle("", isOn: $allowCode).labelsHidden().disabled(model.isRunning)
                            .onChange(of: allowCode) { model.sessionActive = false }
                    }
                    RowDivider()
                    Row(title: "Mode", detail: "Auto still asks for risky commands") {
                        Segmented(options: [("auto", "Auto"), ("confirm", "Confirm")],
                                  value: Binding(get: { model.mode }, set: { model.mode = $0 }))
                    }
                    RowDivider()
                    Row(title: "API budget per run", detail: "Estimated before each call. Excludes ChatGPT plans.") {
                        HStack(spacing: 4) {
                            Text("$").foregroundStyle(Theme.faint)
                            Field(text: Binding(get: { drafts.maxCost }, set: { v in
                                drafts.maxCost = v
                                UserDefaults.standard.set(Double(v.trimmingCharacters(in: .whitespaces)) ?? 0, forKey: "maxCost")
                            }), prompt: "none").frame(width: 70)
                        }
                    }
                    RowDivider()
                    Row(title: "Working folder", detail: (model.workdir as NSString).abbreviatingWithTildeInPath) {
                        Button("Choose…") { chooseFolder() }.buttonStyle(GlassButtonStyle())
                    }
                    RowDivider()
                    Row(title: "Shortcut", detail: nil) {
                        HStack(spacing: 6) {
                            Keycap(text: "⌥ Space")
                            Text("tap to open · hold to talk").font(.system(size: 11.5)).foregroundStyle(Theme.faint)
                        }
                    }
                }

                Group_(title: "Permissions", footer: "Granted to Infinite.app; the agent process inherits them.") {
                    PermissionRow(title: "Screen Recording", detail: "OCR fallback for canvases and games (optional)",
                                  granted: model.screenTrusted) { Permissions.requestScreen() }
                }

                Text(HostProcess.locate()?.path.replacingOccurrences(of: NSHomeDirectory(), with: "~") ?? "backend not found")
                    .font(Theme.mono(10.5)).foregroundStyle(Theme.ghost).lineLimit(1).truncationMode(.middle)
                    .padding(.bottom, 20)
            }
            .padding(.horizontal, 28)
            .padding(.top, 28)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black)
        .environment(\.colorScheme, .dark)
        .tint(.white)
        .animation(Theme.spring, value: model.accounts)
        .onChange(of: Voice.shared.armed) { model.refreshPermissions() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            model.refreshPermissions()
        }
    }

    private func chooseFolder() {
        let p = NSOpenPanel()
        p.canChooseDirectories = true
        p.canChooseFiles = false
        p.directoryURL = URL(fileURLWithPath: model.workdir)
        if p.runModal() == .OK, let url = p.url { model.workdir = url.path }
    }
}

// MARK: - Building blocks

private struct Group_<Content: View>: View {
    let title: String
    var footer: String? = nil
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title.uppercased()).font(.system(size: 10.5, weight: .semibold)).tracking(1.1).foregroundStyle(Theme.faint)
                .padding(.leading, 2)
            VStack(alignment: .leading, spacing: 0) { content() }
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.white.opacity(0.03)))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Theme.hair, lineWidth: 0.8))
            if let footer {
                Text(footer).font(.system(size: 11)).foregroundStyle(Theme.faint).fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 2)
            }
        }
    }
}

private struct RowDivider: View {
    var body: some View { Rectangle().fill(Theme.hair).frame(height: 1).padding(.leading, 14) }
}

private struct Row<Trailing: View>: View {
    let title: String
    let detail: String?
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.text)
                if let detail, !detail.isEmpty {
                    Text(detail).font(.system(size: 11.5)).foregroundStyle(Theme.faint).lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 10)
            trailing()
        }
        .padding(.horizontal, 14).padding(.vertical, 11)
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

private struct Segmented: View {
    let options: [(String, String)]
    @Binding var value: String
    @Namespace private var ns

    var body: some View {
        HStack(spacing: 0) {
            ForEach(options, id: \.0) { id, label in
                let on = value == id
                Button { value = id } label: {
                    Text(label).font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(on ? Color.black : Theme.dim)
                        .padding(.horizontal, 12).padding(.vertical, 4)
                        .background { if on { Capsule().fill(Color.white.opacity(0.92)).matchedGeometryEffect(id: "s", in: ns) } }
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(2)
        .background(Capsule().fill(Color.white.opacity(0.05)))
        .overlay(Capsule().stroke(Theme.hair, lineWidth: 0.8))
        .animation(Theme.snappy, value: value)
    }
}

// MARK: - Rows

private struct AccountRow: View {
    let account: AccountInfo
    let model: AppModel

    var body: some View {
        let pending = model.loginPending == account.label
        HStack(spacing: 12) {
            ZStack {
                Circle().fill(Color.white.opacity(0.05))
                Circle().stroke(Theme.hair, lineWidth: 0.8)
                Image(systemName: icon).font(.system(size: 13, weight: .regular)).foregroundStyle(Theme.text)
            }
            .frame(width: 32, height: 32)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 7) {
                    Text(account.label).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.text)
                    if account.kind == "subscription" {
                        Text("SUBSCRIPTION").font(.system(size: 8.5, weight: .bold)).tracking(0.8).foregroundStyle(Theme.dim)
                            .padding(.horizontal, 5).padding(.vertical, 1.5)
                            .overlay(Capsule().stroke(Theme.hair, lineWidth: 0.8))
                    }
                }
                Group {
                    if account.connected {
                        HStack(spacing: 5) {
                            Circle().fill(Theme.ok).frame(width: 5, height: 5)
                            Text(account.who.isEmpty ? "Connected" : "Connected as \(account.who)")
                        }
                    } else {
                        Text(account.detail.prefix(1).uppercased() + account.detail.dropFirst())
                    }
                }
                .font(.system(size: 11.5)).foregroundStyle(account.connected ? Theme.dim : Theme.faint)
            }
            Spacer(minLength: 10)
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
                Button(account.id == "chatgpt" ? "Continue with ChatGPT" : "Connect") { model.connect(account.id) }.buttonStyle(GlassButtonStyle(prominent: true)).transition(.opacity)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 11)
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

    var body: some View {
        let p = model.providers.first { $0.id == id }
        let has = model.keyed.contains(id)
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(p?.label ?? id.capitalized).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.text)
                HStack(spacing: 5) {
                    if has { Circle().fill(Theme.ok).frame(width: 5, height: 5) }
                    Text(has ? "Stored in Keychain" : (p?.ready == true ? "From your shell" : (p?.keyEnv ?? "API key")))
                }
                .font(.system(size: 11.5)).foregroundStyle(Theme.faint)
            }
            .frame(width: 150, alignment: .leading)
            Field(text: Binding(get: { drafts.keys[id] ?? "" }, set: { drafts.keys[id] = $0 }),
                  prompt: has ? "••••••••••••" : "Paste key", secure: true)
            if !(drafts.keys[id] ?? "").isEmpty {
                Button("Save") {
                    Keychain.set(id, drafts.keys[id])
                    drafts.keys[id] = ""
                    drafts.saved[id] = true
                    model.keysChanged()
                }
                .buttonStyle(GlassButtonStyle(prominent: true))
                .transition(.opacity.combined(with: .scale(scale: 0.9)))
            } else if has {
                Button("Remove") {
                    Keychain.set(id, nil)
                    drafts.saved[id] = false
                    model.keysChanged()
                }
                .buttonStyle(GlassButtonStyle())
                .transition(.opacity)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .animation(Theme.snappy, value: drafts.keys[id] ?? "")
        .animation(Theme.snappy, value: has)
    }
}

private struct ModelRow: View {
    let p: ProviderInfo
    let drafts: Drafts

    var body: some View {
        HStack(spacing: 10) {
            HStack(spacing: 7) {
                Circle().fill(p.ready ? Theme.ok : Theme.ghost).frame(width: 5, height: 5)
                Text(p.label).font(.system(size: 12.5)).foregroundStyle(p.ready ? Theme.text : Theme.dim).lineLimit(1)
            }
            .frame(width: 120, alignment: .leading)
            Field(text: Binding(get: { drafts.model[p.id] ?? "" }, set: { v in
                drafts.model[p.id] = v
                UserDefaults.standard.set(v.trimmingCharacters(in: .whitespaces), forKey: "model.\(p.id)")
            }), prompt: p.model)
            Field(text: Binding(get: { drafts.cascade[p.id] ?? "" }, set: { v in
                drafts.cascade[p.id] = v
                UserDefaults.standard.set(v.trimmingCharacters(in: .whitespaces), forKey: "cascade.\(p.id)")
            }), prompt: SettingsView.strongHint[p.id] ?? "optional")
        }
        .padding(.horizontal, 14).padding(.vertical, 5)
    }
}

private struct PermissionRow: View {
    let title: String
    let detail: String
    let granted: Bool
    let action: () -> Void

    var body: some View {
        Row(title: title, detail: detail) {
            if granted {
                HStack(spacing: 5) {
                    Image(systemName: "checkmark").font(.system(size: 9.5, weight: .bold))
                    Text("Granted")
                }
                .font(.system(size: 11.5, weight: .medium)).foregroundStyle(Theme.ok)
            } else {
                Button("Grant…", action: action).buttonStyle(GlassButtonStyle(prominent: true))
            }
        }
    }
}
