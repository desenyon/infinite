import AVFoundation
import Speech
import Testing
@testable import Infinite

@Test func exactWakeOnly() {
    var gate = VoiceGate(manual: false)
    for phrase in ["", "Hey", "Hey infinitely", "Hey infinity", "Hey InfiniteX", "they say hey Infinite", "Infinite", "K Infinite"] {
        gate.receive(phrase, final: true)
        #expect(!gate.awake && gate.text.isEmpty && gate.command == nil)
    }
    gate.receive("Hey inffinite, cancel", final: false)
    #expect(gate.awake && gate.text.isEmpty && gate.command == nil)
    gate.receive("Hey inffinite, cancel", final: true)
    #expect(!gate.awake && gate.command == nil)
    gate.receive("Hey, INFINITE, read", final: false)
    #expect(gate.awake && gate.text == "read" && gate.command == nil)
    gate.receive("Hey infinity, read", final: true)
    #expect(!gate.awake && gate.command == nil)
    gate.receive("Hey Infinite!", final: true)
    #expect(gate.awake && gate.command == nil)
    gate.receive("Show", final: false)
    gate.receive("Show my sessions.", final: true)
    #expect(gate.command == "Show my sessions.")
    #expect(SpokenAction(gate.text) == .sessions)
    #expect(SpokenAction("Switch to Infinite two.") == .select(2))
    #expect(SpokenAction("stop listening") == .mute)
    #expect(SpokenAction("Open the notch.") == .sessions)
    #expect(SpokenAction("stop.") == .stop)
    #expect(SpokenAction("yes") == .cancel)
    #expect(SpokenAction("stop at noon") == .request("stop at noon"))
}

@Test func naturalNotchControlsMatchWholeUtterances() {
    for words in ["show me my sessions", "Please show me all my sessions.",
                  "Can you show me my Infinites?", "Could you open the notch, please?",
                  "List my sessions", "Open my sessions", "Show me the notch"] {
        #expect(SpokenAction(words) == .sessions)
    }
    #expect(SpokenAction("Can you compress my windows?") == .compress)
    #expect(SpokenAction("Hey, pull out") == .request("Hey, pull out"))
    #expect(SpokenAction("Please bring back my windows") == .restore)
    #expect(SpokenAction("please") == .cancel)
    for words in ["Show me my sessions in Chrome", "show my sessions and read a file",
                  "Could you please show me the cost?", "Can you", "show me",
                  "Show me my training sessions", "Show me my sessions from last week"] {
        #expect(SpokenAction(words) == .request(words))
    }
}

@MainActor private final class SampleInput: VoiceInput {
    var segment: (String, Bool) -> Void = { _, _ in }
    var level: (Double) -> Void = { _ in }
    var ended: (Error?) -> Void = { _ in }
    var cancelled = false
    var starts = 0
    var endsOnCancel = false
    func start(background: Bool, preferDictation: Bool) async throws { starts += 1 }
    func finish() {}
    func cancel() {
        cancelled = true
        if endsOnCancel {
            endsOnCancel = false
            ended(SpeechFailure.stream)
        }
    }
}

@MainActor @Test func replacingAnInputBeforeStartup() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var inputs = [SampleInput]()
    let voice = Voice(defaults: defaults) {
        let input = SampleInput()
        inputs.append(input)
        return input
    }
    voice.setEnabled(true)
    inputs[0].endsOnCancel = true
    voice.begin(.hold)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    #expect(inputs[0].starts == 0 && inputs[0].cancelled)
    #expect(inputs[1].starts == 1 && voice.active && voice.mode == .hold)
    #expect(voice.notice == nil && voice.enabled)
    voice.shutdown()
}

@MainActor @Test func voiceBoundaries() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var inputs = [SampleInput]()
    let voice = Voice(defaults: defaults) {
        let input = SampleInput()
        inputs.append(input)
        return input
    }
    var tasks = [String]()
    voice.onCommand = { _, text in tasks.append(text) }
    voice.resume()
    #expect(inputs.isEmpty)
    voice.setEnabled(true)
    await Task.yield()
    let first = inputs[0]
    first.segment("This should never leave.", true)
    #expect(!voice.active && voice.text.isEmpty && tasks.isEmpty)
    first.segment("Hey Infinite, type", false)
    #expect(voice.active && voice.text == "type")
    first.ended(SpeechFailure.stream)
    #expect(tasks.isEmpty && first.cancelled && voice.enabled && !voice.armed)
    voice.setEnabled(true)
    let second = inputs[1]
    second.segment("Hey Infinite, canceled", true)
    voice.cancel()
    second.ended(nil)
    second.segment("Hey Infinite, late", true)
    #expect(!voice.active && tasks.isEmpty)
    let third = inputs[2]
    third.segment("Hey Infinite, look", false)
    third.segment("Hey Infinite, look up flights.", true)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    voice.finish()
    third.ended(nil)
    third.ended(nil)
    #expect(tasks == ["look up flights."] && inputs.count == 4)
    voice.setEnabled(false)
    #expect(inputs.last?.cancelled == true && !voice.visible)
}

