import Foundation
import Observation

/// A volatile hypothesis replaces, never appends to, its previous revision.
/// Keep no pre-wake transcript, even for a long-running stream.
struct VoiceGate {
    private static let wake = try! NSRegularExpression(pattern: #"(?i)^[\s\p{P}]*hey[\s,\-–—.!?]+infinite\b[\s,.:!?–—-]*"#)
    private var accepted: Bool
    private var committed = ""
    private var pending = ""
    private(set) var awake: Bool

    init(manual: Bool) {
        accepted = manual
        awake = manual
    }

    var text: String { [committed, pending].filter { !$0.isEmpty }.joined(separator: " ") }
    var command: String? { accepted && pending.isEmpty && !committed.isEmpty ? committed : nil }

    mutating func receive(_ segment: String, final: Bool) {
        var value = segment.trimmingCharacters(in: .whitespacesAndNewlines)
        if !accepted {
            guard let match = Self.wake.firstMatch(in: value, range: NSRange(value.startIndex..., in: value)),
                  let prefix = Range(match.range, in: value) else {
                awake = false
                pending = ""
                return
            }
            value.removeSubrange(prefix)
            awake = true
            accepted = final
        }
        pending = value
        if final {
            committed = text
            pending = ""
        }
    }
}

enum SpokenAction: Equatable {
    case cancel, mute, stop, sessions, create, select(Int), restore, type, settings, request(String)

    init(_ text: String) {
        let words = text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
        switch words.joined(separator: " ") {
        case "", "cancel", "never mind", "nevermind", "yes", "approve", "allow", "confirm", "no": self = .cancel
        case "mute", "stop listening", "turn off hey infinite": self = .mute
        case "stop", "stop task", "stop working": self = .stop
        case "show sessions", "show my sessions", "show infinites", "open notch": self = .sessions
        case "new infinite", "start a new infinite": self = .create
        case "pull out", "restore windows": self = .restore
        case "type", "open keyboard": self = .type
        case "settings", "open settings": self = .settings
        default:
            let names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
            if words.count == 4, words.prefix(3) == ["switch", "to", "infinite"],
               let number = Int(words[3]) ?? names.firstIndex(of: words[3]) {
                self = .select(number)
            } else { self = .request(text) }
        }
    }
}

@MainActor @Observable
final class Voice {
    enum Mode { case wake, hold, dictate, speak }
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
    var visible: Bool { active || notice != nil || (preparing && mode != .wake) }

    @ObservationIgnored var onChange: () -> Void = {}
    @ObservationIgnored var onCapture: (Bool) -> Void = { _ in }
    @ObservationIgnored var onCommand: (Mode, String) -> Void = { _, _ in }
    @ObservationIgnored private var source: VoiceInput?
    @ObservationIgnored private let makeInput: @MainActor () -> VoiceInput
    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard, input: @escaping @MainActor () -> VoiceInput = { SpeechInput() }) {
        self.defaults = defaults
        self.makeInput = input
    }

    @ObservationIgnored private var gate = VoiceGate(manual: false)
    @ObservationIgnored private var deadline: Task<Void, Never>?
    @ObservationIgnored private var silence: Task<Void, Never>?
    @ObservationIgnored private var dismissal: Task<Void, Never>?
    @ObservationIgnored private var lastSound = ContinuousClock.now

    func resume() {
        if defaults.bool(forKey: "handsFree") { setEnabled(true) }
    }

    func setEnabled(_ value: Bool) {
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
            guard let self, let input, self.source === input, self.active, !self.finishing else { return }
            self.level = self.level * 0.6 + level * 0.4
            if level > 0.38 { self.lastSound = .now }
        }
        input.ended = { [weak self, weak input] error in
            guard let self, let input, self.source === input else { return }
            self.ended(error)
        }
        onChange()
        Task { [weak self] in
            do {
                try await input.start(background: mode == .wake)
                guard let self, self.source === input else { return }
                self.preparing = false
                if mode == .wake {
                    self.armed = true
                    self.defaults.set(true, forKey: "handsFree")
                } else { self.capture() }
                self.onChange()
            } catch {
                guard let self, self.source === input else { return }
                self.fail(error)
            }
        }
    }

    private func capture() {
        notice = nil
        dismissal?.cancel()
        active = true
        armed = false
        lastSound = .now
        onCapture(true)
        onChange()
        deadline = Task { [weak self] in
            try? await Task.sleep(for: .seconds(7))
            guard !Task.isCancelled, let self else { return }
            if self.text.isEmpty { self.cancel(); return }
            try? await Task.sleep(for: .seconds(38))
            if !Task.isCancelled {
                self.cancel()
                self.show("Time limit reached. Nothing sent.")
            }
        }
    }

    private func receive(_ segment: String, final: Bool) {
        gate.receive(segment, final: final)
        guard gate.awake else {
            if active { cancel() } // the recognizer revised the wake phrase
            return
        }
        if !active { capture() }
        text = gate.text
        guard !finishing, mode == .wake || mode == .speak else { return }
        silence?.cancel()
        guard !text.isEmpty else { return }
        silence = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(final ? 120 : 350))
            guard !Task.isCancelled, let self else { return }
            while self.lastSound.duration(to: .now) < .milliseconds(840) {
                try? await Task.sleep(for: .milliseconds(60))
                if Task.isCancelled { return }
            }
            self.finish()
        }
    }

    func finish() {
        if preparing { cancel(); return }
        guard active, !finishing else { return }
        finishing = true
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
        guard active, finishing || mode != .wake else { fail(SpeechFailure.stream); return }
        let command = gate.command
        let mode = mode
        reset()
        if enabled { begin(.wake) }
        if let command { onCommand(mode, command) }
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
        setEnabled(false)
        show(error.localizedDescription)
    }

    func show(_ message: String) {
        dismissal?.cancel()
        notice = message
        onChange()
        dismissal = Task { [weak self] in
            try? await Task.sleep(for: .seconds(6))
            if !Task.isCancelled { self?.dismissNotice() }
        }
    }

    func dismissNotice() {
        notice = nil
        onChange()
    }

    private func reset() {
        deadline?.cancel()
        silence?.cancel()
        dismissal?.cancel()
        source?.cancel()
        source = nil
        gate = VoiceGate(manual: false)
        if active { onCapture(false) }
        active = false
        preparing = false
        armed = false
        finishing = false
        text = ""
        level = 0
        notice = nil
        onChange()
    }
}
