import Testing
@testable import Infinite

@Test func nativeReceipts() {
    let receipt = Receipt(provider: "native", steps: 1, verified: 1, estimated: false)
    #expect(receipt.calls == 0)
    #expect(receipt.billing == "On device")
    #expect(receipt.evidence == "1 verified operation")
}

@Test func planAndUsage() {
    let receipt = Receipt(provider: "chatgpt", steps: 3, verified: 0, estimated: true)
    #expect(receipt.calls == 3)
    #expect(receipt.billing == "ChatGPT plan")
    #expect(receipt.evidence == "No verified operations")
    #expect(receipt.usageLabel == "Usage estimated")
}
