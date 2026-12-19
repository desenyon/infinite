import AppKit
import Observation
import SwiftUI

@main
enum Main {
    @MainActor static let delegate = AppDelegate()

    static func main() {
        let owner: InstanceLock
        do {
            guard let lock = try InstanceLock.acquire() else {
                fputs("Infinite is already running. Use New Infinite for another session.\n", stderr)
                if CommandLine.arguments.contains("--run") { exit(EX_TEMPFAIL) }
                return
            }
            owner = lock
        } catch {
            fputs("Cannot acquire Infinite's application lock: \(error)\n", stderr)
            exit(EX_CANTCREAT)
        }
        let app = NSApplication.shared
        MainActor.assumeIsolated {
            app.delegate = delegate
        }
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(owner) { app.run() }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let workspace = Infinites()
    private var active: InfiniteSession { workspace.selected }
    private var model: AppModel { active.model }
    private var panel: PanelController { active.panel }
    private var settings: SettingsController { active.settings }
    private var notch: NotchController!
    let voice = Voice.shared
    private var statusItem: NSStatusItem!
    private var hotkey: Hotkey?
    private var holdTimer: Timer?
    private var heldForVoice = false
    private var dashboard: Process?
    private var dashboardURL: URL?
    private var shellEnv: [String: String] = [:]
    private var quitting = false

    // MARK: lifecycle

    func applicationDidFinishLaunching(_ note: Notification) {
        notch = NotchController(workspace: workspace, open: { [weak self] session in
            self?.open(session)
        }, create: { [weak self] in self?.perform(.create) })
        wireModel(active)
        wireVoice()
        setupStatusItem()
        setupHotkey()
        NotificationCenter.default.addObserver(forName: .infiniteToggleVoice, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.toggleVoice() }
        }
        track()

        // Start the agent now with the PATH from last launch; the login shell (~0.4 s) is read in
        // parallel and pushed to the running host, so nothing waits on it.
        if let path = UserDefaults.standard.string(forKey: "shellPATH") { shellEnv["PATH"] = path }
        startHost(active)
        handleLaunchArguments()
        // Restore an existing grant silently. Reinstalling or revoking a
        // permission must not turn an ordinary launch into another prompt.
        if !CommandLine.arguments.contains("--run") &&
            (model.microphoneGranted || CommandLine.arguments.contains("--setup-microphone")) {
            voice.resume()
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let env = ShellEnvironment.load()
            DispatchQueue.main.async { [weak self] in
                guard let self, !env.isEmpty else { return }
                self.shellEnv = env
                if let path = env["PATH"] { UserDefaults.standard.set(path, forKey: "shellPATH") }
                self.workspace.sessions.forEach { $0.host.send(["type": "env", "vars": env]) }
            }
        }
        let args = CommandLine.arguments
        if args.contains("--accessibility") || args.contains("--notch") { return }
        if args.contains("--show") {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in self?.panel.show(key: true) }
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let shelves = workspace.sessions.map(\.shelf)
        guard shelves.contains(where: { $0.busy || !$0.parked.isEmpty }) else { return .terminateNow }
        Task {
            for shelf in shelves {
                while shelf.busy { try? await Task.sleep(for: .milliseconds(50)) }
                if !shelf.parked.isEmpty { shelf.change(restoringOnQuit: true) }
            }
            while shelves.contains(where: \.busy) { try? await Task.sleep(for: .milliseconds(50)) }
            if shelves.contains(where: { !$0.parked.isEmpty }) {
                let alert = NSAlert()
                alert.messageText = "Some windows couldn’t be restored."
                alert.informativeText = "You can reopen them from the Dock."
                alert.addButton(withTitle: "Keep Infinite open")
                alert.addButton(withTitle: "Quit anyway")
                sender.reply(toApplicationShouldTerminate: alert.runModal() == .alertSecondButtonReturn)
            } else {
                sender.reply(toApplicationShouldTerminate: true)
            }
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        voice.shutdown()
        workspace.sessions.forEach { $0.shutdown() }
        dashboard?.terminate()
    }

    @objc private func newSession() {
        guard voiceOwner == nil else { return }
        let session = makeSession()
        open(session)
    }

    private func makeSession() -> InfiniteSession {
        let session = workspace.add()
        wireModel(session)
        startHost(session)
        return session
    }

    private func open(_ session: InfiniteSession) {
        guard voiceOwner == nil || session === active else { return }
        workspace.select(session)
        notch.collapse()
        panel.show(key: !model.isRunning || model.needsUser)
    }

    private func startHost(_ session: InfiniteSession) {
        guard !session.closed, !quitting else { return }
        session.model.hostState = .starting
        do {
            try session.host.start(environment: shellEnv)
        } catch {
            session.model.hostState = .failed(error.localizedDescription)
        }
    }

    private func hostExited(_ session: InfiniteSession, _ code: Int32, _ stderr: String) {
        guard !session.closed, !quitting else { return }
        let model = session.model
        model.sessionActive = false
        if model.isRunning {
            model.apply(["type": "finish", "status": "error", "answer": "The agent process exited (\(code))."])
        }
        let why = stderr.split(separator: "\n").suffix(3).joined(separator: "\n")
        guard session.restarts < 3 else {
            model.hostState = .failed(why.isEmpty ? "exit code \(code)" : why)
            return
        }
        session.restarts += 1
        DispatchQueue.main.asyncAfter(deadline: .now() + Double(session.restarts)) { [weak self, weak session] in
            if let session { self?.startHost(session) }
        }
    }

    private func wireModel(_ session: InfiniteSession) {
        let model = session.model
        model.send = { [weak session] message in session?.host.send(message) }
        session.shelf.availability = { [weak self, weak session] available in
            guard let self, let session else { return }
            session.host.send(["type": "desktop", "available": available && self.active === session])
            if !available { session.dismissWindows() }
        }
        session.host.onMessage = { [weak self, weak session] m in
            guard let self, let session, !session.closed else { return }
            switch m.str("type") {
            case "ready":
                session.restarts = 0
                session.host.send(["type": "desktop", "available": self.active === session && session.shelf.available])
            case "target":
                guard self.active === session && session.shelf.available else { return }
                if session.overlay == nil { session.overlay = OverlayController(model: session.model) }
            case "login_done":
                for other in self.workspace.sessions where other !== session {
                    other.model.sessionActive = false
                    other.host.send(["type": "accounts"])
                    other.host.send(["type": "providers"])
                }
            default: break
            }
            session.model.apply(m)
            if session.model.lastWasVoice {
                switch m.str("type") {
                case "approval": VoiceTiming.mark(.approval)
                case "ask": VoiceTiming.mark(.question)
                case "action": VoiceTiming.mark(.action)
                case "finish": VoiceTiming.mark(.result)
                case "error": VoiceTiming.mark(.failure)
                default: break
                }
            }
        }
        session.host.onExit = { [weak self, weak session] code, err in
            if let session { self?.hostExited(session, code, err) }
        }
        model.onRunStart = { [weak session] in
            if UserDefaults.standard.bool(forKey: "keepPanel") { session?.panel.yieldFocus() }
            else { session?.panel.dismiss() }
        }
        model.onFinish = { [weak self, weak session] in
            guard let self, let session, self.active === session else { return }
            self.notch.showResult()
        }
        model.onAttention = { [weak session] in
            guard let session, session.panel.isVisible else { return }
            if session.model.question != nil { session.model.replyFocusTick += 1 }
        }
        model.onNewInfinite = { [weak self, weak session] in
            guard let self, let session, self.active === session, !self.voice.active else { return }
            self.newSession()
        }
        model.onOpenSettings = { [weak session] in
            session?.panel.dismiss()
            session?.settings.show()
        }
    }

    // MARK: observation → windows and menu bar

    private func track() {
        withObservationTracking {
            _ = workspace.running
            _ = workspace.waiting
            _ = model.listening
        } onChange: { [weak self] in
            DispatchQueue.main.async { [weak self] in
                self?.syncIcon()
                self?.notch.position()
                self?.track()
            }
        }
    }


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

    private func syncIcon() {
        statusItem.button?.image = icon(phase: workspace.running > 0 || model.listening ? 1 : 0)
    }

    @objc private func statusClicked() {
        if NSApp.currentEvent?.type == .rightMouseUp || NSApp.currentEvent?.modifierFlags.contains(.control) == true {
            showMenu()
        } else {
            panel.toggle()
        }
    }

    private func showMenu() {
        let m = NSMenu()
        m.addItem(withTitle: "Open Infinite", action: #selector(openPanel), keyEquivalent: " ").keyEquivalentModifierMask = [.option]
        m.addItem(withTitle: "New Infinite", action: #selector(newSession), keyEquivalent: "n")
        m.addItem(withTitle: voice.enabled ? "Turn Off Hey Infinite" : "Enable Hey Infinite…", action: #selector(toggleWake), keyEquivalent: "")
        m.addItem(withTitle: notch.hidden ? "Show Notch" : "Hide Notch", action: #selector(toggleNotch), keyEquivalent: "")
        m.addItem(withTitle: notch.pinned ? "Follow Pointer" : "Pin Notch to Display", action: #selector(pinNotch), keyEquivalent: "")
        m.addItem(withTitle: "Center Infinite", action: #selector(recenter), keyEquivalent: "")
        m.addItem(withTitle: "Show Infinites", action: #selector(showNotch), keyEquivalent: "i")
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

    @objc private func openPanel() { open(active) }
    @objc private func toggleWake() {
        if voice.enabled { voice.setEnabled(false) } else { settings.show() }
    }
    @objc private func toggleNotch() { notch.toggleVisibility() }
    @objc private func pinNotch() { notch.togglePin() }
    @objc private func recenter() { notch.recenter() }
    @objc private func showNotch() { notch.expand() }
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
                        guard let self, !self.voice.active else { return }
                        self.heldForVoice = true
                        self.voice.begin(.hold)
                    }
                }
            }
        }
        hotkey?.onUp = { [weak self] in
            DispatchQueue.main.async {
                guard let self else { return }
                self.holdTimer?.invalidate()
                self.holdTimer = nil
                if self.heldForVoice {
                    self.heldForVoice = false
                    if self.voice.mode == .hold { self.voice.finish() }
                } else {
                    if self.voice.active { self.voice.cancel() }
                    else { self.panel.toggle() }
                }
            }
        }
    }

    private weak var voiceOwner: InfiniteSession?

    private func wireVoice() {
        voice.onChange = { [weak self] in self?.notch.position() }
        voice.onCapture = { [weak self] listening in
            guard let self else { return }
            if listening {
                self.notch.collapse()
                self.notch.summon()
                self.voiceOwner = self.active
                self.model.listening = true
            } else {
                self.voiceOwner?.model.listening = false
                self.voiceOwner = nil
            }
        }
        voice.onCommand = { [weak self] mode, text in
            guard let self else { return }
            if mode == .dictate || mode == .edit {
                self.model.insertDictation(text)
                if mode == .edit { self.open(self.active) }
                return
            }
            let action = SpokenAction(text)
            self.perform(action)
            switch action {
            case .request, .separate: break
            default: VoiceTiming.mark(.local)
            }
        }
    }

    private func toggleVoice() {
        if voice.active { voice.finish() }
        else if !model.isRunning { voice.begin(.dictate) }
    }

    /// Keep the original voice policy and never reinterpret speech as typed
    /// input. Cancel the pending launch if the user switches sessions.
    private func startSeparateTask(_ text: String) {
        guard !voice.active, voiceOwner == nil else { return }
        let session = makeSession()
        workspace.select(session)
        notch.collapse()
        Task { [weak self, weak session] in
            for _ in 0..<60 {
                guard let self, let session, !session.closed, self.active === session,
                      !self.quitting, !session.model.isRunning, !session.model.listening else { return }
                if session.model.hostState == .ready { self.perform(.request(text)); return }
                try? await Task.sleep(for: .milliseconds(50))
            }
            self?.voice.show("Couldn’t start a new Infinite. Check Settings.")
        }
    }

    private func perform(_ action: SpokenAction) {
        switch action {
        case .cancel: break
        case .mute: voice.setEnabled(false)
        case .stop:
            if model.isRunning { model.stop() } else { voice.show("No task running in \(active.label).") }
        case .sessions: notch.expand()
        case .create:
            workspace.select(makeSession())
            notch.expand()
        case .select(let number):
            guard let session = workspace.sessions.first(where: { $0.number == number }) else {
                voice.show("Infinite \(number) isn’t open.")
                return
            }
            workspace.select(session)
            notch.expand()
        case .compress:
            notch.expand()
            if active.shelf.available && !model.needsUser {
                notch.pick(active, windows: AXIsProcessTrusted())
            }
        case .restore:
            if !active.shelf.parked.isEmpty && !active.shelf.busy { active.shelf.change() }
            else { notch.expand() }
        case .type: open(active)
        case .settings: settings.show()
        case .separate(let task):
            startSeparateTask(task)
        case .request(let task):
            guard !model.isRunning else {
                VoiceTiming.mark(.busy)
                if workspace.canRunInParallel(task, enabled: UserDefaults.standard.bool(forKey: "parallelVoice")) {
                    startSeparateTask(task)
                    return
                }
                voice.offerSeparateTask(task) { [weak self] in
                    self?.startSeparateTask(task)
                }
                return
            }
            guard model.hostState == .ready, model.selectedProvider != nil else {
                voice.show("Agent unavailable. Check Settings.")
                return
            }
            model.submit(spoken: task)
            if let error = model.error { voice.show(error) }
            else if model.isRunning { VoiceTiming.mark(.submitted) }
        }
    }

    // MARK: scripting hooks (used for demos and visual checks)

    /// Dev/screenshot hook: once the current run finishes, send `task` as a follow-up turn.
    private func followUp(_ task: String, session: InfiniteSession) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            guard let self, self.active === session else { return }
            if session.model.canFollowUp {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) {
                    guard self.active === session else { return }
                    session.model.draft = task
                    session.model.submit()
                }
            } else {
                self.followUp(task, session: session)
            }
        }
    }

    private func handleLaunchArguments() {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--check-displays"), i + 1 < args.count {
            let token = args[i + 1]
            Task { await DisplayCheck.run(notch: self.notch, token: token) }
        }
        if args.contains("--permission-status") {
            Task {
                try? await Task.sleep(for: .seconds(2))
                model.refreshPermissions()
                let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown"
                print("Build=\(build) Accessibility=\(model.axTrusted) Microphone=\(model.microphoneGranted) HandsFree=\(voice.armed)")
                fflush(stdout)
                if !model.axTrusted || !model.microphoneGranted { settings.show() }
            }
        }
        if args.contains("--accessibility") {
            Permissions.requestAccessibility()
            Task {
                for _ in 0..<120 {
                    let granted = AXIsProcessTrusted()
                    if granted {
                        workspace.sessions.forEach { $0.model.refreshPermissions() }
                        print("Infinite Accessibility granted")
                        fflush(stdout)
                        return
                    }
                    try? await Task.sleep(for: .seconds(1))
                }
                print("Infinite Accessibility still pending")
                fflush(stdout)
            }
        }
        if args.contains("--notch") { notch.expand() }
        if let i = args.firstIndex(of: "--provider"), i + 1 < args.count { model.provider = args[i + 1] }
        if let i = args.firstIndex(of: "--pace"), i + 1 < args.count { model.demoPace = Double(args[i + 1]) }
        if let i = args.firstIndex(of: "--run"), i + 1 < args.count {
            let task = args[i + 1]
            waitForHost { [weak self] in
                if task == "demo" {
                    self?.model.runDemo()
                } else {
                    self?.model.draft = task
                    self?.model.submit()
                }
                if let self, let j = args.firstIndex(of: "--follow"), j + 1 < args.count {
                    self.followUp(args[j + 1], session: self.active)
                }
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
