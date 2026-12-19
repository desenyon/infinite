import Foundation
import Testing
@testable import Infinite

/// Fixtures never reference a live process, window or workspace selection.
private final class SimulatedWindow {
    let pid: Int32
    var state = ShelfItem.Position.visible
    var retired = false
    var moves: [Bool] = []

    init(_ pid: Int32) { self.pid = pid }

    func item() -> ShelfItem {
        ShelfItem(pid: pid, app: "Test", name: "Document", icon: nil,
                  position: { self.state }, move: { park in
            self.moves.append(park)
            self.state = park ? .parked : .visible
            return true
        }, released: { self.retired })
    }
}

@MainActor private func settle(_ shelf: WindowShelf) async throws {
    for _ in 0..<200 where shelf.busy { try await Task.sleep(for: .milliseconds(10)) }
    try #require(!shelf.busy)
}

@Test func terminatedAndReusedProcessAreNotRestoreTargets() {
    #expect(ShelfItem.ownerPosition(terminated: false, sameInstance: false, hidden: true) == .gone)
    #expect(ShelfItem.ownerPosition(terminated: true, sameInstance: true, hidden: false) == .gone)
    #expect(ShelfItem.ownerPosition(terminated: false, sameInstance: nil, hidden: true) == .unknown)
    #expect(ShelfItem.ownerPosition(terminated: false, sameInstance: true, hidden: true) == .parked)
    #expect(ShelfItem.ownerPosition(terminated: false, sameInstance: true, hidden: false) == .visible)
}

@Test func duplicateSelectionPreservesDistinctWindowsAndReportsLoss() {
    let a = SimulatedWindow(1), b = SimulatedWindow(1), c = SimulatedWindow(2)
    c.state = .gone
    let one = a.item(), two = b.item()
    let result = WindowShelf.transition([one, one, two, c.item()], parking: true)
    #expect(result.kept.map(\.id) == [one.id, two.id])
    #expect(result.failures == 1)
    #expect(a.moves == [true] && b.moves == [true] && c.moves.isEmpty)
}

@Test func outsideMinimizeDuringPreflightIsNeverClaimed() {
    var state = ShelfItem.Position.visible
    let item = ShelfItem(pid: 2, app: "Test", name: "Document", icon: nil,
                         position: { state }, move: { _ in
        state = .parked
        return false
    })
    let result = WindowShelf.transition([item], parking: true)
    #expect(result.kept.isEmpty && result.failures == 1)
}

@Test func transientUnknownDoesNotRepeatMutation() {
    var states: [ShelfItem.Position] = [.visible, .unknown, .parked, .parked, .unknown, .visible]
    var moves: [Bool] = []
    let item = ShelfItem(pid: 2, app: "Test", name: "Document", icon: nil,
                         position: { states.removeFirst() }, move: { moves.append($0); return true })
    let first = WindowShelf.transition([item], parking: true)
    #expect(first.kept.count == 1 && first.failures == 0)
    let second = WindowShelf.transition(first.kept, parking: false)
    #expect(second.kept.isEmpty && second.failures == 0)
    #expect(moves == [true, false])
}

@Test func uncertainDispatchRemainsRestorable() {
    var state = ShelfItem.Position.visible
    var moves: [Bool] = []
    let item = ShelfItem(pid: 3, app: "Test", name: "Document", icon: nil, position: { state }, move: {
        moves.append($0)
        state = $0 ? .unknown : .visible
        return true
    })
    let first = WindowShelf.transition([item], parking: true)
    #expect(first.kept.first?.id == item.id && first.failures == 1)
    let retry = WindowShelf.transition(first.kept, parking: false)
    #expect(retry.kept.first?.id == item.id && retry.failures == 1)
    #expect(moves == [true])
    state = .parked
    #expect(WindowShelf.transition(retry.kept, parking: false).kept.isEmpty)
    #expect(moves == [true, false])
}

