import AppKit
import AVFoundation
import Observation

// MARK: - Wire helpers

typealias JSON = [String: Any]

extension Dictionary where Key == String, Value == Any {
    func int(_ k: String) -> Int { (self[k] as? NSNumber)?.intValue ?? 0 }
    func dbl(_ k: String) -> Double? { (self[k] as? NSNumber)?.doubleValue }
    func str(_ k: String) -> String { self[k] as? String ?? "" }
    func bool(_ k: String) -> Bool { (self[k] as? NSNumber)?.boolValue ?? false }
    func obj(_ k: String) -> JSON { self[k] as? JSON ?? [:] }
}

struct Usage: Equatable {
    var input = 0, output = 0, cacheRead = 0, cacheWrite = 0

    init() {}
    init(_ d: JSON) {
        input = d.int("input"); output = d.int("output")
        cacheRead = d.int("cache_read"); cacheWrite = d.int("cache_write")
    }
    var prompt: Int { input + cacheRead + cacheWrite }
    var cachedShare: Double { prompt > 0 ? Double(cacheRead) / Double(prompt) : 0 }
}

// MARK: - Run timeline

/// What kind of tool a command uses, for its icon: the run reads as shell / files / apps / web at a glance.
enum ToolKind {
    static func icon(_ command: String) -> String {
        let c = command.trimmingCharacters(in: .whitespaces)
        let head = c.split(separator: " ", maxSplits: 2).map(String.init)
        let w0 = head.first ?? "", w1 = head.count > 1 ? head[1] : ""
        if c.hasPrefix("$") { return "terminal" }
        switch w0 {
        case "read": return "doc.text"
        case "grep": return "magnifyingglass"
        case "ls": return "folder"
        case "write": return "doc.badge.plus"
        case "edit": return "pencil"
        case "term": return w1 == "open" ? "rectangle.badge.plus" : "rectangle.dashed.and.paperclip"
        case "sdef": return "book.closed"
        case "osa", "jxa": return "applescript"
        case "shortcuts": return "square.2.layers.3d"
        case "clip": return "doc.on.clipboard"
        case "ax": return w1 == "tree" || w1 == "find" || w1 == "read" ? "list.bullet.indent" : "cursorarrow.click.2"
        case "web": return "globe"
        case "screen": return w1 == "ocr" ? "text.viewfinder" : "camera.viewfinder"
        case "use": return "shippingbox"
        default: return "chevron.right"
        }
    }
}

/// An earlier turn of the current session, collapsed above the live one.
struct PastTurn: Identifiable, Equatable {
    let id: Int
    let task: String
    let answer: String
    let status: String
    let calls: Int
    let tokens: Int
    let cachedShare: Double
}

struct ActionRow: Identifiable, Equatable {
    enum State { case running, ok, failed }
    let id: String
    let index: Int
    let command: String
    var state: State = .running
    var text = ""
    var verified = false
    var route = ""
    var tokens = 0
    var raw = 0

    var title: String { command.split(separator: "\n", omittingEmptySubsequences: false).first.map(String.init) ?? command }
    var saved: Double { raw > tokens && raw > 0 ? 1 - Double(tokens) / Double(raw) : 0 }
}

struct StepRow: Identifiable, Equatable {
    let id: Int
    var replay = false
    var replayName = ""
    var actions: [ActionRow] = []
    var usage: Usage?
    var latency = 0.0
    var firstToken = 0.0
    var stop = ""
    var tail = ""
    var notes: [String] = []
    var context = 0
    var finished = false
    var model = ""
    var escalation = ""  // "haiku → sonnet" when the cascade switched models after this step
    var cutEarly: Bool { stop == "aborted" }
}

struct Approval: Identifiable, Equatable {
    let id: Int
    let command: String
    let reason: String
}

struct ProviderInfo: Identifiable, Equatable {
    let id: String
    let label: String
    let model: String
    var ready: Bool
    let local: Bool
    let keyEnv: String?
    var note: String
    var account: String? = nil      // chatgpt | openrouter | github: connect instead of pasting a key
    var subscription = false
    var connected = false
}

struct AccountInfo: Identifiable, Equatable {
    let id: String
    let label: String
    let kind: String     // subscription | account
    let detail: String
    var connected: Bool
    var who: String
}