@MainActor @Test func voicePolicyAndDraftIsolation() throws {
    let model = AppModel()
    model.apply(["type":"ready", "providers":[["id":"native","ready":true]]])
    var sent = [JSON]()
    model.send = { sent.append($0) }
    model.insertDictation("Keep this typed text")
    #expect(sent.isEmpty)
    model.submit(spoken: "Show my files")
    #expect(sent.count == 1)
    let request = try #require(sent.first)
    #expect(request.str("type") == "start" && request.str("mode") == "confirm")
    #expect(request["allow_code"] as? Bool == false && request["allow_pointer"] as? Bool == false)
    #expect(request["context_pid"] == nil && model.draft == "Keep this typed text")
}

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_AUDIO"] != nil))
func localAudioReplay() async throws {
    guard #available(macOS 26, *) else { return }
    let root = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_AUDIO"]!)
    let clips = try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)
        .filter { $0.pathExtension == "aiff" }.sorted { $0.path < $1.path }
    #expect(!clips.isEmpty)
    for clip in clips {
        let speech = try #require(await LocalSpeech.installed(preferDictation: true))
        let output = try #require(await speech.outputFormat)
        let file = try AVAudioFile(forReading: clip)
        let converter = try SpeechConverter(from: file.processingFormat, to: output)
        let (stream, pipe) = AsyncStream<AnalyzerInput>.makeStream()
        let buffer = try #require(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 1024))
        while file.framePosition < file.length {
            try file.read(into: buffer)
            let converted = try #require(converter.convert(buffer))
            pipe.yield(AnalyzerInput(buffer: converted))
        }
        pipe.finish()
        var gate = VoiceGate(manual: false)
        let start = ContinuousClock.now
        try await speech.run(stream) { text, final in gate.receive(text, final: final) }
        print("Replay", clip.lastPathComponent, gate.command ?? "ignored", start.duration(to: .now))
        if clip.lastPathComponent.hasPrefix("ignore") { #expect(gate.command == nil) }
        else { #expect(gate.command.map(SpokenAction.init) == .sessions) }
    }
}

@MainActor @Test func persistentTurnsAndManualReview() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var input = SampleInput()
    let voice = Voice(defaults: defaults) {
        input = SampleInput()
        return input
    }
    var edits = [String](), requests = [String]()
    voice.onCommand = { mode, text in
        if mode == .edit { edits.append(text) } else { requests.append(text) }
    }
    #expect(Voice.removingSendPhrase("Draft the email but do not send it.") == nil)
    #expect(Voice.removingSendPhrase("Find the file. Send it.") == "Find the file")
    #expect(voice.endpoint == .automatic)
    voice.endpoint = .explicit
    voice.begin(.speak)
    for _ in 0..<100 where !voice.active { await Task.yield() }
    input.segment("Review the pool request.", true)
    voice.edit()
    input.ended(nil)
    #expect(edits == ["Review the pool request."] && requests.isEmpty)
    voice.begin(.speak)
    for _ in 0..<100 where !voice.active { await Task.yield() }
    input.segment("Check my schedule", true)
    input.segment("for tomorrow", true)
    #expect(voice.active && !voice.finishing)
    input.segment("send it", true)
    input.ended(nil)
    #expect(requests == ["Check my schedule for tomorrow"])
    voice.begin(.speak)
    for _ in 0..<100 where !voice.active { await Task.yield() }
    input.segment("Find my meetings", true)
    input.segment("Cancel.", true)
    #expect(!voice.active && requests.count == 1)
}

