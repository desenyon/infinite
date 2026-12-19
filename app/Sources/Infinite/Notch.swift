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
        panel.hasShadow = false
        panel.isMovable = false
        panel.animationBehavior = .none
        position()
        panel.orderFrontRegardless()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.position() }
        }
    }

    var size: CGSize {
        if voice.visible { return CGSize(width: 420, height: voice.notice == nil ? 200 : 80) }
        if !expanded { return CGSize(width: 188, height: 28) }
        return CGSize(width: 448, height: picker == nil ? 110 + 64 * min(5, workspace.sessions.count) : 378)
    }

    private var target = NSRect.zero

    func position() {
        guard let screen = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }) ?? NSScreen.main else { return }
        let y = screen.frame.maxY - screen.safeAreaInsets.top
        let top = screen.safeAreaInsets.top > 0 ? y : min(y, screen.visibleFrame.maxY)
        let frame = CGRect(x: (screen.frame.midX - size.width / 2).rounded(), y: top - size.height,
                           width: size.width, height: size.height)
        guard target != frame else { return }
        target = frame
        guard panel.isVisible, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else {
            panel.setFrame(frame, display: true)
            return
        }
        NSAnimationContext.runAnimationGroup { animation in
            animation.duration = frame.height > panel.frame.height ? 0.32 : 0.22
            animation.timingFunction = CAMediaTimingFunction(controlPoints: 0.19, 0.92, 0.28, 1)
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

struct Lip: Shape {
    func path(in rect: CGRect) -> Path {
        let w = rect.width, h = rect.height
        let r = min(28, h * 0.48)
        var p = Path()
        p.move(to: .zero)
        p.addQuadCurve(to: CGPoint(x: 8, y: 8), control: CGPoint(x: 8, y: 0))
        p.addLine(to: CGPoint(x: 8, y: h - r))
        p.addQuadCurve(to: CGPoint(x: 8 + r, y: h), control: CGPoint(x: 8, y: h))
        p.addLine(to: CGPoint(x: w - r - 8, y: h))
        p.addQuadCurve(to: CGPoint(x: w - 8, y: h - r), control: CGPoint(x: w - 8, y: h))
        p.addLine(to: CGPoint(x: w - 8, y: 8))
        p.addQuadCurve(to: CGPoint(x: w, y: 0), control: CGPoint(x: w - 8, y: 0))
        p.closeSubpath()
        return p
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
            if notch.voice.visible {
                VoiceSurface(voice: notch.voice, session: group.selected)
            } else if !notch.expanded {
                compact
            } else if let session = notch.picker {
                picker(session)
            } else {
                roster
            }
        }
        .frame(width: notch.size.width, height: notch.size.height)
        .fixedSize()
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .top)
        .background(.black)
        .clipShape(Lip())
        .foregroundStyle(Theme.text)
        .environment(\.colorScheme, .dark)
        .buttonStyle(.plain)
        .animation(reduce ? nil : .easeOut(duration: 0.19), value: notch.expanded)
        .animation(reduce ? nil : .easeOut(duration: 0.22), value: notch.voice.visible)
        .onChange(of: group.sessions.count) { notch.position() }
    }

    private var compact: some View {
        let voice = notch.voice
        return Button { notch.expand() } label: {
            HStack(spacing: 8) {
                Astra(active: group.running > group.waiting).frame(width: 24, height: 16)
                Group {
                    if group.waiting > 0 {
                        Text("\(group.waiting) waiting").foregroundStyle(Theme.warn)
                    } else if group.running > 0 {
                        Text("\(group.running) working")
                    } else if group.parked > 0 {
                        Text("\(group.parked) tucked away")
                    } else if group.selected.model.phase == .finished {
                        Text(group.selected.activity)
                    } else if group.sessions.count > 1 {
                        Text("\(group.sessions.count) Infinites")
                    } else {
                        Text(voice.armed ? "Hey Infinite" : "Infinite")
                    }
                }.lineLimit(1).contentTransition(.numericText())
                if voice.armed {
                    Image(systemName: "mic.fill").foregroundStyle(ice).accessibilityLabel("Microphone on")
                } else if voice.preparing {
                    Image(systemName: "ellipsis").accessibilityLabel("Starting")
                } else {
                    Image(systemName: "chevron.down").font(.system(size: 10, weight: .medium))
                        .foregroundStyle(hover.wrappedValue ? .white : Theme.faint)
                        .offset(y: hover.wrappedValue && !reduce ? 2 : 0)
                }
            }
            .font(.system(size: 12, weight: .medium))
            .frame(maxWidth: .infinity, maxHeight: .infinity).contentShape(Rectangle())
        }
        .onHover { hover.wrappedValue = $0 }
        .animation(reduce ? nil : Theme.quick, value: hover.wrappedValue)
        .accessibilityHint("Open Infinites")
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
                    Label(voice.enabled ? "Mute Hey Infinite" : "Set up Hey Infinite",
                          systemImage: voice.enabled ? "mic.fill" : "mic")
                }.foregroundStyle(voice.enabled ? ice : Theme.dim)
            }.font(.system(size: 12.5, weight: .medium)).frame(height: 56)
        }.padding(.horizontal, 32)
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

