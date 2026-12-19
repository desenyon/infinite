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

@MainActor private final class SampleInput: VoiceInput {
    var segment: (String, Bool) -> Void = { _, _ in }
    var level: (Double) -> Void = { _ in }
    var ended: (Error?) -> Void = { _ in }
    var cancelled = false
    func start(background: Bool, preferDictation: Bool) async throws {}
    func finish() {}
    func cancel() { cancelled = true }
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
    #expect(automatic.quietTime(for: "read my notes", final: false) == .seconds(3))
    #expect(Voice.Endpoint.explicit.quietTime(for: "read my notes", final: true) == nil)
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
