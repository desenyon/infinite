import AppKit
import Foundation
import SwiftUI
import Security
import Testing
@testable import Infinite

@Test func settingsKeysUpdateWithoutDeletion() {
    var calls: [String] = []
    var updateStatus = errSecAuthFailed
    let ops = Keychain.Operations(
        update: { _, _ in calls.append("update"); return updateStatus },
        add: { _ in calls.append("add"); return errSecSuccess },
        delete: { _ in calls.append("delete"); return errSecUserCanceled }
    )
    #expect(!Keychain.set("example", "value", using: ops))
    #expect(calls == ["update"])
    calls.removeAll()
    updateStatus = errSecSuccess
    #expect(Keychain.set("example", "value", using: ops))
    #expect(calls == ["update"])
    calls.removeAll()
    updateStatus = errSecItemNotFound
    #expect(Keychain.set("example", "value", using: ops))
    #expect(calls == ["update", "add"])
    calls.removeAll()
    #expect(!Keychain.set("example", "  ", using: ops))
    #expect(calls.isEmpty)
    #expect(!Keychain.set("example", nil, using: ops))
    #expect(calls == ["delete"])
}

@MainActor @Test func settingsKeepLastBudgetOnInvalidEdits() throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    let drafts = Drafts()
    drafts.updateBudget(" 0.005 ", defaults: defaults)
    #expect(defaults.double(forKey: "maxCost") == 0.005)
    for invalid in ["NaN", "Infinity", "-1", "0", "$2", "1..2", ".", "3,15"] {
        drafts.updateBudget(invalid, defaults: defaults)
        #expect(defaults.double(forKey: "maxCost") == 0.005)
        #expect(drafts.maxCost == invalid)
    }
    drafts.updateBudget("", defaults: defaults)
    #expect(defaults.double(forKey: "maxCost") == 0)
}

@MainActor @Test func settingsClearUnsavedKeys() {
    let drafts = Drafts()
    #expect(drafts.page == .voice)
    drafts.keys["example"] = "text"
    drafts.keyErrors["example"] = "Try again"
    drafts.clearKeys()
    #expect(drafts.keys.isEmpty)
    #expect(drafts.keyErrors.isEmpty)
}

@MainActor private final class SettingsInput: VoiceInput {
    var segment: (String, Bool) -> Void = { _, _ in }
    var level: (Double) -> Void = { _ in }
    var ended: (Error?) -> Void = { _ in }
    func start(background: Bool, preferDictation: Bool) async throws {}
    func finish() {}
    func cancel() {}
}

@MainActor @Test func settingsRearmOnlyAfterGrantAndOptIn() throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var inputs = 0
    let voice = Voice(defaults: defaults) {
        inputs += 1
        return SettingsInput()
    }
    defer { voice.shutdown() }
    Drafts.resumeAfterGrant(previous: false, granted: true, voice: voice)
    #expect(!voice.enabled && inputs == 0)
    defaults.set(true, forKey: "handsFree")
    Drafts.resumeAfterGrant(previous: true, granted: true, voice: voice)
    Drafts.resumeAfterGrant(previous: false, granted: false, voice: voice)
    #expect(!voice.enabled && inputs == 0)
    Drafts.resumeAfterGrant(previous: false, granted: true, voice: voice)
    Drafts.resumeAfterGrant(previous: false, granted: true, voice: voice)
    #expect(voice.enabled && inputs == 1)
}

@MainActor @Test func settingsDisplayCoverage() {
    let sizes = [CGRect(x: 0, y: 0, width: 3440, height: 1410),
                 CGRect(x: 3440, y: 109, width: 1512, height: 950),
                 CGRect(x: -1080, y: -192, width: 1080, height: 1890)]
    for area in sizes {
        let size = SettingsController.defaultSize
        let frame = DisplayLayout.window(in: area, requested: size, center: area.midX, top: area.midY + size.height / 2)
        #expect(frame.size == size && area.contains(frame))
        #expect(abs(frame.midX - area.midX) <= 0.5 && abs(frame.midY - area.midY) <= 0.5)
    }
    #expect(Set(SettingsPage.allCases.map(\.symbol)).count == SettingsPage.allCases.count)
    for page in SettingsPage.allCases {
        #expect(NSImage(systemSymbolName: page.symbol, accessibilityDescription: nil) != nil)
    }
}