struct RunSummary: Identifiable, Equatable {
    let id: String
    let task: String
    let status: String
    let steps: Int
    let prompt: Int
    let cached: Int
    let output: Int
    let rawObs: Int
    let sentObs: Int
    let cost: Double?
    let date: Date?
    let provider: String
}

struct Target: Equatable {
    let id: Int
    let kind: String   // ax | point
    let verb: String
    let rect: CGRect   // global, top-left origin, points
    let label: String
}

// MARK: - App model

@MainActor
@Observable
final class AppModel {
    enum Phase: Equatable { case idle, running, finished }
    enum HostState: Equatable { case starting, ready, failed(String) }

    // host
    var hostState: HostState = .starting
    var version = ""
    var providers: [ProviderInfo] = []
    var microphoneGranted = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    var axTrusted = AXIsProcessTrusted()
    var screenTrusted = CGPreflightScreenCaptureAccess()

    // composer
    @ObservationIgnored private var dictating = false
    var draft = "" {
        didSet { if oldValue.isEmpty && !draft.isEmpty && !dictating { prepare() } }
    }

    func insertDictation(_ text: String) {
        guard !isRunning else { return }
        dictating = true
        defer { dictating = false }
        draft += (draft.isEmpty ? "" : " ") + text
        focusTick += 1
    }
    /// The app the user was in when they summoned the panel (the panel never activates, so it stays frontmost).
    @ObservationIgnored var contextPID: Int32 = 0
    var listening = false
    var showHistory = false
    init(provider: String = UserDefaults.standard.string(forKey: "provider") ?? "") {
        self.provider = provider
    }

    var provider: String {
        didSet { if oldValue != provider { sessionActive = false }; UserDefaults.standard.set(provider, forKey: "provider") }
    }
    var mode: String = UserDefaults.standard.string(forKey: "mode") ?? "auto" {
        didSet { UserDefaults.standard.set(mode, forKey: "mode") }
    }
    var workdir: String = UserDefaults.standard.string(forKey: "workdir") ?? NSHomeDirectory() {
        didSet { UserDefaults.standard.set(workdir, forKey: "workdir") }
    }
    var keyed: Set<String> = Keychain.providersWithKeys()
    var accounts: [AccountInfo] = []
    var refused: [String: String] = [:]
    /// Label of the account whose browser sign-in is in progress.
    var loginPending: String?
    var accountError = ""
    var modelChoices: [String: String] = [:]
    var runProvider = ""
    var estimated = false
    var receipt: Receipt {
        Receipt(provider: runProvider, steps: steps.filter { !$0.replay }.count,
                verified: steps.flatMap(\.actions).filter(\.verified).count, estimated: estimated)
    }

    // run
    var phase: Phase = .idle
    var runTask = ""
    var runID = ""
    var runModel = ""
    var steps: [StepRow] = []
    var streaming = ""
    var approvals: [Approval] = []
    var question: String?
    var reply = ""
    var status = ""
    var answer = ""
    var totals = Usage()
    var cost: Double?
    var keptRaw = 0
    var keptSent = 0
    var savedMacro = ""
    var replayed = false
    var startedAt: Date?
    var finishedAt: Date?
    var desktopWait = ""
    var currentAction = ""
    var target: Target?
    var error: String?
    var recent: [RunSummary] = []
    var expanded: Set<String> = []
    var contextApp = ""
    var contextTokens = 0
    var contextDetail = false
    var firstActionAt: Date?
    var warmMs: Int?
    // session (follow-ups reuse the agent's history and the provider's prompt cache)
    var previous: [PastTurn] = []
    var sessionActive = false
    var turn = 1
    var escalatedTo = ""

    // view signals
    var scrollTick = 0
    var focusTick = 0
    var replyFocusTick = 0

    // wiring (set by AppDelegate)
    @ObservationIgnored var send: (JSON) -> Void = { _ in }
    @ObservationIgnored var onRunStart: () -> Void = {}
    @ObservationIgnored var onAttention: () -> Void = {}
    @ObservationIgnored var onFinish: () -> Void = {}
    @ObservationIgnored var onOpenSettings: () -> Void = {}
    @ObservationIgnored var onNewInfinite: () -> Void = {}
    @ObservationIgnored private var targetSeq = 0
    @ObservationIgnored var demoPace: Double?

    // MARK: derived

