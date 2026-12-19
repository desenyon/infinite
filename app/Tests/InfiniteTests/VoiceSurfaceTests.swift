import AppKit
import Testing
@testable import Infinite

@MainActor @Test func aBusySessionOffersOneExplicitRetry() throws {
    let voice = Voice()
    defer { voice.shutdown() }
    var runs = 0
    voice.offerSeparateTask("Read the project plan") { runs += 1 }
    #expect(voice.visible && runs == 0)
    voice.startSeparateTask()
    voice.startSeparateTask()
    #expect(runs == 1 && !voice.visible)
    voice.offerSeparateTask("Another request") { runs += 1 }
    voice.dismissNotice()
    voice.startSeparateTask()
    #expect(runs == 1 && voice.separateTask == nil)
    voice.offerSeparateTask("A temporary request") { runs += 1 }
    voice.show("Audio interrupted")
    voice.startSeparateTask()
    #expect(runs == 1)
}

@MainActor @Test func voiceReviewIsBoundToExactNativeRun() throws {
    _ = NSApplication.shared
    let group = Infinites()
    let notch = NotchController(workspace: group, present: false, open: { _ in }, create: {})
    let model = group.selected.model
    model.apply(["type": "ready", "providers": [["id": "native", "ready": true]]])
    model.submit(spoken: "Open Chrome and find my LinkedIn")
    model.apply(["type": "start", "run": "abc", "provider": "native"])
    let command = "chrome open https://www.linkedin.com/in/me/"
    let approval = Approval(id: 12, command: command, reason: "foreground")
    var sent = [JSON]()
    model.send = { sent.append($0) }
    for unsafe in [Approval(id: 12, command: command + " extra", reason: "foreground"),
                   Approval(id: 12, command: command, reason: "policy")] {
        model.approvals = [unsafe]
        #expect(model.voiceReview?.approval == nil)
        model.decideVoiceReview(unsafe, run: "abc", allow: true)
    }
    model.approvals = [approval, approval]
    #expect(model.voiceReview?.approval == nil)
    model.approvals = [approval]
    model.runProvider = "chatgpt"
    #expect(model.voiceReview?.approval == nil)
    model.runProvider = "native"
    #expect(model.voiceReview?.approval == approval)
    #expect(notch.summary == "Open your LinkedIn profile in Chrome?")
    model.decideVoiceReview(approval, run: "stale", allow: true)
    model.listening = true
    model.decideVoiceReview(approval, run: "abc", allow: true)
    model.listening = false
    #expect(sent.isEmpty)
    model.decideVoiceReview(approval, run: "abc", allow: true)
    model.decideVoiceReview(approval, run: "abc", allow: true)
    #expect(sent.count == 1 && sent.first?.str("type") == "approve" && sent.first?.bool("allow") == true)
    model.apply(["type": "ask", "question": "Which browser should I use?"])
    #expect(notch.summary == "Which browser should I use?")
    model.apply(["type": "finish", "status": "done", "answer": "Opened in Chrome."])
    #expect(notch.summary == "Opened in Chrome.")
}

@Test func splitWakeDiscardOnlySpokenDelimiter() {
    var gate = VoiceGate(manual: false)
    gate.receive("Hey Infinite", final: true)
    gate.receive(", I want you to open some news about AI", final: true)
    #expect(gate.command == "I want you to open some news about AI")
    var dictation = VoiceGate(manual: true)
    dictation.receive(", continue", final: true)
    #expect(dictation.command == ", continue")
}

@MainActor @Test func inlineReviewMatchesExactSearchDestination() {
    let model = AppModel()
    model.apply(["type": "ready", "providers": [["id": "native", "ready": true]]])
    model.submit(spoken: "Open news about music")
    model.apply(["type": "start", "run": "def", "provider": "native"])
    let text = "Open Google News in your default browser\nSearch for “live music”\n"
    for url in ["https://www.google.com/search?q=live%20music",
                "https://news.google.com/search?q=other",
                "https://news.google.com/search?q=live%20music&extra=1",
                "https://news.google.com/search?q=live%20music\n"] {
        model.approvals = [Approval(id: 7, command: text + url, reason: "foreground")]
        #expect(model.voiceReview == nil)
    }
    model.approvals = [Approval(id: 7, command: text + "https://news.google.com/search?q=live%20music",
                                reason: "foreground")]
    #expect(model.voiceReview?.title == "Open Google News in your default browser?\n“live music”")
}

@Test func independentSpokenTaskKeepsCaseAndRejectsControls() {
    #expect(SpokenAction("In a new Infinite, find README.md") == .separate("find README.md"))
    #expect(SpokenAction("Start a new session and open Chrome.") == .separate("open Chrome."))
    #expect(SpokenAction("In a new Infinite, yes") == .cancel)
    #expect(SpokenAction("In a new Infinite approve") == .cancel)
    #expect(SpokenAction("In a new Infinite stop listening") == .cancel)
    #expect(SpokenAction("Find files in a new Infinite") == .request("Find files in a new Infinite"))
}

@MainActor @Test func parallelVoiceAvoidsDuplicateAndContextBoundRequests() {
    let group = Infinites()
    let first = group.selected
    #expect(!group.canRunInParallel("Open Chrome", enabled: true))
    first.model.runTask = "List files"
    first.model.phase = .running
    #expect(!group.canRunInParallel("Open Chrome", enabled: false))
    #expect(group.canRunInParallel("open Chrome and find my LinkedIn", enabled: true))
    for text in ["Please list files!", "open it", "open object two", "find the next page", "yes", "send the report"] {
        #expect(!group.canRunInParallel(text, enabled: true))
    }
    let second = group.add()
    second.model.phase = .running
    second.model.runTask = "Find my report"
    #expect(!group.canRunInParallel("Find my report", enabled: true))
    #expect(group.canRunInParallel("Launch Notes", enabled: true))
    group.add().model.phase = .running
    #expect(!group.canRunInParallel("Launch Notes", enabled: true))
}
