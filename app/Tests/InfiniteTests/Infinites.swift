import AppKit
import SwiftUI
import Testing
@testable import Infinite

private class FakeWindow {
    var state: ShelfItem.Position = .visible
    var fail = false
    var moves: [Bool] = []
    var item: ShelfItem {
        ShelfItem(pid: 123, app: "Sample", name: "Document", icon: nil, position: { self.state },
                  move: { parking in
            self.moves.append(parking)
            if self.fail { return false }
            self.state = parking ? .parked : .visible
            return true
        })
    }
}

@Test func restoreExactWindowGroup() {
    let windows = [FakeWindow(), FakeWindow(), FakeWindow(), FakeWindow()]
    windows[3].state = .parked
    let selection = windows.map(\.item)
    let first = WindowShelf.transition(selection, parking: true)
    #expect(first.kept.map(\.id) == selection.prefix(3).map(\.id))
    #expect(windows[3].moves.isEmpty)
    windows[0].state = .visible // user restored it
    windows[1].state = .gone
    windows[2].fail = true
    let retry = WindowShelf.transition(first.kept, parking: false)
    #expect(retry.kept.map(\.id) == [selection[2].id])
    #expect(retry.failures == 1)
    #expect(windows[0].moves == [true] && windows[1].moves == [true])
    windows[2].fail = false
    #expect(WindowShelf.transition(retry.kept, parking: false).kept.isEmpty)
    #expect(windows[2].state == .visible)
}

@MainActor @Test func independentSessionsAndNotch() throws {
    _ = NSApplication.shared
    let group = Infinites()
    let a = group.selected, b = group.add(), c = group.add()
    var commands: [Int] = []
    for s in group.sessions {
        let n = s.number
        s.model.send = { _ in commands.append(n) }
        s.model.hostState = .ready
    }
    a.model.runTask = "Summarize the design review"
    a.model.phase = .running
    a.model.startedAt = Date(timeIntervalSinceNow: -42)
    b.model.runTask = "Move the release meeting to Friday"
    b.model.phase = .running
    b.model.apply(["type":"approval", "id": 1, "command":"Move meeting", "reason":"object"])
    c.model.runTask = "Verify the invoice totals"
    c.model.phase = .finished
    c.model.status = "done"
    group.select(b)
    #expect(group.waiting == 1 && group.running == 2)
    #expect(group.selected === b && !b.canClose && a.model.approvals.isEmpty)
    if let output = ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"] {
        let notch = NotchController(workspace: group, present: false, open: { _ in }, create: {})
        notch.expand()
        let renderer = ImageRenderer(content: NotchView(notch: notch))
        renderer.scale = 2
        let rep = NSBitmapImageRep(cgImage: try #require(renderer.cgImage))
        let data = try #require(rep.representation(using: .png, properties: [:]))
        try data.write(to: URL(fileURLWithPath: output))
        notch.collapse()
    }
    b.model.approve(b.model.approvals[0], false)
    a.model.stop()
    #expect(commands == [2, 1])
    group.close(a)
    #expect(group.sessions.count == 3)
    group.close(c)
    #expect(group.sessions.count == 2 && c.closed)
}

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_BIN"] != nil))
func threeRealHosts() async throws {
    let group = Infinites()
    let sessions = [group.selected, group.add(), group.add()]
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    defer {
        sessions.forEach { $0.host.stop() }
        try? FileManager.default.removeItem(at: root)
    }
    var ready = Set<Int>(), pending = [Int: Int](), outcomes = [Int: String]()
    var calls = 0
    for session in sessions {
        let n = session.number
        try "source \(n)".write(to: root.appendingPathComponent("input\(n).txt"), atomically: true, encoding: .utf8)
        session.host.onMessage = { m in
            switch m.str("type") {
            case "ready": ready.insert(n)
            case "approval": pending[n] = m.int("id")
            case "step": calls += 1
            case "finish": outcomes[n] = m.str("status")
            default: break
            }
        }
        try session.host.start(environment: ["INFINITE_HOME": root.path, "HOME": root.path])
    }
    for _ in 0..<200 where ready.count < 3 { try await Task.sleep(for: .milliseconds(50)) }
    try #require(ready.count == 3)
    for s in sessions {
        s.host.send(["type": "start", "mode": "confirm", "cwd": root.path, "provider": "native",
                     "task": "copy input\(s.number).txt to output\(s.number).txt"])
    }
    for _ in 0..<200 where pending.count < 3 { try await Task.sleep(for: .milliseconds(50)) }
    try #require(pending.count == 3)
    sessions[1].host.send(["type": "stop"])
    for s in [sessions[2], sessions[0]] {
        s.host.send(["type": "approve", "id": pending[s.number]!, "allow": true])
    }
    for _ in 0..<200 where outcomes.count < 3 { try await Task.sleep(for: .milliseconds(50)) }
    #expect(outcomes[1] == "done" && outcomes[3] == "done")
    #expect(outcomes[2] == "interrupted" || outcomes[2] == "denied")
    #expect(calls == 0)
    #expect(!FileManager.default.fileExists(atPath: root.appendingPathComponent("output2.txt").path))
    for n in [1, 3] {
        let body = try String(contentsOf: root.appendingPathComponent("output\(n).txt"), encoding: .utf8)
        #expect(body == "source \(n)")
    }
}

@MainActor @Test func sessionShelfLifecycle() async throws {
    _ = NSApplication.shared
    let group = Infinites()
    let a = group.selected
    let b = group.add()
    let windows = [FakeWindow(), FakeWindow(), FakeWindow()]
    let controller = NotchController(workspace: group, present: false, open: { _ in }, create: {})
    controller.expand()
    #expect(controller.expanded && controller.size.height == 238)
    controller.picker = a
    controller.choices = windows.map(\.item)
    controller.marked = Set(controller.choices.map(\.id))
    controller.minimize()
    while a.shelf.busy { try await Task.sleep(for: .milliseconds(10)) }
    #expect(!controller.expanded && controller.size == controller.edge.frame.size)
    #expect(group.parked == 3 && !a.canClose && b.shelf.parked.isEmpty)
    group.select(b)
    group.close(a)
    #expect(group.sessions.count == 2 && group.selected === b)
    group.select(a)
    a.shelf.change()
    while a.shelf.busy { try await Task.sleep(for: .milliseconds(10)) }
    #expect(group.parked == 0 && windows.allSatisfy { $0.moves == [true, false] })
    group.close(a)
    #expect(group.sessions.count == 1 && group.selected === b)
}

@MainActor @Test func monitorHandoff() {
    _ = NSApplication.shared
    let group = Infinites()
    let notch = NotchController(workspace: group, present: false, open: { _ in }, create: {})
    for display in NSScreen.screens {
        let previous = notch.target
        notch.followDisplay(display, dragging: true)
        notch.followDisplay(display, dragging: false)
        #expect(notch.target == previous)
        notch.followDisplay(display, dragging: false)
        #expect(display.frame.contains(notch.target))
        #expect(notch.actualTabFrame == notch.target)
        #expect(notch.target.maxY == display.frame.maxY)
        #expect(abs(notch.target.midX - display.frame.midX) <= 0.5)
    }
    notch.expand()
    let expanded = notch.target
    for display in NSScreen.screens {
        notch.followDisplay(display, dragging: false)
        notch.followDisplay(display, dragging: false)
        #expect(notch.target == expanded)
    }
    notch.collapse()
}