    var isRunning: Bool { phase == .running }
    var hasRun: Bool { !runTask.isEmpty || !steps.isEmpty }
    var needsUser: Bool { question != nil || !approvals.isEmpty }
    var permissionsOK: Bool { axTrusted }
    /// "Later" on the Accessibility banner: stop asking until the user opens Settings.
    var axBannerDismissed = UserDefaults.standard.bool(forKey: "axBannerDismissed") {
        didSet { UserDefaults.standard.set(axBannerDismissed, forKey: "axBannerDismissed") }
    }
    var showsAXBanner: Bool { !axTrusted && !axBannerDismissed }
    var currentStep: Int { steps.last(where: { !$0.replay })?.id ?? 0 }
    var kept: Int { max(0, keptRaw - keptSent) }
    var keptShare: Double { keptRaw > 0 ? Double(kept) / Double(keptRaw) : 0 }
    /// Enter now continues the conversation instead of starting over.
    var canFollowUp: Bool {
        phase == .finished && sessionActive && hostState == .ready
            && (runProvider != "demo" || selectedProvider?.id == "demo")
    }

    var selectedProvider: ProviderInfo? {
        providers.first { $0.id == provider } ?? providers.first { $0.id == defaultProvider }
    }

    var defaultProvider: String {
        providers.contains(where: { $0.id == "native" && $0.ready }) ? "native" : "demo"
    }

    /// The live "typing" line: the command the model is writing right now, before it runs.
    var typing: String {
        guard isRunning, let nl = streaming.lastIndex(of: "\n").map({ streaming.index(after: $0) }) ?? streaming.indices.first
        else { return "" }
        let line = streaming[nl...].trimmingCharacters(in: .whitespaces)
        if line.hasPrefix("#") || needsUser { return "" }
        if let last = steps.last?.actions.last, last.title == line { return "" }  // already running
        return line
    }

    /// Enter → first command running: the number streaming + prewarm + glance exist to shrink.
    var firstAction: TimeInterval? {
        guard let s = startedAt, let f = firstActionAt else { return nil }
        return f.timeIntervalSince(s)
    }

    var elapsed: TimeInterval {
        guard let s = startedAt else { return 0 }
        return (finishedAt ?? Date()).timeIntervalSince(s)
    }

    // MARK: actions

    func refreshPermissions() {
        microphoneGranted = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
        axTrusted = AXIsProcessTrusted()
        screenTrusted = CGPreflightScreenCaptureAccess()
    }

    private(set) var lastWasVoice = false

    func submit(spoken: String? = nil) {
        submit(spoken: spoken, demo: false)
    }

    /// A sample should neither replace the draft nor change the shared account.
    func runDemo() {
        submit(spoken: nil, demo: true)
    }

    private func submit(spoken: String?, demo: Bool) {
        let voice = spoken != nil
        let task = demo ? "" : (spoken ?? draft).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !isRunning, hostState == .ready else { return }
        let pid = demo ? "demo" : (selectedProvider?.id ?? "demo")
        guard !task.isEmpty || pid == "demo" else { return }
        if let p = selectedProvider, !p.ready, pid != "demo" {
            error = p.keyEnv.map { "\(p.label) needs an API key — add it in Settings (or export \($0))." }
                ?? "\(p.label) isn't running on this Mac."
            return
        }
        let follow = canFollowUp && lastWasVoice == voice && !task.isEmpty
        lastWasVoice = voice
        if follow {
            previous.append(PastTurn(id: turn, task: runTask, answer: answer, status: status,
                                     calls: receipt.calls, tokens: totals.prompt + totals.output,
                                     cachedShare: totals.cachedShare))
            turn += 1
        } else {
            previous = []
            turn = 1
        }
        reset()
        showHistory = false
        runTask = task.isEmpty ? "Demo: investigate last night's incident logs" : task
        phase = .running
        startedAt = Date()
        if demo { runProvider = "demo" }
        var msg = message("start", providerID: pid)
        msg["task"] = task
        if follow { msg["follow_up"] = true }
        if !demo && (voice || mode == "auto") {
            msg["hands_off_navigation"] = UserDefaults.standard.bool(forKey: "handsOffNavigation")
        }
        if voice {
            msg["mode"] = "confirm"
            msg["allow_code"] = false
            msg["allow_pointer"] = false
            msg.removeValue(forKey: "context_pid")
        } else if !demo { draft = "" }
        send(msg)
        onRunStart()
    }

