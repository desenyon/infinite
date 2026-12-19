import AppKit
import Observation

@MainActor @Observable
final class InfiniteSession: Identifiable {
    let id = UUID()
    let number: Int
    let model = AppModel()
    let shelf = WindowShelf()
    @ObservationIgnored let host = HostProcess()
    @ObservationIgnored lazy var panel = PanelController(model: model)
    @ObservationIgnored lazy var settings = SettingsController(model: model)
    @ObservationIgnored var overlay: OverlayController?
    @ObservationIgnored var restarts = 0
    @ObservationIgnored var closed = false

    init(number: Int) { self.number = number }

    var label: String { "Infinite \(number)" }
    var awaiting: Bool { model.needsUser || !model.desktopWait.isEmpty }
    var canClose: Bool {
        !model.isRunning && !model.listening && model.loginPending == nil && !shelf.busy && shelf.parked.isEmpty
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

    func shutdown() {
        closed = true
        panel.dismiss()
        settings.close()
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
    }

    func add() -> InfiniteSession {
        sequence += 1
        let next = InfiniteSession(number: sequence)
        sessions.append(next)
        return next
    }

    func select(_ session: InfiniteSession) {
        guard !selected.model.listening, selected !== session, sessions.contains(where: { $0 === session }) else { return }
        selected.panel.dismiss()
        selected.settings.close()
        selected.host.send(["type": "desktop", "available": false])
        selected = session
        session.host.send(["type": "desktop", "available": session.shelf.parked.isEmpty && !session.shelf.busy])
    }

    func close(_ session: InfiniteSession) {
        guard sessions.count > 1, session.canClose, sessions.contains(where: { $0 === session }) else { return }
        if selected === session, let next = sessions.first(where: { $0 !== session }) { select(next) }
        sessions.removeAll { $0 === session }
        session.shutdown()
    }
}
