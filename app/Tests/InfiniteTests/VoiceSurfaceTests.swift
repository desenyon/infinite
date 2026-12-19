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
        #expect(model.profileApproval == nil)
        model.decideProfile(unsafe, run: "abc", allow: true)
    }
    model.approvals = [approval, approval]
    #expect(model.profileApproval == nil)
    model.approvals = [approval]
    model.runProvider = "chatgpt"
    #expect(model.profileApproval == nil)
    model.runProvider = "native"
    #expect(model.profileApproval == approval)
    #expect(notch.summary == "Open your LinkedIn profile in Chrome?")
    model.decideProfile(approval, run: "stale", allow: true)
    model.listening = true
    model.decideProfile(approval, run: "abc", allow: true)
    model.listening = false
    #expect(sent.isEmpty)
    model.decideProfile(approval, run: "abc", allow: true)
    model.decideProfile(approval, run: "abc", allow: true)
    #expect(sent.count == 1 && sent.first?.str("type") == "approve" && sent.first?.bool("allow") == true)
    model.apply(["type": "ask", "question": "Which browser should I use?"])
    #expect(notch.summary == "Which browser should I use?")
    model.apply(["type": "finish", "status": "done", "answer": "Opened in Chrome."])
    #expect(notch.summary == "Opened in Chrome.")
}