@MainActor @Test func reserveWhileParkingAndRestoring() async throws {
    let group = Infinites()
    let a = group.selected, b = group.add()
    let owned = SimulatedWindow(11)
    let conflict = SimulatedWindow(11)
    let independent = SimulatedWindow(12)
    a.shelf.change([owned.item()])
    #expect(a.shelf.busy && !a.shelf.available && !a.canClose)
    b.shelf.change([conflict.item(), independent.item()])
    #expect(!b.shelf.busy && !b.shelf.warning.isEmpty)
    try await settle(a.shelf)
    b.shelf.change([conflict.item()])
    #expect(!b.shelf.busy)
    a.shelf.change()
    b.shelf.change([conflict.item()])
    #expect(!b.shelf.busy)
    try await settle(a.shelf)
    #expect(conflict.moves.isEmpty && independent.moves.isEmpty)
    b.shelf.change([conflict.item()])
    try await settle(b.shelf)
    #expect(b.shelf.parked.count == 1 && b.shelf.warning.isEmpty)
    b.shelf.change()
    try await settle(b.shelf)
    #expect(group.parked == 0 && conflict.moves == [true, false])
}

@MainActor @Test func manualRestoreReleasesLastOwnerOnce() async throws {
    let shelf = WindowShelf()
    var admission: [Bool] = []
    shelf.availability = { admission.append($0) }
    let a = SimulatedWindow(1), b = SimulatedWindow(2)
    shelf.change([a.item(), b.item()])
    a.retired = true
    shelf.reconcile() // AppKit notification while workers are still settling
    try await settle(shelf)
    #expect(shelf.parked.map(\.pid) == [2] && !shelf.available)
    #expect(!admission.contains(true))
    b.retired = true
    shelf.reconcile()
    shelf.reconcile()
    #expect(shelf.available && admission.filter { $0 }.count == 1)
    #expect(a.moves == [true] && b.moves == [true])
}

@MainActor @Test func staleSessionCannotTakeOwnership() {
    let group = Infinites()
    let first = group.selected, next = group.add()
    let item = SimulatedWindow(2).item()
    next.model.question = "Review?"
    next.shelf.change([item])
    #expect(!next.canClose && !next.shelf.busy)
    next.model.question = nil
    next.model.listening = true
    next.shelf.change([item])
    #expect(!next.shelf.busy)
    next.model.listening = false
    next.model.desktopWait = "Read"
    group.close(next)
    #expect(!next.closed)
    next.model.desktopWait = ""
    group.close(next)
    next.shelf.change([item])
    group.select(next)
    #expect(next.closed && !next.shelf.busy && group.selected === first)
    #expect(group.sessions.count == 1)
}

@MainActor @Test func manualUnhideDoesNotResumeActiveWork() async throws {
    let group = Infinites()
    let session = group.selected
    let window = SimulatedWindow(2)
    session.model.phase = .running
    session.shelf.change([window.item()])
    try await settle(session.shelf)
    window.retired = true
    session.shelf.reconcile()
    #expect(!session.shelf.available && !session.shelf.warning.isEmpty)
    window.retired = false // manually hidden again after release
    session.shelf.change()
    #expect(session.shelf.available && window.moves == [true])
}

@Test func windowGroupDispatchesBeforeWaitingForStageManager() throws {
    var submitted: [Int32] = []
    var waitedForFirst = false
    let items = (1...3).map { n -> ShelfItem in
        let pid = Int32(n)
        return ShelfItem(pid: pid, app: "Test", name: "Document", icon: nil, position: {
            if !submitted.contains(pid) { return .visible }
            if submitted.count != 3 { waitedForFirst = true }
            return .thumbnail
        }, move: { park in
            if park { submitted.append(pid) }
            return park
        })
    }
    let result = WindowShelf.transition(items, parking: true)
    #expect(!waitedForFirst && submitted == [1, 2, 3])
    #expect(result.kept.map(\.id) == items.map(\.id))
    #expect(result.failures == 0)
}

@Test func stagedWindowCanSettleBeyondHalfASecond() {
    var dispatched: ContinuousClock.Instant?
    var attempts = 0
    let item = ShelfItem(pid: 1, app: "Test", name: "Document", icon: nil, position: {
        guard let dispatched else { return .visible }
        return dispatched.duration(to: .now) >= .milliseconds(560) ? .thumbnail : .unknown
    }, move: { _ in
        attempts += 1
        dispatched = .now
        return true
    })
    let result = WindowShelf.transition([item], parking: true)
    #expect(result.failures == 0 && attempts == 1)
    #expect(result.kept.first?.id == item.id)
}
