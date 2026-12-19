import AVFoundation
import Speech
import Testing
@testable import Infinite

/// Replace the microphone with a clocked file. Keep the recognizer, revisions,
/// wake gate, endpoint detection and dispatch identical to hands-free use.
@available(macOS 26, *)
@MainActor private final class FileInput: VoiceInput {
    var segment: (String, Bool) -> Void = { _, _ in }
    var level: (Double) -> Void = { _ in }
    var ended: (Error?) -> Void = { _ in }
    var started: ContinuousClock.Instant?
    var stopped: ContinuousClock.Instant?
    var feed: Task<Void, Never>?
    var read: Task<Void, Never>?
    let file: AVAudioFile
    let (stream, pipe) = AsyncStream<AnalyzerInput>.makeStream()
    init(file: AVAudioFile) { self.file = file }

    func start(background: Bool, preferDictation: Bool) async throws {
        guard started == nil else { return }
        let speech = try #require(await LocalSpeech.installed(preferDictation: preferDictation))
        let format = try #require(await speech.outputFormat)
        try await speech.analyzer.prepareToAnalyze(in: format)
        let converter = try SpeechConverter(from: file.processingFormat, to: format)
        let buffer = try #require(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 1024))
        let clock = ContinuousClock()
        let origin = clock.now
        started = origin
        read = Task {
            do {
                try await speech.run(stream) { self.segment($0, $1) }
                ended(nil)
            } catch { ended(error) }
        }
        feed = Task {
            do {
                while file.framePosition < file.length {
                    try file.read(into: buffer)
                    let seconds = Double(file.framePosition) / file.processingFormat.sampleRate
                    try await clock.sleep(until: origin.advanced(by: .seconds(seconds)))
                    guard let pcm = converter.convert(buffer) else { throw SpeechFailure.stream }
                    level(SpeechInput.meter(buffer))
                    pipe.yield(AnalyzerInput(buffer: pcm))
                }
            } catch is CancellationError {} catch { ended(error) }
        }
    }

    func finish() {
        stopped = .now
        feed?.cancel()
        pipe.finish()
    }

    func cancel() {
        feed?.cancel()
        read?.cancel()
        pipe.finish()
    }
}

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_STREAM"] != nil))
func clockedSpeech() async throws {
    guard #available(macOS 26, *) else { return }
    let folder = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_STREAM"]!)
    let suite = UUID().uuidString
    let prefs = try #require(UserDefaults(suiteName: suite))
    defer { prefs.removePersistentDomain(forName: suite) }
    for name in ["continuous", "natural", "browser", "paused", "ambient", "automatic", "quick", "thinking"] {
        let file = name == "quick" ? "automatic" : name
        let input = FileInput(file: try AVAudioFile(forReading: folder.appendingPathComponent(file + ".aiff")))
        let voice = Voice(defaults: prefs) { input }
        voice.recognition = ["quick", "natural", "browser"].contains(name) ? .dictation : .transcription
        voice.endpoint = name == "thinking" ? .explicit : .automatic
        defer { voice.shutdown() }
        var wake: Duration?
        var commands = [SpokenAction]()
        voice.onCapture = { if $0 { wake = input.started?.duration(to: .now) } }
        voice.onCommand = { _, text in commands.append(SpokenAction(text)) }
        voice.setEnabled(true)
        for _ in 0..<(name == "thinking" ? 430 : 200) {
            if !commands.isEmpty || !voice.enabled { break }
            try await Task.sleep(for: .milliseconds(50))
        }
        print("Clocked", name, "wake", String(describing: wake), "command", commands,
              "endpoint", String(describing: input.started?.duration(to: input.stopped ?? .now)))
        #expect(wake != nil)
        if name == "browser" {
            // Only verify the spoken command. Never launch Chrome in the automated suite.
            guard case .request(let request) = commands.first else {
                Issue.record("Missing browser request")
                continue
            }
            #expect(commands.count == 1)
            #expect(request.lowercased().filter(\.isLetter) == "openchromeandfindmylinkedin")
        } else if name == "thinking" || file == "automatic" {
            guard case .request(let task) = commands.first else {
                Issue.record("Expected a complete, single request")
                continue
            }
            let words = task.lowercased().split { !$0.isLetter }.joined(separator: " ")
            // Test the turn boundary independently of word recognition.
            // Preserve the raw output above for word-error review.
            #expect(words.hasPrefix("find my notes from yesterday"))
            #expect(words.hasSuffix("summarize the meeting"))
            if name != "automatic" {
                #expect(words == "find my notes from yesterday and summarize the meeting")
            }
            #expect(commands.count == 1)
        } else { #expect(commands == [.sessions]) }
    }
}

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_STREAM"] != nil
    && ProcessInfo.processInfo.environment["INFINITE_BIN"] != nil))
func speechToRealGraph() async throws {
    guard #available(macOS 26, *) else { return }
    let folder = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_STREAM"]!)
    let suite = UUID().uuidString
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(suite)
    let docs = root.appendingPathComponent("docs")
    try FileManager.default.createDirectory(at: docs, withIntermediateDirectories: true)
    let file = docs.appendingPathComponent("notes.txt")
    try "one\ntwo".write(to: file, atomically: true, encoding: .utf8)
    let defaults = try #require(UserDefaults(suiteName: suite))
    let input = FileInput(file: try AVAudioFile(forReading: folder.appendingPathComponent("files.aiff")))
    let voice = Voice(defaults: defaults) { input }
    let host = HostProcess()
    defer {
        voice.shutdown()
        host.stop()
        defaults.removePersistentDomain(forName: suite)
        try? FileManager.default.removeItem(at: root)
    }
    var ready = false, calls = 0, answers = [String](), verified = [Bool]()
    var idle = 0
    host.onMessage = { m in
        switch m.str("type") {
        case "ready": ready = true
        case "step": calls += 1
        case "result": verified.append(m.bool("verified"))
        case "finish": answers.append(m.str("answer"))
        case "idle": idle += 1
        default: break
        }
    }
    try host.start(environment: ["HOME": root.path, "INFINITE_HOME": root.path])
    for _ in 0..<100 where !ready { try await Task.sleep(for: .milliseconds(50)) }
    try #require(ready)
    func send(_ task: String, follow: Bool) {
        host.send(["type": "start", "mode": "confirm", "provider": "native",
                   "cwd": docs.path, "task": task, "follow_up": follow])
    }
    voice.onCommand = { _, text in
        if case let .request(task) = SpokenAction(text) { send(task, follow: false) }
    }
    voice.setEnabled(true)
    for _ in 0..<220 where idle < 1 { try await Task.sleep(for: .milliseconds(50)) }
    try #require(answers.first?.contains("@1 \"notes.txt\"") == true)
    send("How many lines are in object number one?", follow: true)
    for _ in 0..<100 where idle < 2 { try await Task.sleep(for: .milliseconds(50)) }
    #expect(answers.last?.hasPrefix("2 lines") == true)
    try "changed".write(to: file, atomically: true, encoding: .utf8)
    send("object @1 lines", follow: true)
    for _ in 0..<100 where idle < 3 { try await Task.sleep(for: .milliseconds(50)) }
    #expect(answers.last?.contains("source changed") == true)
    #expect(verified == [true, true, false])
    #expect(calls == 0)
}
