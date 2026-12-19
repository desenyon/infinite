import AVFoundation
import Speech

// Compare the two installed Apple models on identical synthesized speech.
// One invocation per voice, no live audio, no task submission or network provider.
let sentences = [
    "Hey Infinite, find my notes from yesterday and summarize the meeting.",
    "Hey Infinite, open the latest document in my downloads folder.",
    "Hey Infinite, switch to Infinite two.",
    "Hey Infinite, check my calendar for tomorrow afternoon.",
    "Hey Infinite, look up the release notes for Swift and compare the changes.",
    "Hey Infinite, tell me which project files were modified last Friday.",
    "Hey Infinite, review the pull request and list any failing tests.",
    "Hey Infinite, search Safari for a flight from San Diego to San Francisco.",
    "Hey Infinite, put the results in a table with the names and dates.",
    "Hey Infinite, show my sessions.",
    "Hey Infinite, compare the totals in these two spreadsheets.",
    "Hey Infinite, open the notch.",
    "Hey Infinite, new Infinite.",
    "Hey Infinite, pull out.",
    "Hey Infinite, check GitHub for the latest pull requests.",
    "Hey Infinite, open Xcode and look for SwiftUI errors.",
    "Hey Infinite, show the ChatGPT settings.",
    "Hey Infinite, list files.",
    "Hey Infinite, cancel.",
    "Hey Infinite, make a new folder on my desktop called summer photos."
]
func words(_ text: String) -> [String] {
    text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
}
func edits(_ a: [String], _ b: [String]) -> Int {
    var row = Array(0...b.count)
    for (i, x) in a.enumerated() {
        var next = [i + 1]
        for (j, y) in b.enumerated() {
            next.append(min(row[j+1]+1, next[j]+1, row[j]+(x == y ? 0 : 1)))
        }
        row = next
    }
    return row[b.count]
}
if #available(macOS 26, *) {
    let voice = CommandLine.arguments.dropFirst().first ?? "Samantha"
    let locale = Locale(identifier: "en_US")
    let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".aiff")
    defer { try? FileManager.default.removeItem(at: url) }
    var errors = [0, 0], misses = [0, 0], count = 0
    for sentence in sentences {
        let say = Process()
        say.executableURL = URL(fileURLWithPath: "/usr/bin/say")
        say.arguments = ["-v",voice,"-o",url.path,"[[slnc 450]] \(sentence) [[slnc 1200]]"]
        try say.run()
        say.waitUntilExit()
        precondition(say.terminationStatus == 0)
        count += words(sentence).count
        for i in 0...1 {
            let d = DictationTranscriber(locale: locale, preset: .progressiveShortDictation)
            let s = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
            let analyzer = SpeechAnalyzer(modules: i == 0 ? [d] : [s])
            if i == 0 && CommandLine.arguments.contains("--hint") {
                let context = AnalysisContext()
                context.contextualStrings[.general] = ["pull request", "pull requests", "GitHub", "SwiftUI", "Xcode", "ChatGPT", "open Chrome", "open the notch", "show my sessions", "show me my sessions", "new Infinite", "switch to Infinite", "pull out"]
                try await analyzer.setContext(context)
            }
            let reader = Task {
                var result = ""
                if i == 0 {
                    for try await item in d.results where item.isFinal { result += " " + String(item.text.characters) }
                } else {
                    for try await item in s.results where item.isFinal { result += " " + String(item.text.characters) }
                }
                return words(result)
            }
            try await analyzer.start(inputAudioFile: AVAudioFile(forReading: url), finishAfterFile: true)
            let actual = try await reader.value
            let n = edits(words(sentence), actual)
            if n > 0 { print(voice, i, n, actual.joined(separator: " ")) }
            if !actual.starts(with: ["hey", "infinite"]) { misses[i] += 1 }
            errors[i] += n
        }
    }
    print(voice, "words", count, "dictation / transcription edits", errors, "wake misses", misses)
}
