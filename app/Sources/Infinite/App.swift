import AppKit
import Observation
import SwiftUI

@main
enum Main {
    @MainActor static let delegate = AppDelegate()

    static func main() {
        let app = NSApplication.shared
        MainActor.assumeIsolated {
            app.delegate = delegate
        }
        app.setActivationPolicy(.accessory)
        app.run()
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let model = AppModel()
    let host = HostProcess()
    let voice = Voice()
    private var panel: PanelController!
    private var hud: HUDController!
    private var overlay: OverlayController!
    private var settings: SettingsController!
    private var statusItem: NSStatusItem!
    private var hotkey: Hotkey?
    private var holdTimer: Timer?
    private var heldForVoice = false
    private var restarts = 0
    private var dashboard: Process?
    private var dashboardURL: URL?
    private var shellEnv: [String: String] = [:]
    private var iconTimer: Timer?
    private var quitting = false

    // MARK: lifecycle

    func applicationDidFinishLaunching(_ note: Notification) {
        panel = PanelController(model: model)
        hud = HUDController(model: model) { [weak self] in self?.panel.show(key: false); self?.syncHUD() }
        overlay = OverlayController(model: model)
        settings = SettingsController(model: model)
        wireModel()
        wireVoice()
        setupStatusItem()
        setupHotkey()
        NotificationCenter.default.addObserver(forName: .infinitePanelVisibility, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.syncHUD() }
        }
        NotificationCenter.default.addObserver(forName: .infiniteToggleVoice, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.toggleVoice() }
        }
        track()

