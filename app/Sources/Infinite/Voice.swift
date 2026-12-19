import Foundation
import Observation

/// Short opt-in timing trace. No audio, transcript, application names or answers.
enum VoiceTiming {
    enum Event: String {
        case armed, listening, flush, finalized, missed, local, submitted, busy
        case approval, question, action, result, failure
    }
    private static let until: ContinuousClock.Instant? = CommandLine.arguments.contains("--voice-timing")
        ? .now.advanced(by: .seconds(1200)) : nil

    static func mark(_ event: Event, silence: Duration? = nil) {
        guard let until, ContinuousClock.now < until else { return }
        let delay = silence.map { " quiet=\($0)" } ?? ""
        print("VOICE \(Date().timeIntervalSince1970) \(event.rawValue)\(delay)")
        fflush(stdout)
    }
}

/// A volatile hypothesis replaces, never appends to, its previous revision.
/// Keep no pre-wake transcript, even for a long-running stream.
struct VoiceGate {
    private static let wake = try! NSRegularExpression(pattern: #"(?i)^[\s\p{P}]*hey[\s,\-–—.!?]+infinite\b[\s,.:!?–—-]*"#)
    // Apple's progressive decoder sometimes repeats a letter in the wake
    // word. Permit only a visual preview until the exact final arrives.
    private static let preview = try! NSRegularExpression(pattern: #"(?i)^[\s\p{P}]*hey[\s,\-–—.!?]+i+n+f+i+n+i+t+e+\b"#)
    private let manual: Bool
    private var accepted: Bool
    enum Control { case cancel, mute, send }
    private(set) var latestControl: Control?
    private var committed = ""
    private var pending = ""
    private(set) var unresolved = false
    private(set) var beforeControl: String?
    private(set) var awake: Bool

    init(manual: Bool) {
        self.manual = manual
        accepted = manual
        awake = manual
    }

    var text: String { [committed, pending].filter { !$0.isEmpty }.joined(separator: " ") }
    var command: String? { accepted && !unresolved && !committed.isEmpty ? committed : nil }

    /// A correction may arrive in the same utterance, or as a new segment
    /// while the analyzer is flushing. Never match a phrase in mid-sentence.
    static func control(_ segment: String) -> Control? {
        let punctuation = CharacterSet.punctuationCharacters.union(.whitespacesAndNewlines)
        let words = segment.lowercased().trimmingCharacters(in: punctuation)
        if words == "send it" { return .send }
        let tail = words.split(whereSeparator: { ".!?,…".contains($0) }).last
        switch tail?.trimmingCharacters(in: .whitespacesAndNewlines) {
        case "cancel", "cancel that", "never mind", "nevermind", "forget it": return .cancel
        case "stop listening", "turn off hey infinite": return .mute
        default: return nil
        }
    }

    mutating func receive(_ segment: String, final: Bool) {
        var value = segment.trimmingCharacters(in: .whitespacesAndNewlines)
        if !accepted {
            guard let match = Self.wake.firstMatch(in: value, range: NSRange(value.startIndex..., in: value)),
                  let prefix = Range(match.range, in: value) else {
                awake = !final && Self.preview.firstMatch(in: value, range: NSRange(value.startIndex..., in: value)) != nil
                pending = ""
                return
            }
            value.removeSubrange(prefix)
            awake = true
            accepted = final
        }
        // Dictation sometimes finalizes the wake phrase alone and starts
        // the next segment with its comma. Preserve manual punctuation.
        if !manual && committed.isEmpty {
            value = String(value.drop(while: { $0.isWhitespace || ",:;".contains($0) }))
        }
        // An empty revision cannot validate a previously heard partial.
        // Otherwise "move the file [not to Downloads]" can send only the prefix.
        if !value.isEmpty { unresolved = !final }
        latestControl = final ? Self.control(value) : nil
        beforeControl = latestControl == nil ? nil : committed
        pending = value
        if final {
            committed = text
            pending = ""
        }
    }
}

enum SpokenAction: Equatable {
    case cancel, mute, stop, sessions, create, select(Int), compress, restore, type, settings
    case request(String), separate(String)

    private static let separatePrefix = try! NSRegularExpression(
        pattern: #"(?i)^\s*(?:please[,\s]+)?(?:in a new (?:infinite|session)|(?:start|open) a new (?:infinite|session)[,.\s]+and)[,.\s]+"#
    )

    init(_ text: String) {
        if let match = Self.separatePrefix.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
           let prefix = Range(match.range, in: text) {
            let command = String(text[prefix.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
            // Never reinterpret an approval, cancellation or other local control
            // as a task. Preserve the case and punctuation of actual requests.
            if command.isEmpty { self = .create }
            else if case .request = Self(plain: command) { self = .separate(command) }
            else { self = .cancel }
        } else { self.init(plain: text) }
    }

    private init(plain text: String) {
        var words = text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
        if words.first == "please" { words.removeFirst() }
        if words.last == "please" { words.removeLast() }
        // Match the entire instruction. "Show me my sessions in Chrome"
        // is an agent task. A polite local request costs no provider turn.
        var local = words[...]
        if local.prefix(2) == ["can", "you"] || local.prefix(2) == ["could", "you"] {
            local = local.dropFirst(2)
            if local.first == "please" { local = local.dropFirst() }
        }
        if local.prefix(2) == ["show", "me"] { local.remove(at: local.startIndex + 1) }
        switch local.joined(separator: " ") {
        case "show sessions", "show my sessions", "show all sessions", "show all my sessions",
             "show infinites", "show my infinites", "show all infinites", "show all my infinites",
             "list sessions", "list my sessions", "open sessions", "open my sessions",
             "open notch", "open the notch", "show notch", "show the notch":
            self = .sessions
            return
        case "compress windows", "compress my windows", "minimize windows", "minimize my windows",
             "tuck away windows", "tuck away my windows", "tuck my windows away":
            self = .compress
            return
        case "pull out", "restore windows", "restore my windows", "pull out my windows",
             "pull my windows out", "bring my windows back", "bring back my windows":
            self = .restore
            return
        default: break
        }
        switch words.joined(separator: " ") {
        case "", "cancel", "cancel that", "forget it", "never mind", "nevermind",
             "yes", "approve", "allow", "confirm", "no": self = .cancel
        case "mute", "stop listening", "turn off hey infinite": self = .mute
        case "stop", "stop task", "stop working": self = .stop
        case "new infinite", "start a new infinite", "new session", "start a new session",
             "in a new infinite", "in a new session": self = .create
        case "type", "open keyboard": self = .type
        case "settings", "open settings": self = .settings
        default:
            let names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
            if words.count == 4, words.prefix(2) == ["switch", "to"],
               ["infinite", "session"].contains(words[2]),
               let number = Int(words[3]) ?? names.firstIndex(of: words[3]) {
                self = .select(number)
            } else { self = .request(text) }
        }
    }
}

@MainActor @Observable
final class Voice {
    enum Mode { case wake, hold, dictate, speak, edit, micCheck }
    enum Endpoint: String, CaseIterable {
        case automatic = "Automatic"
        case pause = "After 4 seconds"
        case explicit = "Until I send"

        /// The recognizer can mark a segment final in the middle of a
        /// sentence. Give connecting words and fillers extra thinking time.
        static let previewQuiet = Duration.milliseconds(700)
        static let navigationQuiet = Duration.milliseconds(1100)

        func quietTime(for transcript: String, final: Bool) -> Duration? {
            let words = transcript.lowercased().split { !$0.isLetter && !$0.isNumber }
            guard let last = words.last, self != .explicit else { return nil }
            if self == .pause { return .seconds(4) }
            switch last {
            case "and", "then", "or", "but", "with", "the", "a", "an", "from", "on",
                 "for", "of", "at", "if", "to", "into", "about", "uh", "um", "also", "so",
                 "because", "while", "until", "unless", "without", "between", "before", "after", "except",
                 "my", "your", "our", "their", "find", "show", "search", "open", "using", "called":
                return .seconds(4.5)
            default:
                if transcript.last == "," || transcript.last == "…" || transcript.hasSuffix("...")
                    || transcript.last == ":" || transcript.last == "—" { return .seconds(3.5) }
                // Local navigation is reversible. Flush a stable hypothesis
                // early, then require the same intent in the decoder final.
                if !final {
                    switch SpokenAction(transcript) {
                    case .sessions, .compress: return Self.previewQuiet
                    default: break
                    }
                }
                // A complete navigation request with a target, e.g. "open
                // [browser] and find [item]". Preserve pauses at "and find my".
                if words.first == "open", let i = words.lastIndex(of: "and"),
                   words.count > i + 2, ["find", "open", "show"].contains(words[i + 1]) {
                    return Self.navigationQuiet
                }
                // Give explicit navigation a shorter tail after a search
                // topic. Only the final transcript reaches the navigation gate.
                if let news = words.firstIndex(of: "news"), news >= 1,
                   words[..<news].contains("open"), words.count >= news + 4,
                   ["about", "on"].contains(words[news + 1]) {
                    return Self.navigationQuiet
                }
                if !final { return .milliseconds((3...5).contains(words.count) ? 1950 : 2450) }
                // A longer request is more likely to have another clause.
                return .milliseconds((3...5).contains(words.count) ? 1650 : 2450)
            }
        }
    }
    enum Recognition: String, CaseIterable {
        case transcription = "Long-form speech"
        case dictation = "Quick dictation"
    }
    var endpoint: Endpoint {
        didSet { defaults.set(endpoint.rawValue, forKey: "speechEndpoint") }
    }
    var recognition: Recognition {
        didSet {
            defaults.set(recognition.rawValue, forKey: "speechRecognition")
            if armed { begin(.wake) }
        }
    }
    static let shared = Voice()
    private(set) var enabled = false
    private(set) var armed = false
    private(set) var preparing = false
    private(set) var finishing = false
    private(set) var active = false
    private(set) var text = ""
    private(set) var level = 0.0
    private(set) var mode: Mode = .wake
    private(set) var notice: String?
    private(set) var separateTask: (() -> Void)?
    var checkingMic: Bool { mode == .micCheck && (active || preparing) }
    var visible: Bool { !checkingMic && (active || notice != nil || (preparing && mode != .wake)) }

    @ObservationIgnored var onChange: () -> Void = {}
    @ObservationIgnored var onCapture: (Bool) -> Void = { _ in }
    @ObservationIgnored var onCommand: (Mode, String) -> Void = { _, _ in }
    @ObservationIgnored private var source: VoiceInput?
    @ObservationIgnored private let makeInput: @MainActor () -> VoiceInput
    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard, input: @escaping @MainActor () -> VoiceInput = { SpeechInput() }) {
        self.defaults = defaults
        self.makeInput = input
        endpoint = Endpoint(rawValue: defaults.string(forKey: "speechEndpoint") ?? "") ?? .automatic
        recognition = Recognition(rawValue: defaults.string(forKey: "speechRecognition") ?? "") ?? .dictation
    }

    @ObservationIgnored private var gate = VoiceGate(manual: false)
    @ObservationIgnored private var retry: Task<Void, Never>?
    @ObservationIgnored private var failures = 0
    @ObservationIgnored private var armedSince: ContinuousClock.Instant?
    @ObservationIgnored private var editing = false
    @ObservationIgnored private var deadline: Task<Void, Never>?
    @ObservationIgnored private var silence: Task<Void, Never>?
    @ObservationIgnored private var noiseFloor = 0.0
    @ObservationIgnored private var dismissal: Task<Void, Never>?
    @ObservationIgnored private var lastSound: ContinuousClock.Instant?
    @ObservationIgnored private var lastRevision = ContinuousClock.now
    @ObservationIgnored private var expectedControl: SpokenAction?

    func resume() {
        if defaults.bool(forKey: "handsFree") { setEnabled(true) }
    }

    func setEnabled(_ value: Bool) {
        failures = 0
        enabled = value
        if !value { defaults.set(false, forKey: "handsFree") }
        reset()
        if value { begin(.wake) }
    }

    func begin(_ mode: Mode) {
        guard !active, !finishing, mode != .wake || enabled else { return }
        reset()
        self.mode = mode
        gate = VoiceGate(manual: mode != .wake)
        preparing = true
        let input = makeInput()
        source = input
        input.segment = { [weak self, weak input] segment, final in
            guard let self, let input, self.source === input else { return }
            self.receive(segment, final: final)
        }
        input.level = { [weak self, weak input] level in
            guard let self, let input, self.source === input, !self.finishing, level.isFinite else { return }
            // Learn steady room noise even before the wake. A quieter speaker
            // in a quiet room may never reach the old fixed -44 dB threshold.
            let rate = level < self.noiseFloor ? 0.2 : 0.008
            self.noiseFloor += (level - self.noiseFloor) * rate
            guard self.active else { return }
            self.level = self.level * 0.6 + level * 0.4
            if level > max(0.13, self.noiseFloor + 0.10) { self.lastSound = .now }
        }
        input.ended = { [weak self, weak input] error in
            guard let self, let input, self.source === input else { return }
            self.ended(error)
        }
        onChange()
        Task { [weak self] in
            guard self?.source === input else { return }
            do {
                try await input.start(background: mode == .wake, preferDictation: self?.recognition == .dictation)
                guard let self, self.source === input else { return }
                self.preparing = false
                if mode == .wake && !self.active {
                    self.armed = true
                    VoiceTiming.mark(.armed)
                    self.armedSince = .now
                    self.defaults.set(true, forKey: "handsFree")
                } else if mode != .wake { self.capture() }
                self.onChange()
            } catch {
                guard let self, self.source === input else { return }
                self.fail(error)
            }
        }
    }

    private func capture() {
        notice = nil
        separateTask = nil
        dismissal?.cancel()
        active = true
        armed = false
        lastSound = nil
        lastRevision = .now
        if mode == .micCheck {
            deadline = Task { [weak self] in
                try? await Task.sleep(for: .seconds(20))
                if !Task.isCancelled, self?.checkingMic == true { self?.cancel() }
            }
            onChange()
            return
        }
        if mode == .wake {
            deadline = Task { [weak self] in
                try? await Task.sleep(for: .seconds(18))
                guard !Task.isCancelled, let self, self.text.isEmpty, !self.finishing else { return }
                self.cancel()
            }
        }
        failures = 0
        VoiceTiming.mark(.listening)
        onCapture(true)
        onChange()
    }

    // Only an explicit phrase at the end of a finalized utterance can send
    // a persistent turn. Keep the original spelling of the request itself.
    static func removingSendPhrase(_ text: String) -> String? {
        guard let range = text.range(of: #"(?i)(?:^|[,.!?]\s*)send it[\s,.!?]*$"#, options: .regularExpression) else { return nil }
        return String(text[..<range.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func receive(_ segment: String, final: Bool) {
        gate.receive(segment, final: final)
        guard gate.awake else {
            if active { cancel() } // the recognizer revised the wake phrase
            return
        }
        if !active { capture() }
        // A quiet speaker can produce a final transcript before the meter
        // detects any sound. Never count the wait for their first word as
        // trailing silence. Repeated identical revisions do not extend it.
        let revised = gate.text
        if !final && revised == text { return }
        if !segment.isEmpty, revised != text, !final || lastSound == nil {
            lastRevision = .now
        }
        text = revised
        // The Settings test has no dispatch path, even for control words.
        guard mode != .micCheck else { return }
        if final && !editing && mode != .dictate {
            if gate.latestControl == .cancel { cancel(); return }
            if gate.latestControl == .mute { setEnabled(false); return }
        }
        guard !finishing, mode == .wake || mode == .speak else { return }
        silence?.cancel()
        guard !text.isEmpty else { return }
        if final {
            // A separate final segment is itself a sentence boundary even
            // when short dictation omits punctuation.
            if gate.latestControl == .send { finish(); return }
            switch SpokenAction(text) {
            case .cancel: cancel(); return
            case .mute: setEnabled(false); return
            case .create where text.lowercased().contains("a new "):
                break // The rest of the task can arrive in a separate segment.
            case .request, .separate:
                if Self.removingSendPhrase(text) != nil { finish(); return }
            default: finish(); return // exact local controls
            }
        }
        guard let quiet = endpoint.quietTime(for: text, final: final) else { return }
        let local = quiet == Endpoint.previewQuiet
        let stability: Duration = local ? .milliseconds(250)
            : quiet == Endpoint.navigationQuiet ? .milliseconds(450) : .milliseconds(850)
        silence = Task { [weak self] in
            // Leave time for a subsequent segment even if the decoder lagged.
            try? await Task.sleep(for: min(stability, .milliseconds(final ? 360 : 650)))
            guard !Task.isCancelled, let self else { return }
            while !Task.isCancelled {
                // Give low-level speech a short stability window without
                // restarting the whole silence interval for decoder latency.
                let now = ContinuousClock.now
                let lastActivity = self.lastSound ?? self.lastRevision
                let remaining = max(quiet - lastActivity.duration(to: now),
                                    stability - self.lastRevision.duration(to: now))
                if remaining <= .zero {
                    if local { self.expectedControl = SpokenAction(self.text) }
                    self.finish()
                    return
                }
                try? await Task.sleep(for: remaining)
            }
        }
    }

    func edit() {
        guard active, !finishing else { return }
        editing = true
        finish()
    }

    func finish() {
        if preparing || mode == .micCheck { cancel(); return }
        guard active, !finishing else { return }
        finishing = true
        VoiceTiming.mark(.flush, silence: lastSound?.duration(to: .now))
        silence?.cancel()
        deadline?.cancel()
        deadline = Task { [weak self] in
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { self?.fail(SpeechFailure.stream) }
        }
        source?.finish()
    }

    private func ended(_ error: Error?) {
        if let error { fail(error); return }
        if mode == .micCheck { cancel(); return }
        guard active, finishing || mode == .dictate else { fail(SpeechFailure.stream); return }
        if gate.unresolved {
            VoiceTiming.mark(.missed)
            cancel()
            show("I missed the end. Please try again.")
            return
        }
        var command = gate.command
        let mode = editing ? Mode.edit : mode
        if let value = command, mode == .wake || mode == .speak {
            command = gate.latestControl == .send ? gate.beforeControl : (Self.removingSendPhrase(value) ?? value)
        }
        VoiceTiming.mark(.finalized)
        let expected = expectedControl
        reset()
        if enabled { begin(.wake) }
        if let expected, command.map(SpokenAction.init) != expected {
            show("I heard a correction. Please try again.")
            return
        }
        if let command, !command.isEmpty { onCommand(mode, command) }
    }

    func cancel() {
        reset()
        if enabled { begin(.wake) }
    }

    func shutdown() {
        enabled = false
        reset()
    }

    private func fail(_ error: Error) {
        VoiceTiming.mark(.failure)
        let interrupted = (error as? SpeechFailure) == .stream || (error as? SpeechFailure) == .format
        // A successful, stable reconnect earns a fresh budget. Separate input
        // changes over the day shouldn't consume one lifetime retry counter.
        if let armedSince, armedSince.duration(to: .now) >= .seconds(30) { failures = 0 }
        if enabled && interrupted && failures < 3 {
            failures += 1
            reset()
            show("Audio interrupted. Reconnecting…")
            retry = Task { [weak self, failures] in
                try? await Task.sleep(for: .seconds(1 << (failures - 1)))
                if !Task.isCancelled, let self, self.enabled { self.begin(.wake) }
            }
            return
        }
        shutdown()
        show(error.localizedDescription)
    }

    func offerSeparateTask(_ task: String, start: @escaping () -> Void) {
        show("Busy. Start in a new Infinite?\n" + String(task.prefix(120)), start: start)
    }

    func startSeparateTask() {
        let run = separateTask
        dismissNotice()
        run?()
    }

    func show(_ message: String, start: (() -> Void)? = nil) {
        dismissal?.cancel()
        separateTask = start
        notice = message
        onChange()
        let timeout = start == nil ? 6 : 15
        dismissal = Task { [weak self] in
            try? await Task.sleep(for: .seconds(timeout))
            if !Task.isCancelled { self?.dismissNotice() }
        }
    }

    func dismissNotice() {
        separateTask = nil
        notice = nil
        onChange()
    }

    private func reset() {
        editing = false
        expectedControl = nil
        armedSince = nil
        noiseFloor = 0
        retry?.cancel()
        deadline?.cancel()
        silence?.cancel()
        dismissal?.cancel()
        let oldSource = source
        source = nil
        oldSource?.cancel()
        gate = VoiceGate(manual: false)
        if active && mode != .micCheck { onCapture(false) }
        active = false
        preparing = false
        armed = false
        finishing = false
        text = ""
        level = 0
        separateTask = nil
        notice = nil
        onChange()
    }
}
