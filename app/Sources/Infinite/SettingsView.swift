import AppKit
import SwiftUI

@MainActor
final class SettingsController {
    private var window: NSWindow?
    private let model: AppModel

    init(model: AppModel) { self.model = model }

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 560, height: 600),
                             styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: false)
            w.title = "Infinite Settings"
            w.titlebarAppearsTransparent = true
            w.isReleasedWhenClosed = false
            w.appearance = NSAppearance(named: .darkAqua)
            w.contentView = NSHostingView(rootView: SettingsView(model: model, keys: KeyDrafts()))
            w.center()
            window = w
        }
        model.refreshPermissions()
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
}

@MainActor
@Observable
final class KeyDrafts {
    var values: [String: String] = [:]
    var saved: [String: Bool] = [:]
    var model: [String: String] = Dictionary(uniqueKeysWithValues: ["anthropic", "openai", "openrouter", "ollama", "lmstudio", "vllm"].map {
        ($0, UserDefaults.standard.string(forKey: "model.\($0)") ?? "")
    })
    var cascade: [String: String] = Dictionary(uniqueKeysWithValues: ["anthropic", "openai", "openrouter", "ollama", "lmstudio", "vllm"].map {
        ($0, UserDefaults.standard.string(forKey: "cascade.\($0)") ?? "")
    })
    var maxCost: String = {
        let v = UserDefaults.standard.double(forKey: "maxCost")
        return v > 0 ? String(format: "%.2f", v) : ""
    }()
}

struct SettingsView: View {
    let model: AppModel
    let keys: KeyDrafts

    var body: some View {
        Form {
            Section {
                ForEach(model.providers.filter { $0.id != "demo" }) { p in
                    ProviderRow(p: p, model: model, keys: keys)
                }
            } header: {
                Text("Models")
            } footer: {
                Text("Keys are stored in your login Keychain and sent only to the provider you pick. Keys exported in your shell profile are picked up automatically.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section {
                ForEach(model.providers.filter { $0.id != "demo" }) { p in
                    LabeledContent(p.label) {
                        TextField("escalate to", text: Binding(get: { keys.cascade[p.id] ?? "" }, set: { v in
                            keys.cascade[p.id] = v
                            UserDefaults.standard.set(v.trimmingCharacters(in: .whitespaces), forKey: "cascade.\(p.id)")
                        }), prompt: Text(Self.strongHint[p.id] ?? "stronger model (optional)"))
                        .textFieldStyle(.roundedBorder)
                        .labelsHidden()
                        .frame(width: 230)
                    }
                }
                LabeledContent("Spend cap per run") {
                    HStack(spacing: 4) {
                        Text("$").foregroundStyle(.secondary)
                        TextField("cap", text: Binding(get: { keys.maxCost }, set: { v in
                            keys.maxCost = v
                            UserDefaults.standard.set(Double(v.trimmingCharacters(in: .whitespaces)) ?? 0, forKey: "maxCost")
                        }), prompt: Text("none"))
                        .textFieldStyle(.roundedBorder)
                        .labelsHidden()
                        .frame(width: 80)
                    }
                }
            } header: {
                Text("Efficiency")
            } footer: {
                Text("Cascade: runs start on the model above and move to the stronger one only after two stalled steps, keeping their history. The spend cap stops a run before the call that would exceed it. ~/.infinite/policy.toml adds command rules and off-limits apps.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section("Agent") {
                Picker("Default mode", selection: Binding(get: { model.mode }, set: { model.mode = $0 })) {
                    Text("Autonomous").tag("auto")
                    Text("Ask before every change").tag("confirm")
                }
                LabeledContent("Working folder") {
                    HStack {
                        Text((model.workdir as NSString).abbreviatingWithTildeInPath).foregroundStyle(.secondary).lineLimit(1)
                        Button("Choose…") { chooseFolder() }
                    }
                }
                LabeledContent("Shortcut") {
                    Text("⌥Space — tap to open, hold to talk").foregroundStyle(.secondary)
                }
                LabeledContent("Backend") {
                    Text(HostProcess.locate()?.path.replacingOccurrences(of: NSHomeDirectory(), with: "~") ?? "not found")
                        .font(.system(.body, design: .monospaced)).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                }
            }

            Section {
                PermissionRow(title: "Accessibility", detail: "Read and operate apps as text", granted: model.axTrusted) {
                    model.axBannerDismissed = false
                    Permissions.requestAccessibility()
                }
                PermissionRow(title: "Screen Recording", detail: "OCR fallback for canvases and games (optional)", granted: model.screenTrusted) {
                    Permissions.requestScreen()
                }
            } header: {
                Text("Permissions")
            } footer: {
                Text("Granted to Infinite.app; the agent process inherits them.").font(.caption).foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .frame(width: 560)
        .frame(minHeight: 560)
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            model.refreshPermissions()
        }
    }

    static let strongHint: [String: String] = ["anthropic": "claude-sonnet-5-5", "openai": "gpt-5.2",
                                                "openrouter": "anthropic/claude-sonnet-5-5"]

    private func chooseFolder() {
        let p = NSOpenPanel()
        p.canChooseDirectories = true
        p.canChooseFiles = false
        p.directoryURL = URL(fileURLWithPath: model.workdir)
        if p.runModal() == .OK, let url = p.url { model.workdir = url.path }
    }
}

private struct ProviderRow: View {
    let p: ProviderInfo
    let model: AppModel
    let keys: KeyDrafts

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Circle().fill(p.ready ? Color.green : Color.orange).frame(width: 7, height: 7)
                Text(p.label).fontWeight(.medium)
                Spacer()
                TextField("model", text: Binding(get: { keys.model[p.id] ?? "" }, set: { v in
                    keys.model[p.id] = v
                    UserDefaults.standard.set(v, forKey: "model.\(p.id)")
                }), prompt: Text(p.model))
                .textFieldStyle(.roundedBorder)
                .labelsHidden()
                .frame(width: 230)
            }
            if Keychain.providers.contains(p.id) {
                HStack {
                    SecureField(p.keyEnv ?? "API key", text: Binding(get: { keys.values[p.id] ?? "" }, set: { keys.values[p.id] = $0 }),
                                prompt: Text(model.keyed.contains(p.id) ? "•••••••• stored in Keychain" : (p.keyEnv ?? "API key")))
                    .textFieldStyle(.roundedBorder)
                    .labelsHidden()
                    Button(keys.saved[p.id] == true ? "Saved" : "Save") {
                        Keychain.set(p.id, keys.values[p.id])
                        keys.values[p.id] = ""
                        keys.saved[p.id] = true
                        model.keysChanged()
                    }
                    .disabled((keys.values[p.id] ?? "").isEmpty)
                    if model.keyed.contains(p.id) {
                        Button("Remove") {
                            Keychain.set(p.id, nil)
                            keys.saved[p.id] = false
                            model.keysChanged()
                        }
                    }
                }
            } else if !p.ready {
                Text(p.note.isEmpty ? "Not running on this Mac" : p.note.prefix(1).uppercased() + p.note.dropFirst() + " on this Mac")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }
}

private struct PermissionRow: View {
    let title: String
    let detail: String
    let granted: Bool
    let action: () -> Void

    var body: some View {
        HStack {
            Image(systemName: granted ? "checkmark.circle.fill" : "circle.dashed")
                .foregroundStyle(granted ? .green : .secondary)
            VStack(alignment: .leading) {
                Text(title)
                Text(detail).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if !granted { Button("Grant…", action: action) }
        }
    }
}