        // Start the agent now with the PATH from last launch; the login shell (~0.4 s) is read in
        // parallel and pushed to the running host, so nothing waits on it.
        if let path = UserDefaults.standard.string(forKey: "shellPATH") { shellEnv["PATH"] = path }
        startHost()
        handleLaunchArguments()
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let env = ShellEnvironment.load()
            DispatchQueue.main.async { [weak self] in
                guard let self, !env.isEmpty else { return }
                self.shellEnv = env
                if let path = env["PATH"] { UserDefaults.standard.set(path, forKey: "shellPATH") }
                self.host.send(["type": "env", "vars": env])
            }
        }
        let args = CommandLine.arguments
        if !UserDefaults.standard.bool(forKey: "launchedBefore") || args.contains("--show") {
            UserDefaults.standard.set(true, forKey: "launchedBefore")
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in self?.panel.show(key: true) }
        }
    }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        host.stop()
        dashboard?.terminate()
    }

    // MARK: host

    private func startHost() {
        model.hostState = .starting
        do {
            try host.start(environment: shellEnv)
        } catch {
            model.hostState = .failed(error.localizedDescription)
        }
    }

    private func hostExited(_ code: Int32, _ stderr: String) {
        if model.isRunning {
            model.apply(["type": "finish", "status": "error", "answer": "The agent process exited (\(code))."])
        }
        let why = stderr.split(separator: "\n").suffix(3).joined(separator: "\n")
        guard restarts < 3, !quitting else {
            model.hostState = .failed(why.isEmpty ? "exit code \(code)" : why)
            return
        }
        restarts += 1
        DispatchQueue.main.asyncAfter(deadline: .now() + Double(restarts)) { [weak self] in self?.startHost() }
    }

    private func wireModel() {
        model.send = { [weak self] m in self?.host.send(m) }
        host.onMessage = { [weak self] m in
            if m["type"] as? String == "ready" { self?.restarts = 0 }
            self?.model.apply(m)
        }
        host.onExit = { [weak self] code, err in self?.hostExited(code, err) }
        model.onRunStart = { [weak self] in
            self?.panel.yieldFocus()
        }
        model.onAttention = { [weak self] in
            guard let self else { return }
            if self.model.question != nil {
                self.panel.show(key: true)
                self.model.replyFocusTick += 1
            } else if !self.panel.isVisible {
                self.panel.show(key: false)
            }
            NSSound(named: "Tink")?.play()
        }
        model.onFinish = { [weak self] in
            guard let self else { return }
            self.syncHUD()
            DispatchQueue.main.asyncAfter(deadline: .now() + 4.2) { [weak self] in self?.syncHUD() }
        }
        model.onOpenSettings = { [weak self] in
            self?.panel.hide()
            self?.settings.show()
        }
    }

    // MARK: observation → windows and menu bar

    private func track() {
        withObservationTracking {
            _ = model.phase
            _ = model.needsUser
            _ = model.listening
        } onChange: { [weak self] in
            DispatchQueue.main.async { [weak self] in
                self?.syncHUD()
                self?.syncIcon()
                self?.track()
            }
        }
    }

    private func syncHUD() { hud.update(panelVisible: panel.isVisible) }

    // MARK: menu bar

    private func setupStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem.button?.image = icon(phase: 0)
        statusItem.button?.target = self
        statusItem.button?.action = #selector(statusClicked)
        statusItem.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
    }

    private func icon(phase: Int) -> NSImage? {
        let cfg = NSImage.SymbolConfiguration(pointSize: 14, weight: phase == 0 ? .semibold : .bold)
        let img = NSImage(systemSymbolName: "infinity", accessibilityDescription: "Infinite")?.withSymbolConfiguration(cfg)
        img?.isTemplate = true
        return img
    }

    /// While working, the menu bar glyph breathes; it stays still otherwise.
    private func syncIcon() {
        let busy = model.isRunning || model.listening
        if busy && iconTimer == nil {
            var t = 0.0
            iconTimer = Timer.scheduledTimer(withTimeInterval: 1 / 20, repeats: true) { [weak self] _ in
                t += 1 / 20
                MainActor.assumeIsolated {
                    self?.statusItem.button?.alphaValue = 0.55 + 0.45 * (0.5 + 0.5 * cos(t * 4))
                }
            }
        } else if !busy {
            iconTimer?.invalidate()
            iconTimer = nil
            statusItem.button?.alphaValue = 1
        }
    }

    @objc private func statusClicked() {
        if NSApp.currentEvent?.type == .rightMouseUp || NSApp.currentEvent?.modifierFlags.contains(.control) == true {
            showMenu()
        } else {
            panel.toggle()
            syncHUD()
        }
    }

    private func showMenu() {
        let m = NSMenu()
        m.addItem(withTitle: "Open Infinite", action: #selector(openPanel), keyEquivalent: " ").keyEquivalentModifierMask = [.option]
        if model.isRunning { m.addItem(withTitle: "Stop Task", action: #selector(stopTask), keyEquivalent: "") }
        m.addItem(.separator())
        m.addItem(withTitle: "Token Dashboard", action: #selector(openDashboard), keyEquivalent: "d")
        m.addItem(withTitle: "Settings…", action: #selector(openSettings), keyEquivalent: ",")
        m.addItem(.separator())
        let v = NSMenuItem(title: "Infinite \(model.version.isEmpty ? "" : model.version)", action: nil, keyEquivalent: "")
        v.isEnabled = false
        m.addItem(v)
        m.addItem(withTitle: "Quit Infinite", action: #selector(quit), keyEquivalent: "q")
        m.items.forEach { $0.target = self }
        statusItem.menu = m
        statusItem.button?.performClick(nil)
        statusItem.menu = nil
    }

    @objc private func openPanel() { panel.show(key: !model.isRunning); syncHUD() }
    @objc private func stopTask() { model.stop() }
    @objc private func openSettings() { settings.show() }
    @objc private func quit() { NSApp.terminate(nil) }

    @objc private func openDashboard() {
        if let d = dashboard, d.isRunning {
            if let url = dashboardURL { NSWorkspace.shared.open(url) }
            return
        }
        guard let bin = HostProcess.locate() else { return }
        let p = Process()
        p.executableURL = bin
        p.arguments = ["--state", NSString(string: "~/.infinite").expandingTildeInPath, "ui"]
        p.environment = ProcessInfo.processInfo.environment.merging(shellEnv) { _, n in n }
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        dashboardURL = nil
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            handle.readabilityHandler = nil
            let fields = String(decoding: data, as: UTF8.self).split(separator: " ")
            guard let field = fields.first(where: { $0.hasPrefix("http://127.0.0.1:") }),
                  let url = URL(string: String(field)), url.host == "127.0.0.1" else { return }
            DispatchQueue.main.async { self?.dashboardURL = url }
        }
        do { try p.run(); dashboard = p }
        catch { model.error = error.localizedDescription }
    }

    // MARK: hotkey + voice

    private func setupHotkey() {
        hotkey = Hotkey()
        hotkey?.onDown = { [weak self] in
            DispatchQueue.main.async {
                guard let self else { return }
                self.heldForVoice = false
                self.holdTimer?.invalidate()
                self.holdTimer = Timer.scheduledTimer(withTimeInterval: 0.32, repeats: false) { [weak self] _ in
                    MainActor.assumeIsolated {
                        guard let self, !self.model.isRunning else { return }
                        self.heldForVoice = true
                        self.startVoice(autoSubmit: true)
                    }
                }
            }
        }
        hotkey?.onUp = { [weak self] in
            DispatchQueue.main.async {
                guard let self else { return }
                self.holdTimer?.invalidate()
                if self.heldForVoice {
                    self.heldForVoice = false
                    self.voice.stop()
                } else {
                    self.panel.toggle()
                    self.syncHUD()
                }
            }
        }
    }

    private var submitAfterVoice = false

    private func wireVoice() {
        voice.onText = { [weak self] text in self?.model.draft = text }
        voice.onLevel = { [weak self] l in self?.model.micLevel = self.map { $0.model.micLevel * 0.4 + l * 0.6 } ?? l }
        voice.onEnd = { [weak self] in
            guard let self else { return }
            self.model.listening = false
            if self.submitAfterVoice && !self.model.draft.trimmingCharacters(in: .whitespaces).isEmpty {
                self.model.submit()
            }
            self.submitAfterVoice = false
        }
    }

    private func toggleVoice() {
        if voice.active { voice.stop() } else { startVoice(autoSubmit: false) }
    }

    private func startVoice(autoSubmit: Bool) {
        panel.show(key: true)
        syncHUD()
        Task { @MainActor in
            if let err = await voice.authorize() {
                model.error = err
                return
            }
            do {
                model.draft = ""
                submitAfterVoice = autoSubmit
                try voice.start()
                model.listening = true
            } catch {
                model.error = "Couldn't start the microphone: \(error.localizedDescription)"
            }
        }
    }

    // MARK: scripting hooks (used for demos and visual checks)

    /// Dev/screenshot hook: once the current run finishes, send `task` as a follow-up turn.
    private func followUp(_ task: String) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            guard let self else { return }
            if self.model.canFollowUp {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) {
                    self.model.draft = task
                    self.model.submit()
                }
            } else {
                self.followUp(task)
            }
        }
    }

    private func handleLaunchArguments() {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--provider"), i + 1 < args.count { model.provider = args[i + 1] }
        if let i = args.firstIndex(of: "--pace"), i + 1 < args.count { model.demoPace = Double(args[i + 1]) }
        if let i = args.firstIndex(of: "--run"), i + 1 < args.count {
            let task = args[i + 1]
            panel.show(key: true)
            waitForHost { [weak self] in
                self?.model.draft = task == "demo" ? "" : task
                if task == "demo" { self?.model.provider = "demo" }
                self?.model.submit()
                if let j = args.firstIndex(of: "--follow"), j + 1 < args.count { self?.followUp(args[j + 1]) }
                if args.contains("--hud") {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { self?.panel.hide() }
                }
            }
        }
        if args.contains("--settings") { settings.show() }
        if let i = args.firstIndex(of: "--overlay-test") {
            // Optional "x,y,w,h,label" in global top-left points, e.g. an AX frame; default: screen center.
            let f = NSScreen.main?.visibleFrame ?? .zero
            let h = NSScreen.screens.first?.frame.height ?? 0
            var t: JSON = ["type": "target", "kind": "ax", "verb": "press", "label": "Overlay check",
                           "x": f.midX - 90, "y": h - f.midY - 18, "w": 180, "h": 36]
            if i + 1 < args.count {
                let p = args[i + 1].split(separator: ",", maxSplits: 4).map(String.init)
                if p.count >= 4, let x = Double(p[0]), let y = Double(p[1]), let w = Double(p[2]), let hh = Double(p[3]) {
                    t["x"] = x; t["y"] = y; t["w"] = w; t["h"] = hh
                    if p.count == 5 { t["label"] = p[4] }
                }
            }
            let hold = args.contains("--hold")
            func fire() {
                model.apply(t)
                if hold { DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { fire() } }
            }
            fire()
        }
    }

    private func waitForHost(_ then: @escaping () -> Void, tries: Int = 50) {
        if model.hostState == .ready { then(); return }
        guard tries > 0 else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { [weak self] in self?.waitForHost(then, tries: tries - 1) }
    }
}
