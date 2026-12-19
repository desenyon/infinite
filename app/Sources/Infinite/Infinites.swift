import AppKit
import Observation

@MainActor @Observable
final class InfiniteSession: Identifiable {
    let id = UUID()
    let number: Int
    let model = AppModel()
    let shelf = WindowShelf()
    @ObservationIgnored let host = HostProcess()
    @ObservationIgnored private var existingPanel: PanelController?
    @ObservationIgnored private var existingSettings: SettingsController?
    var panel: PanelController {
        if let existingPanel { return existingPanel }
        let controller = PanelController(model: model)
        existingPanel = controller
        return controller
    }
    var settings: SettingsController {
        if let existingSettings { return existingSettings }
        let controller = SettingsController(model: model)
        existingSettings = controller
        return controller
    }
    @ObservationIgnored var overlay: OverlayController?
    @ObservationIgnored var restarts = 0
    @ObservationIgnored var closed = false

    init(number: Int) { self.number = number }

    var label: String { "Infinite \(number)" }
    var awaiting: Bool { model.needsUser || !model.desktopWait.isEmpty }
    var canClose: Bool {
        !closed && !awaiting && !model.isRunning && !model.listening && model.loginPending == nil && shelf.available
    }

    var activity: String {
        if shelf.busy { return "Moving windows" }
        if !model.desktopWait.isEmpty { return shelf.parked.isEmpty ? "Open to continue" : "Pull out to continue" }
        if !model.approvals.isEmpty { return "Review requested" }
        if model.question != nil { return "Question for you" }
        if model.listening { return "Listening" }
        if case .failed = model.hostState { return "Host unavailable" }
        if model.isRunning { return model.currentAction.isEmpty ? "Working" : model.currentAction }
        if model.phase == .finished { return model.status == "done" ? "Done" : model.status.capitalized }
        return model.hostState == .starting ? "Starting" : "Ready"
    }

    func dismissWindows() {
        existingPanel?.dismiss()
        existingSettings?.close()
    }

    func shutdown() {
        guard !closed else { return }
        closed = true
        dismissWindows()
        shelf.availability = { _ in }
        shelf.canPark = { _ in false }
        host.onExit = nil
        host.onMessage = nil
        host.stop()
    }
}

@MainActor @Observable
final class Infinites {
    private(set) var sessions: [InfiniteSession]
    private(set) var selected: InfiniteSession
    private var sequence = 1
    var running: Int { sessions.filter { $0.model.isRunning }.count }
    var waiting: Int { sessions.filter(\.awaiting).count }
    var parked: Int { sessions.reduce(0) { $0 + $1.shelf.parked.count } }

    init() {
        let first = InfiniteSession(number: 1)
        selected = first
        sessions = [first]
        configure(first)
    }

    // The picker is just a snapshot. Reserve PIDs on the main actor before
    // yielding to AX, including when several sessions submit stale choices.
    private func configure(_ session: InfiniteSession) {
        session.shelf.mayResume = { [weak session] in
            guard let session else { return false }
            return !session.closed && !session.model.isRunning && !session.awaiting
        }
        session.shelf.canPark = { [weak self, weak session] pids in
            guard let self, let session, !session.closed, !session.model.needsUser,
                  !session.model.listening, self.sessions.contains(where: { $0 === session }) else { return false }
            return !self.sessions.contains { $0 !== session && $0.shelf.overlaps(pids) }
        }
    }

    /// Only split a self-contained request. Don't send an answer to a
    /// pending question, or a reference to an existing object, to a new host.
    func canRunInParallel(_ task: String, enabled: Bool) -> Bool {
        guard enabled, selected.model.isRunning, selected.shelf.available, running < 3 else { return false }
        let words = task.lowercased().split { !$0.isLetter && !$0.isNumber }
        let command = words.drop(while: { $0 == "please" })
        guard command.count >= 2, let first = command.first,
              ["open", "launch", "list", "find", "search"].contains(first),
              command.dropFirst().allSatisfy({ !["it", "them", "this", "that", "these", "those", "there",
                                                   "same", "previous", "again", "instead", "object", "one",
                                                   "first", "second", "last", "next", "other"].contains($0) })
        else { return false }
        return !sessions.contains { session in
            guard session.model.isRunning else { return false }
            let current = session.model.runTask.lowercased().split { !$0.isLetter && !$0.isNumber }
            return current.drop(while: { $0 == "please" }).elementsEqual(command)
        }
    }

    func add() -> InfiniteSession {
        sequence += 1
        let next = InfiniteSession(number: sequence)
        sessions.append(next)
        configure(next)
        return next
    }

    func select(_ session: InfiniteSession) {
        guard !selected.model.listening, !session.closed, selected !== session,
              sessions.contains(where: { $0 === session }) else { return }
        selected.dismissWindows()
        selected.host.send(["type": "desktop", "available": false])
        selected = session
        session.host.send(["type": "desktop", "available": session.shelf.available])
    }

    func close(_ session: InfiniteSession) {
        guard sessions.count > 1, session.canClose, sessions.contains(where: { $0 === session }) else { return }
        if selected === session {
            guard let next = sessions.first(where: { $0 !== session && !$0.closed }) else { return }
            select(next)
            guard selected === next else { return }
        }
        sessions.removeAll { $0 === session }
        session.shutdown()
    }
}
