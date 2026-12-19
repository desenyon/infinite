import AppKit
import Observation
import SwiftUI

@MainActor @Observable
final class NotchController {
    let voice = Voice.shared
    let workspace: Infinites
    let open: (InfiniteSession) -> Void
    let create: () -> Void
    var expanded = false
    var picker: InfiniteSession?
    var windows = false
    var choices: [ShelfItem] = []
    var marked = Set<UUID>()
    var loading = false
    private var generation = 0
    @ObservationIgnored private let tab = EdgePanel()
    @ObservationIgnored private let panel = HUDPanel()
    private(set) var edge = TopEdge(display: .zero, usable: .zero, scale: 1)
    private(set) var pinned = false
    private(set) var hidden = false
    var actualTabFrame: CGRect { tab.frame }
    var actualDrawerFrame: CGRect { panel.frame }
    @ObservationIgnored private let floating = HUDPanel()
    @ObservationIgnored private var outside: Any?
    @ObservationIgnored private var displayTimer: Timer?
    @ObservationIgnored private var displayID: Int?
    @ObservationIgnored private var candidate: Int?
    @ObservationIgnored private var lastArea: CGRect = .zero

    private let present: Bool

    init(workspace: Infinites, present: Bool = true, open: @escaping (InfiniteSession) -> Void, create: @escaping () -> Void) {
        self.present = present
        self.workspace = workspace
        self.open = open
        self.create = create
        hidden = present && UserDefaults.standard.bool(forKey: "hideNotch")
        let compact = NSHostingView(rootView: EdgeView(notch: self))
        compact.sizingOptions = []
        tab.contentView = compact
        tab.level = .init(rawValue: NSWindow.Level.statusBar.rawValue + 1)
        tab.hidesOnDeactivate = false
        tab.hasShadow = false
        tab.isMovable = false
        tab.animationBehavior = .none
        let host = NSHostingView(rootView: NotchView(notch: self))
        host.sizingOptions = []
        host.wantsLayer = true
        panel.contentView = host
        panel.hidesOnDeactivate = false
        panel.hasShadow = true
        panel.isMovable = false
        panel.animationBehavior = .none
        let voiceHost = NSHostingView(rootView: FloatingView(notch: self))
        voiceHost.sizingOptions = []
        floating.contentView = voiceHost
        floating.hidesOnDeactivate = false
        floating.isMovable = false
        floating.animationBehavior = .none
        guard present else { position(); return }
        refreshDisplays()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.refreshDisplays() }
        }
    }

    private func refreshDisplays() {
        displayTimer?.invalidate()
        displayTimer = nil
        candidate = nil
        if !NSScreen.screens.contains(where: { $0.companionID == displayID }) {
            pinned = false
            displayID = NSScreen.workingDisplay?.companionID
        }
        position()
        guard NSScreen.screens.count > 1 else { return }
        // A low frequency location sample avoids a global event tap. Two
        // samples on one screen reject transits across intermediate displays.
        let timer = Timer(timeInterval: 0.35, repeats: true) { [weak self] timer in
            MainActor.assumeIsolated {
                guard let self else { timer.invalidate(); return }
                self.followDisplay()
            }
        }
        timer.tolerance = 0.08
        RunLoop.main.add(timer, forMode: .common)
        displayTimer = timer
    }

    func followDisplay(_ screen: NSScreen? = NSScreen.workingDisplay, dragging: Bool = NSEvent.pressedMouseButtons != 0) {
        if let current = tab.screen, current.companionArea != lastArea || tab.frame != edge.frame { position() }
        guard !pinned, !expanded, !voice.visible, !dragging,
              let screen, screen.companionID != displayID else {
            candidate = nil
            return
        }
        if candidate == screen.companionID {
            displayID = candidate
            candidate = nil
            position()
        } else { candidate = screen.companionID }
    }

    func togglePin() {
        pinned.toggle()
        if pinned { displayID = tab.screen?.companionID ?? displayID }
        summon()
    }

    func toggleVisibility() {
        hidden.toggle()
        if present { UserDefaults.standard.set(hidden, forKey: "hideNotch") }
        collapse()
        summon()
    }

    func summon() {
        if !pinned { displayID = NSScreen.workingDisplay?.companionID }
        candidate = nil
        position()
    }

    private static let placementKey = "companionPosition"
    @ObservationIgnored private var placement: CompanionPlacement? = {
        guard let data = UserDefaults.standard.data(forKey: NotchController.placementKey) else { return nil }
        return try? JSONDecoder().decode(CompanionPlacement.self, from: data)
    }()
    private(set) var target = NSRect.zero
    private(set) var size = NotchController.tabSize

    var summary: String {
        if let message = voice.notice { return message }
        if voice.visible {
            if !voice.text.isEmpty { return voice.text }
            if voice.preparing { return "Starting microphone…" }
            if voice.finishing { return "Finishing…" }
            if voice.mode == .hold { return "Release to send" }
            if voice.mode == .dictate { return "Dictating…" }
            return "Listening…"
        }
        let current = workspace.selected
        let task = current.model
        if task.profileApproval != nil { return "Open your LinkedIn profile in Chrome?" }
        if task.lastWasVoice, !task.approvals.isEmpty { return "Review this action to continue" }
        if task.lastWasVoice, let question = task.question, !question.isEmpty { return preview(question) }
        if current.awaiting { return current.activity }
        if current.model.isRunning { return current.model.runTask.isEmpty ? "Working…" : current.model.runTask }
        if workspace.waiting > 0 { return "\(workspace.waiting) waiting" }
        if workspace.running > 0 { return "\(workspace.running) working" }
        if workspace.parked > 0 { return "\(workspace.parked) tucked away" }
        if task.phase == .finished {
            if task.lastWasVoice, !task.answer.isEmpty { return preview(task.answer) }
            return current.activity
        }
        if voice.preparing { return "Starting…" }
        return workspace.sessions.count == 1 ? "Infinite" : current.label
    }

    private func preview(_ value: String) -> String {
        let head = String(value.prefix(180)).split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return value.dropFirst(180).isEmpty ? head : head + "…"
    }

    static let tabSize = CGSize(width: 164, height: 30)
    private(set) var floatingSize = CGSize(width: 82, height: 46)
    private(set) var label: CompanionLayout?
    @ObservationIgnored private var resultTimer: Task<Void, Never>?
    private var showingResult = false

    func showResult() {
        resultTimer?.cancel()
        showingResult = true
        position()
        resultTimer = Task { [weak self] in
            try? await Task.sleep(for: .seconds(6))
            if !Task.isCancelled {
                self?.showingResult = false
                self?.position()
            }
        }
    }

    private func desiredSize(in area: CGRect) -> CGSize {
        if !expanded { return edge.frame.size }
        let width = min(456, max(408, (area.width * 0.145).rounded() * 2))
        let visibleRows = min(6, max(2, Int((area.height * 0.5 - 110) / 64)))
        let height = picker == nil ? 110 + 64 * min(visibleRows, workspace.sessions.count) : 378
        return CGSize(width: width, height: CGFloat(height))
    }

    private var showLabel: Bool {
        voice.visible || workspace.running > 0 || workspace.waiting > 0 || (showingResult && workspace.selected.model.phase == .finished)
    }

    private var controls: Int {
        if voice.notice != nil { return voice.separateTask == nil ? 1 : 2 }
        if !voice.visible {
            let session = workspace.selected
            if session.awaiting { return session.model.isRunning ? 2 : 1 }
            return session.model.isRunning || session.model.phase == .finished ? 1 : 0
        }
        if voice.preparing || voice.finishing { return 1 }
        return !workspace.selected.model.isRunning && !voice.text.isEmpty && voice.mode != .dictate ? 3 : 2
    }

    func position() {
        guard let screen = NSScreen.screens.first(where: { $0.companionID == displayID })
                ?? NSScreen.workingDisplay else { return }
        let area = screen.companionArea
        guard area.width > 40, area.height > 40 else { return }
        lastArea = area
        let nextEdge = TopEdge(screen)
        if nextEdge != edge { edge = nextEdge }
        if tab.frame != nextEdge.frame {
            tab.setFrame(nextEdge.frame, display: present)
        }
        if hidden {
            if tab.isVisible { tab.orderOut(nil) }
        } else if present && !tab.isVisible { tab.orderFrontRegardless() }

        let below = hidden ? area : nextEdge.below(in: area)
        let shelfFrame = expanded
            ? DisplayLayout.shelf(in: below, requested: desiredSize(in: below), scale: screen.backingScaleFactor)
            : nextEdge.frame
        if target != shelfFrame {
            target = shelfFrame
            size = shelfFrame.size
        }
        if expanded {
            if panel.frame != shelfFrame { panel.setFrame(shelfFrame, display: present) }
            if present && !panel.isVisible { panel.orderFrontRegardless() }
        } else if panel.isVisible { panel.orderOut(nil) }
        guard showLabel, !expanded || (voice.visible && area.height - shelfFrame.height >= 178) else {
            if label != nil { label = nil }
            if floating.isVisible { floating.orderOut(nil) }
            return
        }
        let task = workspace.selected.model
        let preview = task.lastWasVoice && (task.needsUser || task.phase == .finished)
        let layout = CompanionLayout(title: summary, controls: controls,
            transcript: voice.visible || preview, available: area.width - 32, keepTail: voice.active)
        label = layout
        let next = CGSize(width: max(82, layout.width + 12), height: layout.height + 62)
        if next != floatingSize { floatingSize = next }
        let fallback = CompanionPlacement(display: screen.companionID, area: area,
            top: CGPoint(x: below.midX, y: below.maxY - 12))
        let anchor = placement.flatMap { $0.display == screen.companionID ? $0 : nil } ?? fallback
        let frame = floatingFrame(anchor, in: area, shelf: shelfFrame)
        if floating.frame != frame { floating.setFrame(frame, display: true) }
        if present && !floating.isVisible {
            floating.alphaValue = 0
            floating.orderFrontRegardless()
            NSAnimationContext.runAnimationGroup { context in
                context.duration = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? 0 : 0.15
                floating.animator().alphaValue = 1
            }
        }
    }

    private func floatingFrame(_ point: CompanionPlacement, in area: CGRect, shelf: CGRect) -> CGRect {
        var frame = point.frame(in: area, size: floatingSize)
        if (!hidden || expanded) && frame.intersects(shelf) && (!expanded || voice.visible) {
            frame.origin.y = max(area.minY + 8, shelf.minY - frame.height - 8)
        }
        return frame
    }

    func drag(to mouse: CGPoint, ended: Bool) {
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(mouse) }) else { return }
        let area = screen.companionArea
        let point = CompanionPlacement(display: screen.companionID, area: area,
                                       top: CGPoint(x: mouse.x, y: mouse.y + 23))
        placement = point
        if displayID != screen.companionID { pinned = false }
        displayID = screen.companionID
        floating.setFrame(floatingFrame(point, in: area, shelf: target), display: true)
        if ended {
            if let data = try? JSONEncoder().encode(point) {
                UserDefaults.standard.set(data, forKey: Self.placementKey)
            }
            position()
        }
    }

    func recenter() {
        placement = nil
        UserDefaults.standard.removeObject(forKey: Self.placementKey)
        summon()
    }

    func expand() {
        expanded = true
        summon()
        if present, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            let fade = CABasicAnimation(keyPath: "opacity")
            fade.fromValue = 0
            fade.toValue = 1
            fade.duration = 0.15
            panel.contentView?.layer?.add(fade, forKey: "reveal")
        }
        if present && outside == nil {
            outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
                MainActor.assumeIsolated { self?.collapse() }
            }
        }
    }

    func back() {
        generation += 1
        choices = []
        marked = []
        picker = nil
        loading = false
        position()
    }

    func collapse() {
        expanded = false
        back()
        if let outside { NSEvent.removeMonitor(outside); self.outside = nil }
    }

    func pick(_ session: InfiniteSession, windows: Bool, candidates: [NSRunningApplication]? = nil) {
        generation += 1
        let request = generation
        session.model.refreshPermissions()
        self.windows = windows && session.model.axTrusted
        picker = session
        marked = []
        choices = []
        position()
        let apps = (candidates ?? ShelfItem.apps()).filter { app in
            !workspace.sessions.contains { $0.shelf.overlaps([app.processIdentifier]) }
        }
        loading = self.windows
        if !self.windows { choices = apps.map(ShelfItem.application); return }
        Task {
            for app in apps {
                guard generation == request else { return }
                let results = await Task.detached(priority: .userInitiated) { ShelfItem.windows(of: app) }.value
                guard generation == request else { return }
                choices.append(contentsOf: results)
            }
            if generation == request { loading = false }
        }
    }

    func minimize() {
        guard let session = picker else { return }
        let targets = choices.filter { marked.contains($0.id) }
        guard !targets.isEmpty, !session.model.needsUser,
              !workspace.sessions.contains(where: { $0.shelf.busy }) else { return }
        session.shelf.change(targets)
        collapse()
    }
}

