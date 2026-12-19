import AppKit
import Observation
import SwiftUI

@MainActor @Observable
final class NotchController {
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

    func position() {
        guard let screen = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }) ?? NSScreen.main else { return }
        let size = expanded ? CGSize(width: 428, height: picker == nil ?
            110 + 64 * min(5, workspace.sessions.count) : 378) : CGSize(width: 224, height: 27)
        let y = screen.frame.maxY - screen.safeAreaInsets.top
        let top = screen.safeAreaInsets.top > 0 ? y : min(y, screen.visibleFrame.maxY)
        panel.setFrame(CGRect(x: (screen.frame.midX - size.width / 2).rounded(), y: top - size.height,
                              width: size.width, height: size.height), display: true)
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

private struct Lip: Shape {
    func path(in rect: CGRect) -> Path {
        let w = rect.width, h = rect.height
        let r = min(23, h * 0.48)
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
            if !notch.expanded {
                compact
            } else if let session = notch.picker {
                picker(session)
            } else {
                roster
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Lip().fill(Color.black).overlay(Lip().stroke(Color.white.opacity(0.12), lineWidth: 0.75)))
        .foregroundStyle(Theme.text)
        .environment(\.colorScheme, .dark)
        .buttonStyle(.plain)
        .animation(reduce ? nil : Theme.quick, value: notch.expanded)
        .onChange(of: group.sessions.count) { notch.position() }
    }

    private var compact: some View {
        Button { notch.expand() } label: {
            HStack(spacing: 8) {
                Image(systemName: "infinity").font(.system(size: 15, weight: .semibold))
                if group.waiting > 0 {
                    Text("\(group.waiting) waiting").foregroundStyle(Theme.warn)
                } else if group.running > 0 {
                    Text("\(group.running) working")
                } else if group.parked > 0 {
                    Text("\(group.parked) tucked away")
                } else {
                    Text(group.sessions.count == 1 ? "Infinite" : "\(group.sessions.count) Infinites")
                }
                Spacer(minLength: 0)
                HStack(spacing: 3) {
                    ForEach(group.sessions.prefix(5)) { session in
                        Capsule().fill(signal(session)).frame(width: session === group.selected ? 12 : 5, height: 5)
                    }
                }
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .bold))
                    .foregroundStyle(hover.wrappedValue ? .white : Theme.faint)
            }
            .font(.system(size: 11.5, weight: .medium))
            .padding(.horizontal, 21).frame(maxHeight: .infinity)
            .contentShape(Rectangle())
        }
        .onHover { hover.wrappedValue = $0 }
        .accessibilityHint("Open Infinites")
    }

    private func signal(_ s: InfiniteSession) -> Color {
        if s.awaiting { return Theme.warn }
        if s.model.isRunning { return Color(hex: 0xA9C7FF) }
        if s.model.phase == .finished { return s.model.status == "done" ? Theme.ok : Theme.err }
        return s === group.selected ? .white : Theme.ghost
    }

    private var roster: some View {
        VStack(spacing: 0) {
            HStack(spacing: 9) {
                Image(systemName: "infinity").font(.system(size: 21, weight: .medium))
                Text("Infinites").font(.system(size: 15, weight: .semibold))
                Spacer()
                if group.waiting > 0 {
                    Text("\(group.waiting) waiting").foregroundStyle(tint).font(.system(size: 12, weight: .medium))
                } else if group.running > 0 {
                    Text("\(group.running) working").foregroundStyle(tint).font(.system(size: 12, weight: .medium))
                }
                icon("chevron.up", "Collapse", notch.collapse)
            }.frame(height: 48).padding(.horizontal, 8)
            ScrollView {
                VStack(spacing: 4) {
                    ForEach(group.sessions) { session in row(session) }
                }
            }.scrollIndicators(.hidden)
            HStack {
                Button(action: notch.create) {
                    Label("New Infinite", systemImage: "plus").font(.system(size: 12.5, weight: .medium))
                        .frame(height: 30).padding(.horizontal, 12).background(.white.opacity(0.11), in: Capsule())
                }
                .disabled(group.selected.model.listening)
                Spacer()
                Text("⌥ Space").font(Theme.mono(11)).foregroundStyle(Theme.faint)
                icon("gearshape", "Settings") {
                    notch.collapse()
                    group.selected.model.onOpenSettings()
                }
            }.frame(height: 54).padding(.horizontal, 6)
        }.padding(.horizontal, 19).padding(.bottom, 8)
    }

    private func row(_ session: InfiniteSession) -> some View {
        let m = session.model
        let shelf = session.shelf
        let selected = session === group.selected
        return HStack(spacing: 6) {
            Button { notch.open(session) } label: {
                HStack(spacing: 10) {
                    ZStack {
                        Circle().stroke(signal(session).opacity(0.32), lineWidth: 1.2)
                        if m.isRunning && !session.awaiting {
                            Circle().trim(from: 0.1, to: 0.75).stroke(signal(session), style: StrokeStyle(lineWidth: 2, lineCap: .round))
                        }
                        Text(String(session.number)).font(Theme.mono(12, .semibold)).foregroundStyle(signal(session))
                    }.frame(width: 30, height: 30)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(m.runTask.isEmpty ? session.label : m.runTask)
                            .font(.system(size: 13, weight: .medium)).lineLimit(1)
                        HStack(spacing: 5) {
                            Circle().fill(signal(session)).frame(width: 5, height: 5)
                            Text(shelf.warning.isEmpty ? session.activity : shelf.warning)
                                .foregroundStyle(shelf.warning.isEmpty ? Theme.dim : Theme.warn).lineLimit(1)
                            if m.isRunning, let start = m.startedAt {
                                Text(start, style: .timer).monospacedDigit().foregroundStyle(Theme.faint).fixedSize()
                            }
                        }.font(.system(size: 11))
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .accessibilityLabel("\(session.label), \(session.activity), \(m.runTask)")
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
        .padding(.horizontal, 11).frame(height: 60)
        .background(.white.opacity(selected ? 0.105 : 0.038), in: RoundedRectangle(cornerRadius: 13))
        .overlay(alignment: .leading) {
            if selected { Capsule().fill(signal(session)).frame(width: 2, height: 19) }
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
