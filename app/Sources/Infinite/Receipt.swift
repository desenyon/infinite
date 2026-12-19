struct Receipt {
    let provider: String
    let steps: Int
    let verified: Int
    let estimated: Bool

    var calls: Int { provider == "native" ? 0 : steps }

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
