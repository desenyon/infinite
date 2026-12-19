import SwiftUI
import Testing
@testable import Infinite

@Test func composerReviewAnchor() {
    #expect(ComposerAnchor.destination(firstApproval: 17, asking: true, finished: false, inspecting: true)
        == .approval(17))
    #expect(ComposerAnchor.destination(firstApproval: nil, asking: true, finished: false, inspecting: false)
        == .question)
    #expect(ComposerAnchor.destination(firstApproval: nil, asking: false, finished: true, inspecting: false)
        == .answer)
    #expect(ComposerAnchor.destination(firstApproval: nil, asking: false, finished: false, inspecting: true)
        == nil)
    #expect(ComposerAnchor.destination(firstApproval: nil, asking: false, finished: false, inspecting: false)
        == .bottom)
}

@Test func composerReceiptsDoNotImplySpend() {
    for provider in ["demo", "native"] {
        let receipt = Receipt(provider: provider, steps: 3, verified: 1, estimated: false)
        #expect(receipt.calls == 0 && !receipt.showsCost)
        #expect(receipt.summary(elapsed: 0.0015) == "1 ms · 0 model calls")
    }
    let plan = Receipt(provider: "chatgpt", steps: 1, verified: 0, estimated: true)
    #expect(plan.summary(elapsed: 1.25).hasSuffix("1 model call · Usage estimated"))
    #expect(!plan.showsCost)
    #expect(Receipt(provider: "openrouter", steps: 2, verified: 2, estimated: true).showsCost)
    #expect(Receipt.historyUsage(provider: "native", tokens: 0) == "On device")
    #expect(Receipt.historyUsage(provider: "demo", tokens: 0) == "Demo")
    #expect(Receipt.historyUsage(provider: "chatgpt", tokens: 1234) == "1.2k tok")
    #expect(Receipt.duration(0.0001) == "<1 ms")
    #expect(Receipt.duration(-0.01) == "—")
    #expect(Receipt.duration(.infinity) == "—")
}

@MainActor @Test func composerReceiptWrapsWithoutClipping() throws {
    let receipt = Receipt(provider: "openrouter", steps: 8, verified: 3, estimated: true)
    let details = ReceiptDetails(receipt: receipt, totals: Usage([
        "input": 2145, "cache_read": 9900, "output": 421
    ]), first: 0.045, kept: 5100, cost: 0.012)
    var heights = [Int]()
    for width in [216, 360, 648] {
        let renderer = ImageRenderer(content: details.frame(width: CGFloat(width)))
        renderer.scale = 1
        let bitmap = try #require(renderer.cgImage)
        #expect(bitmap.width == width)
        #expect(bitmap.height > 0)
        heights.append(bitmap.height)
    }
    #expect(heights[0] > heights[1])
    #expect(heights[1] >= heights[2])
}

@MainActor @Test func composerDemoKeepsAccountAndDraft() throws {
    let model = AppModel()
    let original = model.provider
    model.providers = [ProviderInfo(id: "native", label: "Native", model: "", ready: true,
                                    local: true, keyEnv: nil, note: "")]
    model.draft = "Keep this draft"
    model.hostState = .ready
    var messages = [JSON]()
    model.send = { messages.append($0) }
    model.runDemo()
    let start = try #require(messages.first)
    #expect(start.str("provider") == "demo" && start.str("task").isEmpty)
    #expect(start["api_key"] == nil && start["context_pid"] == nil)
    #expect(model.provider == original && model.draft == "Keep this draft")
    model.apply(["type": "finish", "status": "done"])
    model.apply(["type": "idle", "session": true])
    #expect(!model.canFollowUp)
    model.submit()
    let next = try #require(messages.last)
    #expect(next.str("provider") == "native" && next.str("task") == "Keep this draft")
    #expect(next["follow_up"] == nil)
}