    private func message(_ type: String, providerID: String? = nil) -> JSON {
        let pid = providerID ?? selectedProvider?.id ?? "demo"
        var msg: JSON = ["type": type, "provider": pid, "mode": mode, "cwd": workdir, "cache_ttl": "5m"]
        msg["allow_code"] = UserDefaults.standard.bool(forKey: "allowCode")
        msg["allow_pointer"] = UserDefaults.standard.bool(forKey: "allowPointer")
        if UserDefaults.standard.bool(forKey: "shareWindow") && contextPID > 0 && pid != "demo" && pid != "native" { msg["context_pid"] = Int(contextPID) }
        if pid == "demo", let pace = demoPace { msg["pace"] = pace }
        if Keychain.providers.contains(pid), let key = Keychain.get(pid) { msg["api_key"] = key }
        if let m = UserDefaults.standard.string(forKey: "model.\(pid)"), !m.isEmpty { msg["model"] = m }
        if !["demo", "native", "chatgpt"].contains(pid), let strong = UserDefaults.standard.string(forKey: "cascade.\(pid)"), !strong.isEmpty {
            msg["cascade"] = strong
        }
        let cap = UserDefaults.standard.double(forKey: "maxCost")
        if cap > 0 && pid != "chatgpt" && pid != "native" && pid != "demo" { msg["max_cost"] = cap }
        return msg
    }

    /// First keystroke: build the run, read the frontmost app and warm the model now,
    /// so Enter goes straight to the first token.
    func prepare() {
        guard !isRunning, hostState == .ready, selectedProvider?.ready == true else { return }
        send(message("prepare"))
    }

    func stop() { if isRunning { send(["type": "stop"]) } }