/// Render real AppKit controls in an offscreen window using synthetic accounts.
@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_RENDER_SETTINGS"] != nil))
func settingsRenderAllPages() async throws {
    _ = NSApplication.shared
    let folder = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_RENDER_SETTINGS"]!)
    let suite = UUID().uuidString
    let store = try #require(UserDefaults(suiteName: suite))
    defer { store.removePersistentDomain(forName: suite) }
    store.set(true, forKey: "handsOffNavigation")
    store.set(true, forKey: "parallelVoice")
    let voice = Voice(defaults: store) { SettingsInput() }
    defer { voice.shutdown() }
    voice.setEnabled(true)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    #expect(voice.armed)
    let model = AppModel(provider: "chatgpt")
    model.hostState = .ready
    model.version = "0.1.0"
    model.microphoneGranted = true
    model.axTrusted = true
    model.screenTrusted = false
    model.accounts = [
        AccountInfo(id: "chatgpt", label: "ChatGPT", kind: "subscription", detail: "", connected: true, who: "tester@example.org"),
        AccountInfo(id: "openrouter", label: "OpenRouter", kind: "account", detail: "Use account credits", connected: false, who: "")
    ]
    model.modelChoices = ["auto": "Automatic"]
    model.keyed = []
    model.providers = [("native", "Local"), ("chatgpt", "ChatGPT"), ("anthropic", "Anthropic"),
                       ("openai", "OpenAI"), ("openrouter", "OpenRouter"), ("ollama", "Ollama"),
                       ("lmstudio", "LM Studio"), ("vllm", "vLLM")].map { id, label in
        ProviderInfo(id: id, label: label, model: "Automatic", ready: ["native", "chatgpt"].contains(id),
                     local: false, keyEnv: nil, note: "")
    }
    for size in [SettingsController.defaultSize, CGSize(width: 416, height: 600), CGSize(width: 748, height: 420)] {
        for page in SettingsPage.allCases {
            let drafts = Drafts()
            drafts.model = [:]
            drafts.cascade = [:]
            drafts.maxCost = ""
            drafts.page = page
            let window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.borderless],
                                  backing: .buffered, defer: false)
            window.appearance = NSAppearance(named: .darkAqua)
            window.isReleasedWhenClosed = false
            let app = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications/Infinite.app")
            let settings = SettingsView(model: model, drafts: drafts, voice: voice, appURL: app,
                                        buildNumber: ProcessInfo.processInfo.environment["INFINITE_BUILD_NUMBER"] ?? "123",
                                        hostURL: app.appendingPathComponent("Contents/Resources/runtime/infinite"))
            let host = NSHostingView(rootView: settings.defaultAppStorage(store))
            host.sizingOptions = []
            window.contentView = host
            host.layoutSubtreeIfNeeded()
            try await Task.sleep(for: .milliseconds(80))
            host.layoutSubtreeIfNeeded()
            let bounds = host.bounds
            #expect(bounds.size == size)
            let bitmap = try #require(host.bitmapImageRepForCachingDisplay(in: bounds))
            host.cacheDisplay(in: bounds, to: bitmap)
            let png = try #require(bitmap.representation(using: .png, properties: [:]))
            try png.write(to: folder.appendingPathComponent("\(page.rawValue)-\(Int(size.width)).png"))
            window.close()
        }
    }
}

/// The hosted SwiftUI label alone cannot detect a duplicate native submenu.
@MainActor @Test func settingsShowDirectVoiceChoices() async throws {
    _ = NSApplication.shared
    let name = UUID().uuidString
    let store = try #require(UserDefaults(suiteName: name))
    defer { store.removePersistentDomain(forName: name) }
    let voice = Voice(defaults: store) { SettingsInput() }
    defer { voice.shutdown() }
    let settings = SettingsView(model: AppModel(), drafts: Drafts(), voice: voice)
    let window = NSWindow(contentRect: CGRect(origin: .zero, size: SettingsController.defaultSize),
                          styleMask: [.borderless], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    defer { window.close() }
    let host = NSHostingView(rootView: settings.defaultAppStorage(store))
    host.sizingOptions = []
    window.contentView = host
    host.layoutSubtreeIfNeeded()
    try await Task.sleep(for: .milliseconds(100))
    host.layoutSubtreeIfNeeded()
    func controls(_ view: NSView) -> [NSPopUpButton] {
        if let menu = view as? NSPopUpButton { return [menu] }
        return view.subviews.flatMap(controls)
    }
    let menus = controls(host)
    let timing = try #require(menus.first { $0.itemTitles == Voice.Endpoint.allCases.map(\.rawValue) })
    let recognition = try #require(menus.first { $0.itemTitles == Voice.Recognition.allCases.map(\.rawValue) })
    for menu in [timing, recognition] {
        #expect(menu.isEnabled && !menu.pullsDown)
        #expect(menu.itemArray.allSatisfy { !$0.hasSubmenu && $0.isEnabled })
    }
    #expect(timing.titleOfSelectedItem == Voice.Endpoint.automatic.rawValue)
    timing.selectItem(withTitle: Voice.Endpoint.pause.rawValue)
    #expect(timing.sendAction(timing.action, to: timing.target))
    #expect(voice.endpoint == .pause)
    #expect(store.string(forKey: "speechEndpoint") == Voice.Endpoint.pause.rawValue)
    recognition.selectItem(withTitle: Voice.Recognition.transcription.rawValue)
    #expect(recognition.sendAction(recognition.action, to: recognition.target))
    #expect(voice.recognition == .transcription)
}