@Test func automaticQuietTime() {
    let automatic = Voice.Endpoint.automatic
    #expect(automatic.quietTime(for: "", final: true) == nil)
    #expect(automatic.quietTime(for: "show my notes and…", final: true) == .milliseconds(4500))
    #expect(automatic.quietTime(for: "read my notes", final: true) == .milliseconds(1650))
    #expect(automatic.quietTime(for: "read my notes", final: false) == .milliseconds(1950))
    #expect(automatic.quietTime(for: "Show me my sessions", final: false) == .milliseconds(700))
    #expect(automatic.quietTime(for: "open chrome and find my LinkedIn", final: false) == .milliseconds(1100))
    for tail in ["and", "and find", "and find my", "and search for"] {
        #expect(automatic.quietTime(for: "open chrome " + tail, final: false) == .seconds(4.5))
    }
    #expect(Voice.Endpoint.pause.quietTime(for: "show me my sessions", final: false) == .seconds(4))
    #expect(Voice.Endpoint.explicit.quietTime(for: "show me my sessions", final: false) == nil)
    #expect(Voice.Endpoint.explicit.quietTime(for: "read my notes", final: true) == nil)
}

@MainActor @Test func earlyFlushRequiresMatchingFinal() async throws {
    let suite = UUID().uuidString
    let prefs = try #require(UserDefaults(suiteName: suite))
    defer { prefs.removePersistentDomain(forName: suite) }
    var input = SampleInput()
    let voice = Voice(defaults: prefs) { input = SampleInput(); return input }
    defer { voice.shutdown() }
    var output = [SpokenAction]()
    voice.onCommand = { _, text in output.append(SpokenAction(text)) }
    voice.setEnabled(true)
    for final in ["Hey Infinite, show me my sessions from yesterday", "Hey Infinite, show my sessions."] {
        for _ in 0..<100 where voice.preparing { await Task.yield() }
        input.segment("Hey Infinite, show me my sessions", false)
        for _ in 0..<30 where !voice.finishing { try await Task.sleep(for: .milliseconds(50)) }
        try #require(voice.finishing && output.isEmpty)
        let current = input
        current.segment(final, true)
        current.ended(nil)
    }
    #expect(output == [.sessions])
}

@MainActor @Test func automaticInterruptions() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    let input = SampleInput()
    let voice = Voice(defaults: defaults) { input }
    var commands = [String]()
    voice.onCommand = { _, text in commands.append(text) }
    voice.begin(.speak)
    for _ in 0..<100 where !voice.active { await Task.yield() }
    try #require(voice.active && !voice.preparing)
    input.segment("Find my notes", true)
    try await Task.sleep(for: .seconds(1))
    input.level(0.8)
    try await Task.sleep(for: .milliseconds(850))
    #expect(!voice.finishing)
    input.segment("from yesterday", true)
    for _ in 0..<40 where !voice.finishing { try await Task.sleep(for: .milliseconds(50)) }
    #expect(voice.finishing && commands.isEmpty)
    input.ended(nil)
    input.ended(nil)
    #expect(commands == ["Find my notes from yesterday"])
}

@Test func exactLocalControlsAndIncompletePhrases() {
    #expect(SpokenAction("Please show my Infinites.") == .sessions)
    #expect(SpokenAction("Switch to session five, please.") == .select(5))
    #expect(SpokenAction("Please restore my windows.") == .restore)
    #expect(SpokenAction("Approve please.") == .cancel)
    for text in ["Please restore my windows after lunch.", "Switch to session one tomorrow."] {
        #expect(SpokenAction(text) == .request(text))
    }
    #expect(VoiceGate.control("Read the notes. Never mind!") == .cancel)
    #expect(VoiceGate.control("Don't cancel that.") == nil)
    #expect(VoiceGate.control("Find a way to stop listening.") == nil)
    #expect(Voice.Endpoint.automatic.quietTime(for: "Find every folder except", final: true) == .seconds(4.5))
    #expect(Voice.Endpoint.automatic.quietTime(for: "Look in these places:", final: true) == .seconds(3.5))
}

@MainActor @Test func lateFinalControls() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var input = SampleInput()
    let voice = Voice(defaults: defaults) { input = SampleInput(); return input }
    var commands = [String]()
    voice.onCommand = { _, text in commands.append(text) }
    voice.setEnabled(true)
    for correction in ["Cancel.", "Never mind", "Cancel that", "Stop listening."] {
        let current = input
        for _ in 0..<100 where voice.preparing { await Task.yield() }
        current.segment("Hey Infinite, move my files", true)
        voice.finish()
        #expect(voice.finishing)
        current.segment(correction, true)
        current.ended(nil)
        #expect(commands.isEmpty && current.cancelled)
    }
    #expect(!voice.enabled && !defaults.bool(forKey: "handsFree"))
    voice.begin(.hold)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    input.segment("Move my files. Actually, cancel that.", true)
    #expect(!voice.active && commands.isEmpty)
    voice.begin(.dictate)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    input.segment("Never mind.", true)
    voice.finish()
    input.ended(nil)
    #expect(commands == ["Never mind."])
}

