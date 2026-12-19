import AVFoundation
import Accelerate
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
    func start(background: Bool, preferDictation: Bool) async throws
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

    func start(background: Bool, preferDictation: Bool) async throws {
        if #available(macOS 26, *), let speech = await LocalSpeech.installed(preferDictation: preferDictation) {
            guard !cancelled else { return }
            guard let format = await speech.outputFormat else { throw SpeechFailure.assets }
            try await speech.analyzer.prepareToAnalyze(in: format)
            guard !cancelled else { return }
            try await authorizeMicrophone()
            guard !cancelled else { return }
            let input = engine.inputNode.outputFormat(forBus: 0)
            let converter = try SpeechConverter(from: input, to: format)
            let (stream, pipe) = AsyncThrowingStream<AnalyzerInput, Error>.makeStream(bufferingPolicy: .bufferingOldest(64))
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
                      case .enqueued = pipe.yield(AnalyzerInput(buffer: value)) else {
                    // Stop the decoder as well as the tap. A simultaneous
                    // release of the talk shortcut must not submit a prefix.
                    pipe.finish(throwing: SpeechFailure.stream)
                    return false
                }
                return true
            }
        } else {
            guard !background else { throw SpeechFailure.assets }
            try await manualRecognition()
        }
    }

    private func authorizeMicrophone() async throws {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return
        case .notDetermined:
            if await AVCaptureDevice.requestAccess(for: .audio) { return }
        default: break
        }
        throw SpeechFailure.microphone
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
        request.contextualStrings = SpeechVocabulary.terms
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

    nonisolated static func meter(_ buffer: AVAudioPCMBuffer) -> Double {
        guard let channels = buffer.floatChannelData, buffer.frameLength > 0 else { return 0 }
        var peak: Float = 0
        for i in 0..<Int(buffer.format.channelCount) {
            var rms: Float = 0
            vDSP_rmsqv(channels[i], buffer.stride, &rms, vDSP_Length(buffer.frameLength))
            if rms.isFinite { peak = max(peak, rms) }
        }
        return min(1, max(0, (20 * log10(max(Double(peak), 1e-6)) + 55) / 43))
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
            let level = SpeechInput.meter(buffer)
            Task { @MainActor in self?.level(level) }
        }
        tapped = true
        engine.prepare()
        // A device can disappear between querying its format and starting
        // capture. Treat this as a recoverable interruption for hands-free.
        do { try engine.start() }
        catch { throw SpeechFailure.stream }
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

/// Fixed local vocabulary. No contacts, window titles or per-user history.
enum SpeechVocabulary {
    static let terms = ["pull request", "pull requests", "GitHub", "SwiftUI", "Xcode", "ChatGPT",
                        "open Chrome", "open the notch", "show my sessions", "show me my sessions",
                        "new Infinite", "switch to Infinite", "pull out"]
}

@available(macOS 26, *)
@MainActor final class LocalSpeech {
    private let transcriber: any SpeechModule
    let analyzer: SpeechAnalyzer

    private static func english(_ locales: [Locale]) -> Locale? {
        let installed = locales.filter { $0.language.languageCode == "en" }
        return installed.first { $0.region == Locale.current.region } ??
            installed.first { $0.region == "US" } ?? installed.first
    }

    static func installed(preferDictation: Bool = false) async -> LocalSpeech? {
        if !preferDictation, SpeechTranscriber.isAvailable,
           let locale = english(await SpeechTranscriber.installedLocales) {
            return LocalSpeech(SpeechTranscriber(locale: locale, preset: .progressiveTranscription))
        }
        if let locale = english(await DictationTranscriber.installedLocales) {
            let speech = LocalSpeech(DictationTranscriber(locale: locale, preset: .progressiveShortDictation))
            let context = AnalysisContext()
            context.contextualStrings[.general] = SpeechVocabulary.terms
            // Unsupported hints must not disable an installed recognizer.
            try? await speech.analyzer.setContext(context)
            return speech
        }
        if SpeechTranscriber.isAvailable, let locale = english(await SpeechTranscriber.installedLocales) {
            return LocalSpeech(SpeechTranscriber(locale: locale, preset: .progressiveTranscription))
        }
        return nil
    }

    private init(_ transcriber: any SpeechModule) {
        self.transcriber = transcriber
        analyzer = SpeechAnalyzer(modules: [transcriber], options: .init(priority: .userInitiated, modelRetention: .lingering))
    }

    var outputFormat: AVAudioFormat? {
        get async { await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) }
    }

    func run<S: AsyncSequence & Sendable>(_ stream: S, segment: (String, Bool) -> Void) async throws
        where S.Element == AnalyzerInput {
        async let audio: Void = consume(stream)
        if let dictation = transcriber as? DictationTranscriber {
            for try await result in dictation.results {
                try Task.checkCancellation()
                segment(String(result.text.characters), result.isFinal)
            }
        } else if let speech = transcriber as? SpeechTranscriber {
            for try await result in speech.results {
                try Task.checkCancellation()
                segment(String(result.text.characters), result.isFinal)
            }
        }
        try await audio
    }

    private func consume<S: AsyncSequence & Sendable>(_ stream: S) async throws where S.Element == AnalyzerInput {
        do {
            _ = try await analyzer.analyzeSequence(stream)
            try await analyzer.finalizeAndFinishThroughEndOfInput()
        } catch {
            await analyzer.cancelAndFinishNow()
            throw error
        }
    }
}