struct FloatingView: View {
    let notch: NotchController
    @Environment(\.accessibilityReduceMotion) private var reduce
    private let hover = State(initialValue: false)
    private var group: Infinites { notch.workspace }

    var body: some View {
        let v = notch.voice
        let session = group.selected
        let moving = notch.label != nil && (v.active || group.running > group.waiting || hover.wrappedValue)
        return VStack(spacing: 8) {
            Astra(active: moving, level: v.level)
                .frame(width: 80, height: 46)
                .contentShape(Rectangle())
                .onHover { hover.wrappedValue = $0 }
                .scaleEffect(hover.wrappedValue && !reduce ? 1.035 : 1)
                .animation(reduce ? nil : Theme.quick, value: hover.wrappedValue)
                .gesture(DragGesture(minimumDistance: 3, coordinateSpace: .global)
                    .onChanged { _ in notch.drag(to: NSEvent.mouseLocation, ended: false) }
                    .onEnded { _ in notch.drag(to: NSEvent.mouseLocation, ended: true) }
                    .exclusively(before: TapGesture().onEnded { activate() }))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(v.active ? "Finish speaking" : v.notice != nil ? "Dismiss" :
                                    session.awaiting || session.model.phase == .finished ? "Show details" : "Talk to Infinite")
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { activate() }
                .help("Click to talk · Drag to move")
            if let layout = notch.label {
                FloatingLabel(title: notch.summary, layout: layout) {
                    if v.notice != nil {
                        CompactAction(icon: "xmark", title: "Dismiss", perform: v.dismissNotice)
                        if v.separateTask != nil {
                            CompactAction(icon: "plus", title: "Start in a new Infinite", primary: true,
                                          perform: v.startSeparateTask)
                        }
                    } else if v.visible {
                        CompactAction(icon: "xmark", title: "Cancel", perform: v.cancel)
                        if !v.finishing && !v.preparing {
                            if !session.model.isRunning && !v.text.isEmpty && v.mode != .dictate {
                                CompactAction(icon: "pencil", title: "Edit before sending", perform: v.edit)
                            }
                            CompactAction(icon: "arrow.up", title: v.mode == .dictate ? "Insert" : "Send now",
                                          primary: true, perform: v.finish)
                        }
                    } else if let approval = session.model.profileApproval {
                        let run = session.model.runID
                        CompactAction(icon: "xmark", title: "Decline") {
                            session.model.decideProfile(approval, run: run, allow: false)
                        }
                        CompactAction(icon: "checkmark", title: "Open LinkedIn in Chrome", primary: true) {
                            session.model.decideProfile(approval, run: run, allow: true)
                        }
                    } else {
                        if session.model.isRunning {
                            CompactAction(icon: "stop.fill", title: "Stop task", perform: session.model.stop)
                        }
                        if session.awaiting || session.model.phase == .finished {
                            CompactAction(icon: "arrow.up.right", title: session.awaiting ? "Review" : "Show result",
                                          primary: session.awaiting) { notch.open(session) }
                        }
                    }
                }
                .transition(.opacity)
            }
        }
        .frame(width: notch.floatingSize.width, height: notch.floatingSize.height, alignment: .top)
        .environment(\.colorScheme, .dark)
        .animation(reduce ? nil : .easeOut(duration: 0.16), value: notch.label != nil)
        .onChange(of: notch.summary) { notch.position() }
        .onChange(of: v.finishing) { notch.position() }
        .onChange(of: session.model.isRunning) { notch.position() }
        .onChange(of: session.model.phase) { notch.position() }
    }