    // Only offer one-click review when the whole action fits the label.
    // Bind displayed text to an exact native command and destination.
    var voiceReview: (approval: Approval, title: String)? {
        guard isRunning, lastWasVoice, runProvider == "native", !runID.isEmpty,
              approvals.count == 1, let a = approvals.first, a.reason == "foreground" else { return nil }
        if a.command == "chrome open https://www.linkedin.com/in/me/" {
            return (a, "Open your LinkedIn profile in Chrome?")
        }
        let lines = a.command.components(separatedBy: "\n")
        guard lines.count == 3, lines[1].hasPrefix("Search for “"), lines[1].hasSuffix("”") else { return nil }
        let query = String(lines[1].dropFirst("Search for “".count).dropLast())
        let safe = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-._~"))
        guard (1...42).contains(query.count), query.contains(where: { $0.isLetter || $0.isNumber }),
              query.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || " .-".contains($0)) }),
              let encoded = query.addingPercentEncoding(withAllowedCharacters: safe) else { return nil }
        for (name, host) in [("Google News", "news.google.com"), ("Google Search", "www.google.com")] {
            if lines[0] == "Open \(name) in your default browser",
               lines[2] == "https://\(host)/search?q=\(encoded)" {
                return (a, "Open \(name) in your default browser?\n“\(query)”")
            }
        }
        return nil
    }

    func decideVoiceReview(_ approval: Approval, run: String, allow: Bool) {
        guard !listening, runID == run, voiceReview?.approval == approval else { return }
        approve(approval, allow)
    }

    func approve(_ a: Approval, _ allow: Bool) {
        send(["type": "approve", "id": a.id, "allow": allow])
        approvals.removeAll { $0.id == a.id }
    }

    func sendReply() {
        let text = reply.trimmingCharacters(in: .whitespacesAndNewlines)
        guard question != nil, !text.isEmpty else { return }
        send(["type": "answer", "text": text])
        question = nil
        reply = ""
        bump()
    }

    func clearRun() {
        guard !isRunning else { return }
        if sessionActive { send(["type": "reset"]) }
        reset()
        previous = []
        turn = 1
        sessionActive = false
        phase = .idle
        focusTick += 1
    }

    func reuse(_ r: RunSummary) {
        draft = r.task
        focusTick += 1
    }

    func toggle(_ a: ActionRow) {
        if expanded.contains(a.id) { expanded.remove(a.id) } else { expanded.insert(a.id) }
    }

    private func reset() {
        runProvider = ""; estimated = false
        runTask = ""; runID = ""; runModel = ""; steps = []; streaming = ""; approvals = []; question = nil
        reply = ""; status = ""; answer = ""; totals = Usage(); cost = nil; keptRaw = 0; keptSent = 0
        savedMacro = ""; replayed = false; startedAt = nil; finishedAt = nil; currentAction = ""
        target = nil; error = nil; expanded = []
        contextApp = ""; contextTokens = 0; contextDetail = false; firstActionAt = nil; escalatedTo = ""
    }

    private func bump() { scrollTick &+= 1 }

    // MARK: protocol

    func apply(_ m: JSON) {
        switch m.str("type") {
        case "ready":
            hostState = .ready
            version = m.str("version")
            setProviders(m["providers"])
            send(["type": "runs", "n": 8])
            send(["type": "accounts"])
        case "providers":
            setProviders(m["providers"])
        case "accounts":
            accounts = ((m["accounts"] as? [JSON]) ?? []).map {
                AccountInfo(id: $0.str("id"), label: $0.str("label"), kind: $0.str("kind"), detail: $0.str("detail"),
                            connected: $0.bool("connected"), who: $0.str("who"))
            }
            refused = (m["refused"] as? [String: String]) ?? [:]
            if accounts.contains(where: { $0.id == "chatgpt" && $0.connected }) {
                send(["type": "models"])
            } else { modelChoices = [:] }
        case "models":
            guard accounts.contains(where: { $0.id == "chatgpt" && $0.connected }) else { return }
            modelChoices = [:]
            for row in (m["choices"] as? [JSON]) ?? [] { modelChoices[row.str("id")] = row.str("label") }
            accountError = m.str("error")
        case "login_url":
            if let url = URL(string: m.str("url")) { NSWorkspace.shared.open(url) }
        case "login_done":
            loginPending = nil
            accountError = m.str("error")
            sessionActive = false
            if m.bool("ok") {
                let id = m.str("account")
                if !m.bool("disconnect") { provider = id } else if provider == id { provider = "native" }
            } else {
                error = m.str("error")
            }
        case "start":
            runProvider = m.str("provider")
            runID = m.str("run"); runModel = m.str("model")
            phase = .running
        case "macro":
            replayed = true
            steps.append(StepRow(id: 0, replay: true, replayName: m.str("name")))
            bump()
        case "step":
            steps.append(StepRow(id: m.int("n"), context: m.int("context")))
            streaming = ""
            bump()
        case "delta":
            streaming += m.str("text")
            if streaming.count > 600 { streaming = String(streaming.suffix(400)) }
        case "context":
            contextApp = m.str("app"); contextTokens = m.int("tokens"); contextDetail = m.bool("detail")
        case "prewarmed":
            if m.bool("ok") { warmMs = m.int("ms") }
        case "permissions":
            refreshPermissions()
        case "action":
            if firstActionAt == nil { firstActionAt = Date() }
            if steps.isEmpty { steps.append(StepRow(id: 1)) }
            let i = steps.count - 1
            let idx = m.int("index")
            steps[i].actions.append(ActionRow(id: "\(steps[i].id)-\(idx)", index: idx, command: m.str("command")))
            currentAction = steps[i].actions.last?.title ?? ""
            bump()
        case "route":
            if let i = steps.indices.last, let j = steps[i].actions.indices.last {
                steps[i].actions[j].route = m.str("route")
            }
        case "result", "replay":
            guard let i = steps.indices.last,
                  let j = steps[i].actions.lastIndex(where: { $0.index == m.int("index") }) else { return }
            let ok = m.bool("ok")
            let tok = m["tokens"] == nil ? Tokens.estimate(m.str("text")) : m.int("tokens")
            let raw = max(m.int("raw_tokens"), tok)
            steps[i].actions[j].state = ok ? .ok : .failed
            steps[i].actions[j].verified = m.bool("verified")
            steps[i].actions[j].text = m.str("text")
            steps[i].actions[j].tokens = tok
            steps[i].actions[j].raw = raw
            keptRaw += raw; keptSent += tok
            bump()
        case "step_end":
            guard let i = steps.indices.last else { return }
            steps[i].usage = Usage(m.obj("usage"))
            steps[i].latency = m.dbl("latency") ?? 0
            steps[i].firstToken = m.dbl("first_token") ?? 0
            steps[i].stop = m.str("stop")
            steps[i].tail = m.str("tail")
            steps[i].notes = (m["notes"] as? [String]) ?? []
            steps[i].model = m.str("model")
            runModel = steps[i].model
            steps[i].finished = true
            totals = Usage(m.obj("totals"))
            cost = m.dbl("cost")
            streaming = ""
            bump()
        case "escalate":
            escalatedTo = m.str("to")
            runModel = m.str("to")
            if let i = steps.indices.last {
                steps[i].escalation = "\(Fmt.model(m.str("from"))) → \(Fmt.model(m.str("to")))"
            }
            bump()
        case "session":
            sessionActive = m.bool("active")
        case "compact":
            if let i = steps.indices.last {
                steps[i].notes.append("context compacted \(Fmt.tok(m.int("before"))) → \(Fmt.tok(m.int("after"))) tokens")
            }
        case "ask":
            question = m.str("question")
            replyFocusTick += 1
            bump()
            onAttention()
        case "desktop_wait":
            desktopWait = m.str("operation")
        case "approval":
            approvals.append(Approval(id: m.int("id"), command: m.str("command"), reason: m.str("reason")))
            bump()
            onAttention()
        case "approval_done":
            approvals.removeAll { $0.id == m.int("id") }
        case "target":
            targetSeq += 1
            let t = Target(id: targetSeq, kind: m.str("kind"), verb: m.str("verb"),
                           rect: CGRect(x: m.dbl("x") ?? 0, y: m.dbl("y") ?? 0, width: m.dbl("w") ?? 0, height: m.dbl("h") ?? 0),
                           label: m.str("label"))
            target = t
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) { [weak self] in
                if self?.target?.id == t.id { self?.target = nil }
            }
        case "macro_saved":
            savedMacro = m.str("name")
        case "finish":
            estimated = m.obj("usage").bool("estimated")
            if runProvider == "native", !steps.isEmpty { steps[0].finished = true }
            status = m.str("status")
            answer = m.str("answer")
            if m["usage"] != nil { totals = Usage(m.obj("usage")) }
            if m["cost"] != nil { cost = m.dbl("cost") }
            finish()
        case "idle":
            sessionActive = m.bool("session")
            if phase == .running { finish() }
            send(["type": "runs", "n": 8])
        case "runs":
            recent = ((m["runs"] as? [JSON]) ?? []).map {
                RunSummary(id: $0.str("id"), task: $0.str("task"), status: $0.str("status"), steps: $0.int("steps"),
                           prompt: $0.int("prompt"), cached: $0.int("cached"), output: $0.int("output"),
                           rawObs: $0.int("raw_obs"), sentObs: $0.int("sent_obs"), cost: $0.dbl("cost"),
                           date: $0.dbl("t").map { Date(timeIntervalSince1970: $0) }, provider: $0.str("provider"))
            }
        case "error":
            error = m.str("message")
            if phase == .running && steps.isEmpty { phase = .idle; runTask = ""; startedAt = nil }
            bump()
        default:
            break
        }
    }

    private func finish() {
        guard phase == .running else { return }
        phase = .finished
        desktopWait = ""
        finishedAt = Date()
        currentAction = ""
        approvals = []
        question = nil
        streaming = ""
        if status.isEmpty { status = "error" }
        bump()
        onFinish()
    }

    private func setProviders(_ raw: Any?) {
        guard let list = raw as? [JSON] else { return }
        keyed = Keychain.providersWithKeys()
        providers = list.map {
            let id = $0.str("id")
            let hasKey = keyed.contains(id)
            return ProviderInfo(id: id, label: $0.str("label"), model: UserDefaults.standard.string(forKey: "model.\(id)").flatMap { $0.isEmpty ? nil : $0 } ?? $0.str("model"),
                                ready: $0.bool("ready") || hasKey, local: $0.bool("local"),
                                keyEnv: $0["key_env"] as? String, note: hasKey ? "" : $0.str("note"),
                                account: $0["account"] as? String, subscription: $0.bool("subscription"),
                                connected: $0.bool("connected"))
        }
        if provider.isEmpty || !providers.contains(where: { $0.id == provider }) { provider = defaultProvider }
    }

    func connect(_ account: String, new: Bool = false) {
        accountError = ""
        loginPending = accounts.first { $0.id == account }?.label ?? account.capitalized
        error = nil
        send(["type": "login", "account": account, "new": new])
    }

    func disconnect(_ account: String) {
        loginPending = accounts.first { $0.id == account }?.label
        send(["type": "logout", "account": account])
    }

    func keysChanged() {
        keyed = Keychain.providersWithKeys()
        send(["type": "providers"])  // host re-probes; setProviders merges the keychain state
    }
}

enum Tokens {
    static func estimate(_ s: String) -> Int { max(1, Int(Double(s.utf8.count) / 3.6)) }
}
