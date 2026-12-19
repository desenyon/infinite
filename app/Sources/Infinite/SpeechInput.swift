import AVFoundation
import Speech

enum SpeechFailure: LocalizedError {
    case microphone, assets, permission, stream, format

    var errorDescription: String? {
        switch self {
        case .microphone: return "Allow Infinite in Privacy & Security → Microphone."
        case .assets: return "Hey Infinite needs macOS 26 and an installed English speech model."
        case .permission: return "Allow Infinite in Privacy & Security → Speech Recognition."
        case .stream: return "Speech interrupted. Check the input device and try again."
        case .format: return "No compatible microphone. Check Sound → Input."
        }
    }
}

/// One audio graph per listening interval. Only text segments and a scalar reach the UI.
@MainActor protocol VoiceInput: AnyObject {
    var segment: (String, Bool) -> Void { get set }
    var level: (Double) -> Void { get set }
    var ended: (Error?) -> Void { get set }
    func start(background: Bool) async throws
    func finish()
    func cancel()
}

@MainActor
final class SpeechInput: VoiceInput {
    var segment: (String, Bool) -> Void = { _, _ in }
    var level: (Double) -> Void = { _ in }
    var ended: (Error?) -> Void = { _ in }
    private let engine = AVAudioEngine()
    private var tapped = false
    private var cancelled = false
    private var observer: NSObjectProtocol?
    private var worker: Task<Void, Never>?
    private var legacy: SFSpeechRecognitionTask?
    private var endInput: () -> Void = {}
    private var abort: () -> Void = {}

    func start(background: Bool) async throws {
        if #available(macOS 26, *), SpeechTranscriber.isAvailable,
           let locale = await LocalSpeech.locale() {
            guard !cancelled else { return }
            let speech = LocalSpeech(locale: locale)
            guard let format = await speech.outputFormat else { throw SpeechFailure.assets }
            try await speech.analyzer.prepareToAnalyze(in: format)
            guard !cancelled else { return }
            try await authorizeMicrophone()
            guard !cancelled else { return }
            let input = engine.inputNode.outputFormat(forBus: 0)
            let converter = try SpeechConverter(from: input, to: format)
            let (stream, pipe) = AsyncStream<AnalyzerInput>.makeStream(bufferingPolicy: .bufferingOldest(64))
            endInput = { pipe.finish() }
            abort = { Task { await speech.analyzer.cancelAndFinishNow() } }
            worker = Task { [weak self] in
                do {
                    try await speech.run(stream) { [weak self] text, final in self?.segment(text, final) }
                    self?.ended(nil)
                } catch { self?.ended(SpeechFailure.stream) }
            }
            try listen(input) { buffer in
                guard let value = converter.convert(buffer),
                      case .enqueued = pipe.yield(AnalyzerInput(buffer: value)) else { return false }
                return true
            }
        } else {
            guard !background else { throw SpeechFailure.assets }
            try await manualRecognition()
        }
    }

    private func authorizeMicrophone() async throws {
        guard await AVCaptureDevice.requestAccess(for: .audio) else { throw SpeechFailure.microphone }
    }

    // Legacy manual input must fail closed on devices that only offer remote recognition.
    private func manualRecognition() async throws {
        guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US")),
              recognizer.supportsOnDeviceRecognition else { throw SpeechFailure.assets }
        let status = await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        guard !cancelled else { return }
        guard status == .authorized else { throw SpeechFailure.permission }
        try await authorizeMicrophone()
        guard !cancelled else { return }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        endInput = { request.endAudio() }
        legacy = recognizer.recognitionTask(with: request) { [weak self] result, error in
            let text = result?.bestTranscription.formattedString
            let final = result?.isFinal == true
            Task { @MainActor in
                if error != nil { self?.ended(SpeechFailure.stream); return }
                if let text { self?.segment(text, final) }
                if final { self?.ended(nil) }
            }
        }
        try listen(engine.inputNode.outputFormat(forBus: 0)) { buffer in
            request.append(buffer)
            return true
        }
    }

    private func listen(_ format: AVAudioFormat, feed: @escaping @Sendable (AVAudioPCMBuffer) -> Bool) throws {
        guard format.sampleRate > 0, format.channelCount > 0 else { throw SpeechFailure.format }
        engine.inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard feed(buffer) else {
                Task { @MainActor in
                    if let self, self.tapped { self.ended(SpeechFailure.stream) }
                }
                return
            }
            guard let data = buffer.floatChannelData?[0] else { return }
            let n = Int(buffer.frameLength)
            var energy: Float = 0
            for i in stride(from: 0, to: n, by: 4) { energy += data[i] * data[i] }
            let rms = sqrt(Double(energy) / Double(max(1, n / 4)))
            let level = min(1, max(0, (20 * log10(max(rms, 1e-6)) + 55) / 43))
            Task { @MainActor in self?.level(level) }
        }
        tapped = true
        engine.prepare()
        try engine.start()
        observer = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange,
                                                          object: engine, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.ended(SpeechFailure.stream) }
        }
    }

    func finish() {
        if let observer { NotificationCenter.default.removeObserver(observer); self.observer = nil }
        if tapped {
            tapped = false
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
        }
        endInput()
        endInput = {}
    }

    func cancel() {
        cancelled = true
        ended = { _ in }
        segment = { _, _ in }
        level = { _ in }
        finish()
        legacy?.cancel()
        worker?.cancel()
        abort()
        abort = {}
    }
}

// The converter is confined to a single serial audio tap. Never retain its recycled input buffer.
final class SpeechConverter: @unchecked Sendable {
    private let converter: AVAudioConverter

    init(from: AVAudioFormat, to: AVAudioFormat) throws {
        guard from.sampleRate > 0, from.channelCount > 0,
              let c = AVAudioConverter(from: from, to: to) else { throw SpeechFailure.format }
        c.primeMethod = .none
        converter = c
    }

    func convert(_ input: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        let format = converter.outputFormat
        let capacity = ceil(Double(input.frameLength) * format.sampleRate / input.format.sampleRate) + 32
        guard let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(capacity)) else { return nil }
        var supplied = false
        let result = converter.convert(to: output, error: nil) { _, status in
            if supplied { status.pointee = .noDataNow; return nil }
            supplied = true
            status.pointee = .haveData
            return input
        }
        return result == .error || output.frameLength == 0 ? nil : output
    }
}

@available(macOS 26, *)
@MainActor final class LocalSpeech {
    let transcriber: SpeechTranscriber
    let analyzer: SpeechAnalyzer

    static func locale() async -> Locale? {
        let installed = await SpeechTranscriber.installedLocales.filter { $0.language.languageCode == "en" }
        return installed.first { $0.region == Locale.current.region } ??
            installed.first { $0.region == "US" } ?? installed.first
    }

    init(locale: Locale) {
        transcriber = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
        analyzer = SpeechAnalyzer(modules: [transcriber])
    }

    var outputFormat: AVAudioFormat? {
        get async { await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) }
    }

    func run(_ stream: AsyncStream<AnalyzerInput>, segment: (String, Bool) -> Void) async throws {
        async let audio: Void = consume(stream)
        for try await result in transcriber.results {
            try Task.checkCancellation()
            segment(String(result.text.characters), result.isFinal)
        }
        try await audio
    }

    private func consume(_ stream: AsyncStream<AnalyzerInput>) async throws {
        do {
            _ = try await analyzer.analyzeSequence(stream)
            try await analyzer.finalizeAndFinishThroughEndOfInput()
        } catch {
            await analyzer.cancelAndFinishNow()
            throw error
        }
    }
}