    private func activate() {
        let v = notch.voice
        if v.notice != nil { v.dismissNotice() }
        else if v.active { v.finish() }
        else if group.selected.awaiting || (notch.label != nil && group.selected.model.phase == .finished) {
            notch.open(group.selected)
        }
        else { v.begin(.speak) }
    }
}

struct NotchView: View {
    let notch: NotchController
    @Environment(\.accessibilityReduceMotion) private var reduce
    private var group: Infinites { notch.workspace }
    private var tint: Color { group.waiting > 0 ? Theme.warn : ice }
    private var ice: Color { Color(hex: 0xA9C7FF) }

    var body: some View {
        Group {
            if let session = notch.picker { picker(session) }
            else { roster }
        }
        .padding(.horizontal, 9)
        .background(Color(hex: 0x0D0E11, 0.97))
        .background(.regularMaterial)
        .clipShape(ShelfShape(radius: 24))
        .frame(width: notch.size.width, height: notch.size.height, alignment: .top)
        .foregroundStyle(Theme.text)
        .environment(\.colorScheme, .dark)
        .buttonStyle(.plain)
        .animation(reduce ? nil : Theme.snappy, value: notch.picker?.id)
    }

    private var roster: some View {
        let voice = notch.voice
        return VStack(spacing: 0) {
            HStack(spacing: 8) {
                Astra().frame(width: 32, height: 20)
                Text("Infinites").font(.system(size: 16, weight: .medium))
                Spacer()
                icon("plus", "New Infinite", notch.create).disabled(voice.visible)
                icon("gearshape", "Settings") {
                    notch.collapse()
                    group.selected.model.onOpenSettings()
                }
                icon("chevron.up", "Collapse", notch.collapse)
            }.frame(height: 52)
            Hairline()
            let rows = VStack(spacing: 0) {
                ForEach(group.sessions) { session in row(session) }
            }
            if CGFloat(group.sessions.count * 64 + 110) <= notch.size.height {
                rows.frame(maxHeight: .infinity, alignment: .top)
            } else {
                ScrollView { rows }.scrollIndicators(.automatic)
            }
            Hairline()
            HStack(spacing: 16) {
                Button { voice.begin(.speak) } label: {
                    HStack(spacing: 7) {
                        Image(systemName: "waveform").foregroundStyle(ice)
                        Text("Speak")
                    }.frame(height: 36).contentShape(Rectangle())
                }.disabled(voice.visible).help("Speak a command now")
                Button { notch.open(group.selected) } label: {
                    Label("Type", systemImage: "keyboard")
                }.disabled(voice.visible).foregroundStyle(Theme.dim).help("Type a command (⌥ Space)")
                Spacer()
                Button {
                    if voice.enabled { voice.setEnabled(false) }
                    else {
                        notch.collapse()
                        group.selected.model.onOpenSettings()
                    }
                } label: {
                    Label(voice.enabled ? "Mute" : "Hey Infinite",
                          systemImage: voice.enabled ? "mic.fill" : "mic")
                }.foregroundStyle(voice.enabled ? ice : Theme.dim)
                    .help(voice.enabled ? "Stop hands-free listening" : "Set up Hey Infinite")
            }.font(.system(size: 12.5, weight: .medium)).frame(height: 56)
        }.padding(.horizontal, 16)
    }

