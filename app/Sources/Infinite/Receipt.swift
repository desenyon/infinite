struct Receipt {
    let provider: String
    let steps: Int
    let verified: Int
    let estimated: Bool

    var calls: Int { provider == "native" || provider == "demo" ? 0 : max(0, steps) }
    var showsCost: Bool { calls > 0 && provider != "chatgpt" }

    static func historyUsage(provider: String, tokens: Int) -> String {
        switch provider {
        case "native": return "On device"
        case "demo": return "Demo"
        default: return "\(Fmt.tok(tokens)) tok"
        }
    }

    static func duration(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds >= 0, seconds < Double(Int.max) else { return "—" }
        if seconds > 0 && seconds < 0.001 { return "<1 ms" }
        return seconds < 1 ? "\(Int(seconds * 1000)) ms" : Fmt.secs(seconds)
    }

    func summary(elapsed: Double) -> String {
        let count = "\(calls) model call" + (calls == 1 ? "" : "s")
        return Self.duration(elapsed) + " · " + count + (estimated ? " · Usage estimated" : "")
    }

    var billing: String {
        switch provider {
        case "native": return "On device"
        case "chatgpt": return "ChatGPT plan"
        case "openrouter": return "Router credits"
        case "ollama", "lmstudio", "vllm": return "Local model"
        case "demo": return "Scripted demo"
        default: return "API usage"
        }
    }

    var evidence: String {
        if verified == 0 { return "No verified operations" }
        return "\(verified) verified operation" + (verified == 1 ? "" : "s")
    }

    var usageLabel: String { estimated ? "Usage estimated" : "Usage" }
}