@MainActor @Test func withdrawnFinalNeverSendsPrefix() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    let input = SampleInput()
    let voice = Voice(defaults: defaults) { input }
    var commands = [String]()
    voice.onCommand = { _, text in commands.append(text) }
    voice.begin(.speak)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    input.segment("Copy everything", true)
    input.segment("except the photos", false)
    voice.finish()
    input.segment("", true)
    input.ended(nil)
    #expect(commands.isEmpty && voice.notice != nil && !voice.active)
    voice.shutdown()
}

@Test func stereoMeterHandlesSparseRightChannel() throws {
    let format = try #require(AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2))
    let buffer = try #require(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 128))
    buffer.frameLength = 128
    let samples = try #require(buffer.floatChannelData)
    for i in 0..<128 {
        samples[0][i] = 0
        samples[1][i] = 0
    }
    #expect(SpeechInput.meter(buffer) == 0)
    for i in stride(from: 1, to: 128, by: 4) { samples[1][i] = 0.1 }
    #expect(SpeechInput.meter(buffer) > 0.5)
    samples[1][1] = .nan
    #expect(SpeechInput.meter(buffer).isFinite)
}

@MainActor @Test func quietSpeechExtendsCapture() async throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    let input = SampleInput()
    let voice = Voice(defaults: defaults) { input }
    voice.begin(.speak)
    for _ in 0..<100 where voice.preparing { await Task.yield() }
    try #require(voice.active && !voice.preparing)
    // Wait before the first word, then speak below the meter threshold.
    // Capture must survive until we resume, even without a partial result.
    try await Task.sleep(for: .milliseconds(1100))
    input.level(0.05)
    input.segment("Find my notes", true)
    try await Task.sleep(for: .milliseconds(960))
    input.level(0.17)
    try await Task.sleep(for: .milliseconds(880))
    #expect(voice.active && !voice.finishing)
    voice.shutdown()
}

@MainActor @Test func microphoneCheckHasNoSubmissionPath() async throws {
    let suite = UUID().uuidString
    let prefs = try #require(UserDefaults(suiteName: suite))
    defer { prefs.removePersistentDomain(forName: suite) }
    var input = SampleInput()
    let voice = Voice(defaults: prefs) { input = SampleInput(); return input }
    defer { voice.shutdown() }
    voice.onCommand = { _, _ in Issue.record("Mic check dispatched a command") }
    voice.onCapture = { _ in Issue.record("Mic check opened a command surface") }
    voice.setEnabled(true)
    for text in ["Hey Infinite, show me my sessions", "stop listening", "send it", "open Chrome"] {
        voice.begin(.micCheck)
        for _ in 0..<100 where voice.preparing { await Task.yield() }
        let check = input
        check.segment(text, true)
        #expect(voice.checkingMic && voice.text == text && !voice.finishing && !voice.visible)
        if text == "send it" { voice.finish() } else { check.ended(nil) }
        #expect(voice.enabled && voice.text.isEmpty && voice.mode == .wake)
        check.segment("Hey infinite, open Chrome", true)
        check.ended(nil)
        #expect(!voice.active)
    }
}

@MainActor @Test func independentRequestCanSpanTwoSegments() async throws {
    let suite = UUID().uuidString
    let prefs = try #require(UserDefaults(suiteName: suite))
    defer { prefs.removePersistentDomain(forName: suite) }
    let input = SampleInput()
    let voice = Voice(defaults: prefs) { input }
    defer { voice.shutdown() }
    var output = [SpokenAction]()
    voice.onCommand = { _, text in output.append(SpokenAction(text)) }
    voice.begin(.speak)
    for _ in 0..<100 where !voice.active { await Task.yield() }
    input.segment("In a new Infinite,", true)
    #expect(voice.active && !voice.finishing)
    input.segment("open Chrome", true)
    voice.finish()
    input.ended(nil)
    #expect(output == [.separate("open Chrome")])
}