    private func row(_ session: InfiniteSession) -> some View {
        let m = session.model
        let shelf = session.shelf
        let selected = session === group.selected
        let color = session.awaiting || !shelf.warning.isEmpty ? Theme.warn : m.isRunning ? ice : Theme.dim
        return HStack(spacing: 8) {
            Button { notch.open(session) } label: {
                HStack(spacing: 12) {
                    Text(String(session.number)).font(.system(size: 12, weight: .medium)).monospacedDigit()
                        .foregroundStyle(selected ? ice : Theme.dim)
                        .frame(width: 26, height: 26)
                        .background(selected ? ice.opacity(0.15) : .white.opacity(0.055), in: Circle())
                    VStack(alignment: .leading, spacing: 5) {
                        Text(m.runTask.isEmpty ? session.label : m.runTask)
                            .font(.system(size: 13.5, weight: .medium)).lineLimit(1)
                            .help(m.runTask.isEmpty ? session.label : m.runTask)
                        HStack(spacing: 6) {
                            if m.phase == .finished && m.status == "done" {
                                Image(systemName: "checkmark").font(.system(size: 10, weight: .semibold))
                            }
                            Text(shelf.warning.isEmpty ? session.activity : shelf.warning).lineLimit(1)
                            if m.isRunning, !session.awaiting, let start = m.startedAt {
                                Text(start, style: .timer).monospacedDigit().foregroundStyle(Theme.faint).fixedSize()
                            }
                        }.font(.system(size: 12)).foregroundStyle(color)
                    }
                    Spacer(minLength: 0)
                }.contentShape(Rectangle())
            }
            .disabled(group.selected.model.listening)
            .accessibilityLabel("\(session.label), \(session.activity), \(m.runTask)")
            .accessibilityAddTraits(selected ? .isSelected : [])
            if let name = shelf.stagedAppName, shelf.parked.isEmpty {
                Button { shelf.bringForward() } label: {
                    Label("Show", systemImage: "macwindow.on.rectangle")
                        .font(.system(size: 11.5, weight: .medium)).padding(.horizontal, 8)
                        .frame(height: 28).background(.white.opacity(0.09), in: Capsule())
                }.disabled(shelf.busy || group.selected.model.listening)
                    .accessibilityLabel("Show \(name) in Stage Manager")
                    .help("Bring \(name) to the front")
            }
            if !shelf.parked.isEmpty {
                Button {
                    if session !== group.selected { group.select(session) }
                    shelf.change()
                } label: {
                    HStack(spacing: 5) {
                        HStack(spacing: -5) {
                            ForEach(shelf.parked.prefix(3)) { item in
                                if let icon = item.icon { Image(nsImage: icon).resizable().frame(width: 17, height: 17) }
                            }
                        }
                        Text("Pull out").font(.system(size: 11.5, weight: .medium))
                    }
                    .padding(.horizontal, 8).frame(height: 28).background(.white.opacity(0.09), in: Capsule())
                }.disabled(shelf.busy || group.selected.model.listening).help("Restore \(shelf.parked.count) items")
            } else {
                icon("arrow.down.right.and.arrow.up.left", "Minimize apps or windows") {
                    notch.pick(session, windows: AXIsProcessTrusted())
                }.disabled(shelf.busy || m.listening || m.needsUser || group.sessions.contains(where: { $0.shelf.busy }))
            }
            if m.isRunning {
                icon("stop.fill", "Stop \(session.label)", m.stop)
            } else if group.sessions.count > 1 && session.canClose {
                icon("xmark", "Close \(session.label)") { group.close(session) }
            }
        }
        .frame(height: 64)
        .overlay(alignment: .bottom) {
            if session !== group.sessions.last { Hairline().padding(.leading, 36) }
        }
    }

