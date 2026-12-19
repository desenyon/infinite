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
    @ObservationIgnored private let panel = HUDPanel()
    @ObservationIgnored private var outside: Any?

    init(workspace: Infinites, open: @escaping (InfiniteSession) -> Void, create: @escaping () -> Void) {
        self.workspace = workspace
        self.open = open
        self.create = create
        let host = NSHostingView(rootView: NotchView(notch: self))
        host.sizingOptions = []
        panel.contentView = host
        panel.hidesOnDeactivate = false
        panel.hasShadow = true
        panel.isMovable = false
        panel.animationBehavior = .none
        position()
        panel.orderFrontRegardless()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.position() }
        }
    }

    private static let placementKey = "companionPosition"
    @ObservationIgnored private var placement: CompanionPlacement? = {
        guard let data = UserDefaults.standard.data(forKey: NotchController.placementKey) else { return nil }
        return try? JSONDecoder().decode(CompanionPlacement.self, from: data)
    }()
    private var target = NSRect.zero
    private(set) var size = CGSize(width: 128, height: 92)

    var summary: String {
        if let message = voice.notice { return message }
        if voice.visible {
            if !voice.text.isEmpty { return voice.text }
            if voice.preparing { return "Starting microphone…" }
            if voice.finishing { return "Finishing…" }
            if voice.mode == .hold { return "Release to send" }
            if voice.mode == .dictate { return "Dictating…" }
            return voice.endpoint == .explicit ? "Listening · say “send it” to finish" : "Listening…"
        }
        let current = workspace.selected
        if current.awaiting { return current.activity }
        if current.model.isRunning { return current.model.runTask.isEmpty ? "Working…" : current.model.runTask }
        if workspace.waiting > 0 { return "\(workspace.waiting) waiting" }
        if workspace.running > 0 { return "\(workspace.running) working" }
        if workspace.parked > 0 { return "\(workspace.parked) tucked away" }
        if current.model.phase == .finished { return current.activity }
        if voice.preparing { return "Starting…" }
        return workspace.sessions.count == 1 ? "Infinite" : current.label
    }

    private var desiredSize: CGSize {
        if expanded && !voice.visible {
            return CGSize(width: 396, height: picker == nil ? 110 + 64 * min(5, workspace.sessions.count) : 378)
        }
        let labelWidth = (summary as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 12, weight: .medium)]).width
        if voice.visible {
            return CGSize(width: voice.notice == nil ? 340 : 288, height: 124)
        }
        return CGSize(width: min(236, max(112, ceil(labelWidth) + 66)), height: 94)
    }

    func position() {
        guard let screen = NSScreen.screens.first(where: { $0.companionID == placement?.display })
                ?? NSScreen.screens.first else { return }
        let area = screen.companionArea
        let fallback = CompanionPlacement(display: screen.companionID, area: area,
                                           top: CGPoint(x: area.midX, y: area.maxY - 12))
        let point = placement?.display == screen.companionID ? placement ?? fallback : fallback
        move(to: point.frame(in: area, size: desiredSize), animated: true)
    }

    func drag(to mouse: CGPoint, ended: Bool) {
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(mouse) }) else { return }
        let area = screen.companionArea
        let point = CompanionPlacement(display: screen.companionID, area: area,
                                       top: CGPoint(x: mouse.x, y: mouse.y + 30))
        placement = point
        move(to: point.frame(in: area, size: desiredSize), animated: false)
        if ended, let data = try? JSONEncoder().encode(point) {
            UserDefaults.standard.set(data, forKey: Self.placementKey)
        }
    }

    func recenter() {
        placement = nil
        UserDefaults.standard.removeObject(forKey: Self.placementKey)
        position()
    }

    private func move(to frame: CGRect, animated: Bool) {
        guard target != frame else { return }
        target = frame
        if size != frame.size { size = frame.size }
        guard animated, panel.isVisible, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else {
            panel.setFrame(frame, display: true)
            return
        }
        NSAnimationContext.runAnimationGroup { animation in
            animation.duration = 0.24
            animation.timingFunction = CAMediaTimingFunction(controlPoints: 0.2, 0.92, 0.25, 1)
            panel.animator().setFrame(frame, display: true)
        }
    }

    func expand() {
        expanded = true
        position()
        if outside == nil {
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

    func pick(_ session: InfiniteSession, windows: Bool) {
        generation += 1
        let request = generation
        session.model.refreshPermissions()
        self.windows = windows && session.model.axTrusted
        picker = session
        marked = []
        choices = []
        position()
        let occupied = Set(workspace.sessions.flatMap { $0.shelf.parked.map(\.pid) })
        let apps = ShelfItem.apps().filter { !occupied.contains($0.processIdentifier) }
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

struct NotchView: View {
    let notch: NotchController
    @Environment(\.accessibilityReduceMotion) private var reduce
    private let hover = State(initialValue: false)
    private var group: Infinites { notch.workspace }
    private var tint: Color { group.waiting > 0 ? Theme.warn : Color(hex: 0xA9C7FF) }

    var body: some View {
        Group {
            if !notch.expanded || notch.voice.visible {
                compact
            } else {
                Group {
                    if let session = notch.picker { picker(session) }
                    else { roster }
                }
                .background(.regularMaterial)
                .background(Color(hex: 0x111322, 0.85))
                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .strokeBorder(.white.opacity(0.14), lineWidth: 1))
                .transition(reduce ? .opacity : .scale(scale: 0.8, anchor: .top).combined(with: .opacity))
            }
        }
        .frame(width: notch.size.width, height: notch.size.height, alignment: .top)
        .fixedSize()
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .top)
        .foregroundStyle(Theme.text)
        .environment(\.colorScheme, .dark)
        .buttonStyle(.plain)
        .animation(reduce ? nil : .easeOut(duration: 0.2), value: notch.expanded)
        .onChange(of: group.sessions.count) { notch.position() }
        .onChange(of: notch.summary) { notch.position() }
    }

    private var compact: some View {
        let v = notch.voice
        let session = group.selected
        return VStack(spacing: -2) {
            InfiniteOrb(active: v.active || group.running > 0 || hover.wrappedValue, level: v.level)
                .contentShape(Circle())
                .onHover { hover.wrappedValue = $0 }
                .scaleEffect(hover.wrappedValue && !reduce ? 1.055 : 1)
                .animation(reduce ? nil : Theme.quick, value: hover.wrappedValue)
                .gesture(DragGesture(minimumDistance: 3, coordinateSpace: .global)
                    .onChanged { _ in notch.drag(to: NSEvent.mouseLocation, ended: false) }
                    .onEnded { _ in notch.drag(to: NSEvent.mouseLocation, ended: true) }
                    .exclusively(before: TapGesture().onEnded { activate() }))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(v.visible ? "Cancel voice" : "Show Infinites")
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { activate() }
                .help("Drag to move Infinite")
            FloatingLabel(title: notch.summary, lines: v.visible ? 3 : 1) {
                if v.notice != nil {
                    OrbControl(icon: "xmark", title: "Dismiss", perform: v.dismissNotice)
                } else if v.visible {
                    OrbControl(icon: "xmark", title: "Cancel", perform: v.cancel)
                    if !v.finishing && !v.preparing {
                        if !session.model.isRunning && !v.text.isEmpty && v.mode != .dictate {
                            OrbControl(icon: "pencil", title: "Edit before sending", perform: v.edit)
                        }
                        OrbControl(icon: "arrow.up", title: v.mode == .dictate ? "Insert" : "Send", perform: v.finish)
                    }
                } else {
                    if v.armed {
                        Button { v.setEnabled(false) } label: {
                            Image(systemName: "mic.fill").font(.system(size: 11)).foregroundStyle(ice)
                                .frame(width: 17, height: 21).contentShape(Rectangle())
                        }.accessibilityLabel("Mute Hey Infinite").help("Mute Hey Infinite")
                    }
                    if session.model.isRunning {
                        OrbControl(icon: "stop.fill", title: "Stop task", perform: session.model.stop)
                    } else {
                        OrbControl(icon: "waveform", title: "Speak") { v.begin(.speak) }
                    }
                }
            }
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func activate() {
        if notch.voice.notice != nil { notch.voice.dismissNotice() }
        else if notch.voice.visible { notch.voice.cancel() }
        else { notch.expand() }
    }

    private var ice: Color { Color(hex: 0xA9C7FF) }

    private var roster: some View {
        let voice = notch.voice
        return VStack(spacing: 0) {
            HStack(spacing: 8) {
                Astra().frame(width: 32, height: 20)
                Text("Infinites").font(.system(size: 16, weight: .medium))
                Spacer()
                icon("plus", "New Infinite", notch.create)
                icon("gearshape", "Settings") {
                    notch.collapse()
                    group.selected.model.onOpenSettings()
                }
                icon("chevron.up", "Collapse", notch.collapse)
            }.frame(height: 52)
            Hairline()
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(group.sessions) { session in row(session) }
                }
            }.scrollIndicators(.hidden)
            Hairline()
            HStack(spacing: 14) {
                Button { voice.begin(.speak) } label: {
                    HStack(spacing: 7) {
                        Image(systemName: "waveform").foregroundStyle(ice)
                        Text("Speak")
                    }.frame(height: 36).contentShape(Rectangle())
                }.help("Speak a command now")
                Button { notch.open(group.selected) } label: {
                    Label("Type", systemImage: "keyboard")
                }.foregroundStyle(Theme.dim).help("Type a command (⌥ Space)")
                Spacer()
                Button {
                    if voice.enabled { voice.setEnabled(false) }
                    else {
                        notch.collapse()
                        group.selected.model.onOpenSettings()
                    }
                } label: {
                    Label(voice.enabled ? "Mute Hey Infinite" : "Hey Infinite…",
                          systemImage: voice.enabled ? "mic.fill" : "mic")
                }.foregroundStyle(voice.enabled ? ice : Theme.dim)
            }.font(.system(size: 12.5, weight: .medium)).frame(height: 56)
        }.padding(.horizontal, 20)
    }

    private func row(_ session: InfiniteSession) -> some View {
        let m = session.model
        let shelf = session.shelf
        let selected = session === group.selected
        let color = session.awaiting || !shelf.warning.isEmpty ? Theme.warn : m.isRunning ? ice : Theme.dim
        return HStack(spacing: 8) {
            Button { notch.open(session) } label: {
                HStack(spacing: 12) {
                    Text(String(session.number)).font(Theme.mono(12, .medium))
                        .foregroundStyle(selected ? ice : Theme.faint)
                        .frame(width: 24, height: 28)
                        .overlay(alignment: .leading) {
                            if selected { Capsule().fill(ice).frame(width: 2, height: 20) }
                        }
                    VStack(alignment: .leading, spacing: 5) {
                        Text(m.runTask.isEmpty ? session.label : m.runTask)
                            .font(.system(size: 14, weight: .medium)).lineLimit(1)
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
            .accessibilityLabel("\(session.label), \(session.activity), \(m.runTask)")
            .accessibilityAddTraits(selected ? .isSelected : [])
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
                icon("rectangle.compress.vertical", "Minimize apps or windows") {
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
            Text(notch.windows ? "Choose individual windows to minimize." : "Hide all windows of each selected app.")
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
                                    Text(item.app).fontWeight(.medium)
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
                .foregroundStyle(Theme.dim).frame(width: 25, height: 26).contentShape(Rectangle())
        }.help(label).accessibilityLabel(label)
    }
}