struct VoiceSurface: View {
    let voice: Voice
    let session: InfiniteSession

    var body: some View {
        if let notice = voice.notice {
            HStack(spacing: 12) {
                Image(systemName: "info.circle").foregroundStyle(Theme.dim)
                Text(notice).font(.system(size: 13)).lineLimit(3)
                Spacer(minLength: 0)
                Button(action: voice.dismissNotice) { Image(systemName: "xmark") }.accessibilityLabel("Dismiss")
            }.padding(.horizontal, 32)
        } else {
            ListeningView(transcript: voice.text, level: voice.level,
                          title: voice.preparing ? "Starting microphone…" : voice.finishing ? "Finishing…" :
                            voice.mode == .hold ? "Release to send" : voice.mode == .dictate ? "Dictating" : "Listening",
                          detail: session.label + "   ·   " + (session.model.selectedProvider?.label ?? "Starting"),
                          canFinish: !voice.finishing && !voice.preparing, cancel: voice.cancel, finish: voice.finish)
        }
    }
}

struct ListeningView: View {
    let transcript: String
    let level: Double
    let title: String
    let detail: String
    let canFinish: Bool
    var still: Double? = nil
    let cancel: () -> Void
    let finish: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                Astra(active: true, level: level, still: still)
                    .frame(width: 196, height: 96)
                    .transition(reduce ? .opacity : .scale(scale: 0.46, anchor: .top).combined(with: .opacity))
                HStack {
                    control("xmark", "Cancel", cancel)
                    Spacer()
                    control("checkmark", "Finish speaking", finish)
                        .foregroundStyle(Color(hex: 0xA9C7FF)).disabled(!canFinish)
                }
            }
            Text(transcript.isEmpty ? title : transcript)
                .font(.system(size: 18, weight: .medium))
                .lineSpacing(2).multilineTextAlignment(.center).lineLimit(2).truncationMode(.head)
                .contentTransition(.opacity)
                .animation(reduce ? nil : .easeOut(duration: 0.15), value: transcript.isEmpty)
                .frame(maxWidth: .infinity, minHeight: 48)
            Text(detail).font(.system(size: 12, weight: .regular))
                .foregroundStyle(Theme.dim).padding(.top, 8).lineLimit(1)
        }
        .padding(.horizontal, 32).padding(.bottom, 12)
        .accessibilityElement(children: .contain)
    }

    private func control(_ icon: String, _ name: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon).font(.system(size: 14, weight: .medium))
                .frame(width: 34, height: 34).background(.white.opacity(0.10), in: Circle())
                .contentShape(Circle())
        }.help(name).accessibilityLabel(name)
    }
}