    private func picker(_ session: InfiniteSession) -> some View {
        VStack(spacing: 10) {
            HStack {
                icon("chevron.left", "Back", notch.back)
                Text(session.label).font(.system(size: 14, weight: .semibold))
                Spacer()
                if AXIsProcessTrusted() {
                    Picker("Scope", selection: Binding(get: { notch.windows }, set: { notch.pick(session, windows: $0) })) {
                        Text("Windows").tag(true)
                        Text("Apps").tag(false)
                    }.labelsHidden().pickerStyle(.segmented).frame(width: 155)
                } else {
                    Button("Enable Accessibility") { Permissions.requestAccessibility() }.foregroundStyle(tint)
                }
            }.frame(height: 34)
            Text(notch.windows ? "Select windows from any display." : "Hide entire apps. Stage Manager controls where they return.")
                .foregroundStyle(Theme.dim).frame(maxWidth: .infinity, alignment: .leading)
            ScrollView {
                VStack(spacing: 2) {
                    ForEach(notch.choices) { item in
                        Button {
                            if !notch.marked.insert(item.id).inserted { notch.marked.remove(item.id) }
                        } label: {
                            HStack(spacing: 10) {
                                if let image = item.icon { Image(nsImage: image).resizable().frame(width: 25, height: 25) }
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 6) {
                                        Text(item.app).fontWeight(.medium).lineLimit(1)
                                        if let display = item.displayName {
                                            Text(display).font(.system(size: 11)).foregroundStyle(Theme.dim)
                                                .lineLimit(1).truncationMode(.middle)
                                        }
                                    }
                                    if notch.windows {
                                        Text(item.name).font(.system(size: 11)).foregroundStyle(Theme.dim).lineLimit(1)
                                    }
                                }
                                Spacer()
                                Image(systemName: notch.marked.contains(item.id) ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(notch.marked.contains(item.id) ? tint : Theme.faint)
                            }.padding(.horizontal, 10).frame(height: 43).contentShape(Rectangle())
                        }
                        .background(.white.opacity(notch.marked.contains(item.id) ? 0.09 : 0.035), in: RoundedRectangle(cornerRadius: 10))
                    }
                    if notch.loading { ProgressView().controlSize(.small).padding() }
                    else if notch.choices.isEmpty { Text("No available items").foregroundStyle(Theme.dim).padding() }
                }
            }
            HStack {
                Text("\(notch.marked.count) selected").foregroundStyle(Theme.faint)
                Spacer()
                Button(notch.windows ? "Minimize" : "Hide apps", action: notch.minimize)
                    .buttonStyle(GlassButtonStyle(prominent: true)).disabled(notch.marked.isEmpty)
            }.frame(height: 34)
        }.font(.system(size: 12.5)).padding(.horizontal, 28).padding(.vertical, 12)
    }

    private func icon(_ name: String, _ label: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: name).font(.system(size: 12, weight: .medium))
                .foregroundStyle(Theme.dim).frame(width: 28, height: 28).contentShape(Rectangle())
        }.buttonStyle(ShelfButtonStyle()).help(label).accessibilityLabel(label)
    }
}
