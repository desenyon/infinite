import AppKit
import SwiftUI

// MARK: - Glass container

/// Rounded vibrant glass with a hairline edge; content is a SwiftUI view.
func glassView<V: View>(_ root: V, radius: CGFloat, material: NSVisualEffectView.Material = .hudWindow) -> (NSView, NSHostingView<V>) {
    let fx = NSVisualEffectView()
    fx.material = material
    fx.blendingMode = .behindWindow
    fx.state = .active
    fx.wantsLayer = true
    fx.layer?.cornerRadius = radius
    fx.layer?.cornerCurve = .continuous
    fx.layer?.masksToBounds = true
    fx.layer?.borderWidth = 0.7
    fx.layer?.borderColor = NSColor.white.withAlphaComponent(0.11).cgColor
    fx.appearance = NSAppearance(named: .darkAqua)

    let tint = NSView()
    tint.wantsLayer = true
    tint.layer?.backgroundColor = NSColor(calibratedWhite: 0.015, alpha: 0.93).cgColor  // near-black, a breath of depth
    tint.autoresizingMask = [.width, .height]
    fx.addSubview(tint)

    let host = NSHostingView(rootView: root)
    host.sizingOptions = []
    host.autoresizingMask = [.width, .height]
    fx.addSubview(host)
    return (fx, host)
}

/// HUD and overlay are hidden from screen capture so they never pollute the agent's screenshots or OCR.
/// `--capturable` turns that off for recordings and visual checks.
enum Capture {
    static let exclude = !CommandLine.arguments.contains("--capturable")
}

// MARK: - Command panel

final class CommandPanel: NSPanel {
    var allowKey = true

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: Layout.width, height: 104),
                   styleMask: [.nonactivatingPanel, .borderless, .fullSizeContentView],
                   backing: .buffered, defer: false)
        isFloatingPanel = true
        level = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue + 1)
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        hidesOnDeactivate = false
        isMovableByWindowBackground = true
        isReleasedWhenClosed = false
        animationBehavior = .utilityWindow
    }

    override var canBecomeKey: Bool { allowKey }
    override var canBecomeMain: Bool { false }
}

@MainActor
final class PanelController: NSObject, NSWindowDelegate {
    let panel = CommandPanel()
    private let model: AppModel
    private var topY: CGFloat?
    private var lastHeight: CGFloat = 104

    init(model: AppModel) {
        self.model = model
        super.init()
        let root = PanelView(model: model, onHeight: { [weak self] h in self?.resize(to: h) },
                             onHide: { [weak self] in self?.hide() })
        let (view, _) = glassView(root, radius: Layout.radius)
        panel.contentView = view
        panel.delegate = self
        panel.setFrame(frame(height: lastHeight, on: activeScreen()), display: false)
    }

    var isVisible: Bool { panel.isVisible }

    /// key: take keyboard focus (typing a task or reply). Without it the panel floats as a monitor
    /// and the user's app keeps focus, so the agent's keystrokes land where they belong.
    func show(key: Bool) {
        model.refreshPermissions()
        if !panel.isVisible, let front = NSWorkspace.shared.frontmostApplication,
           front.bundleIdentifier != Bundle.main.bundleIdentifier {
            model.contextPID = front.processIdentifier
        }
        var target: NSRect?
        if !panel.isVisible {
            topY = nil
            let f = frame(height: lastHeight, on: activeScreen())
            target = f
            panel.setFrame(f.offsetBy(dx: 0, dy: -10), display: false)  // rises into place
            panel.alphaValue = 0
        }
        panel.allowKey = key
        if key {
            panel.makeKeyAndOrderFront(nil)
            model.focusTick += 1
        } else {
            if panel.isKeyWindow { panel.orderOut(nil) }  // hand focus back to the app below
            panel.orderFrontRegardless()
        }
        NSAnimationContext.runAnimationGroup { c in
            c.duration = 0.22
            c.timingFunction = CAMediaTimingFunction(controlPoints: 0.16, 1, 0.3, 1)
            panel.animator().alphaValue = 1
            if let target { panel.animator().setFrame(target, display: true) }
        }
    }

    func hide() {
        guard panel.isVisible else { return }
        let f = panel.frame
        NSAnimationContext.runAnimationGroup({ c in
            c.duration = 0.14
            c.timingFunction = CAMediaTimingFunction(name: .easeIn)
            panel.animator().alphaValue = 0
            panel.animator().setFrame(f.offsetBy(dx: 0, dy: -6), display: true)
        }, completionHandler: { [weak self] in
            MainActor.assumeIsolated {
                self?.panel.orderOut(nil)
                self?.panel.alphaValue = 1
                NotificationCenter.default.post(name: .infinitePanelVisibility, object: nil)
            }
        })
    }

    func toggle() {
        if panel.isVisible && (panel.isKeyWindow || model.isRunning) { hide() } else { show(key: !model.isRunning) }
    }

    /// Run started: step back so the agent can work, but stay visible as a live monitor.
    func yieldFocus() {
        guard panel.isVisible else { return }
        panel.allowKey = false
        panel.orderOut(nil)
        panel.orderFrontRegardless()
    }

    func windowDidResignKey(_ notification: Notification) {
        // Like Spotlight: clicking elsewhere dismisses an idle panel. A running one stays as a monitor.
        if model.phase != .running && !model.listening { hide() }
    }

    private func activeScreen() -> NSScreen {
        let mouse = NSEvent.mouseLocation
        return NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main ?? NSScreen.screens[0]
    }

    private func frame(height: CGFloat, on screen: NSScreen) -> NSRect {
        let vf = screen.visibleFrame
        let top = topY ?? (vf.maxY - vf.height * 0.17)
        return NSRect(x: (vf.midX - Layout.width / 2).rounded(), y: (top - height).rounded(), width: Layout.width, height: height)
    }

    private func resize(to h: CGFloat) {
        let h = max(64, ceil(h))
        guard abs(h - lastHeight) > 0.5 else { return }
        lastHeight = h
        var f = panel.frame
        let top = f.maxY
        topY = top
        f.size.height = h
        f.origin.y = top - h
        if panel.isVisible {
            NSAnimationContext.runAnimationGroup { c in
                c.duration = 0.22
                c.timingFunction = CAMediaTimingFunction(controlPoints: 0.2, 0.9, 0.25, 1)
                panel.animator().setFrame(f, display: true)
            }
        } else {
            panel.setFrame(f, display: false)
        }
    }

    func windowDidMove(_ notification: Notification) { topY = panel.frame.maxY }
}

extension Notification.Name {
    static let infinitePanelVisibility = Notification.Name("dev.infinite.panelVisibility")
}

// MARK: - HUD

final class HUDPanel: NSPanel {
    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 440, height: 44),
                   styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
        level = .statusBar
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        isReleasedWhenClosed = false
        sharingType = Capture.exclude ? .none : .readOnly  // keep our chrome out of the agent's screenshots
    }
    override var canBecomeKey: Bool { false }
}

@MainActor
final class HUDController {
    let panel = HUDPanel()
    private let model: AppModel
    private var shown = false

    init(model: AppModel, open: @escaping () -> Void) {
        self.model = model
        let (view, _) = glassView(HUDView(model: model, open: open), radius: 22)
        panel.contentView = view
    }

    func update(panelVisible: Bool) {
        let recent = model.finishedAt.map { Date().timeIntervalSince($0) < 4 } ?? false
        let want = !panelVisible && (model.isRunning || (model.phase == .finished && recent))
        guard want != shown else { return }
        shown = want
        let screen = NSScreen.main ?? NSScreen.screens[0]
        let vf = screen.visibleFrame
        let w: CGFloat = 440, h: CGFloat = 44
        let final = NSRect(x: (vf.midX - w / 2).rounded(), y: vf.maxY - h - 10, width: w, height: h)
        if want {
            panel.setFrame(final.offsetBy(dx: 0, dy: 14), display: false)
            panel.alphaValue = 0
            panel.orderFrontRegardless()
            NSAnimationContext.runAnimationGroup { c in
                c.duration = 0.28
                c.timingFunction = CAMediaTimingFunction(controlPoints: 0.2, 0.9, 0.25, 1)
                panel.animator().setFrame(final, display: true)
                panel.animator().alphaValue = 1
            }
        } else {
            NSAnimationContext.runAnimationGroup({ c in
                c.duration = 0.18
                panel.animator().alphaValue = 0
                panel.animator().setFrame(final.offsetBy(dx: 0, dy: 10), display: true)
            }, completionHandler: { [weak self] in
                MainActor.assumeIsolated {
                    if self?.shown == false { self?.panel.orderOut(nil) }
                }
            })
        }
    }
}

struct HUDView: View {
    let model: AppModel
    let open: () -> Void

    var body: some View {
        HStack(spacing: 11) {
            Glyph(active: model.isRunning, size: 20, color: tint)
            VStack(alignment: .leading, spacing: 0) {
                Text(headline).font(.system(size: 11, weight: .medium)).foregroundStyle(headColor).lineLimit(1)
                Text(detail).font(Theme.mono(11)).foregroundStyle(Theme.dim).lineLimit(1).truncationMode(.middle)
                    .contentTransition(.opacity)
                    .shimmer(model.isRunning && !model.needsUser && model.typing.isEmpty && model.currentAction.isEmpty)
            }
            Spacer(minLength: 6)
            if model.totals.prompt > 0 {
                HStack(spacing: 4) {
                    Ring(value: model.totals.cachedShare, color: Theme.cached, size: 11, line: 2)
                    Text(Fmt.tok(model.totals.prompt + model.totals.output))
                        .font(.system(size: 11, weight: .medium)).monospacedDigit().foregroundStyle(Theme.text.opacity(0.8))
                        .contentTransition(.numericText())
                }
            }
            if model.isRunning {
                Button(action: model.stop) {
                    RoundedRectangle(cornerRadius: 1.5).fill(Theme.text).frame(width: 7, height: 7)
                        .frame(width: 24, height: 24)
                        .background(Circle().fill(Color.white.opacity(0.08)))
                        .overlay(Circle().stroke(Theme.hair, lineWidth: 0.8))
                }
                .buttonStyle(.plain)
                .help("Stop")
            }
        }
        .padding(.leading, 12).padding(.trailing, 10)
        .frame(width: 440, height: 44)
        .contentShape(Rectangle())
        .onTapGesture(perform: open)
        .environment(\.colorScheme, .dark)
        .animation(Theme.spring, value: model.currentAction)
        .animation(Theme.spring, value: model.totals)
    }

    private var tint: Color {
        if model.needsUser { return Theme.warn }
        if model.phase == .finished { return model.status == "done" ? Theme.ok : Theme.dim }
        return .white
    }

    private var headline: String {
        if model.question != nil { return "Needs your answer" }
        if !model.approvals.isEmpty { return "Waiting for your approval" }
        if model.phase == .finished && model.receipt.verified > 0 { return model.receipt.evidence }
        if model.phase == .finished { return model.status == "done" ? "Done" : model.status == "interrupted" ? "Stopped" : "Stopped: \(model.status)" }
        if model.runProvider == "native" { return "On device · " + model.runTask }
        if model.replayed && model.currentStep == 0 { return "Replaying trajectory · 0 tokens" }
        return "Step \(max(1, model.currentStep)) · \(model.runTask)"
    }

    private var headColor: Color {
        if model.needsUser { return Theme.warn }
        if model.phase == .finished { return model.status == "done" ? Theme.ok : Theme.dim }
        return Theme.text
    }

    private var detail: String {
        if let q = model.question { return q }
        if let a = model.approvals.first { return a.command }
        if model.phase == .finished { return model.answer }
        if !model.typing.isEmpty { return model.typing }
        return model.currentAction.isEmpty ? "thinking…" : model.currentAction
    }
}

// MARK: - Target overlay

/// Click-through, capture-excluded windows that outline the element the agent is acting on.
@MainActor
final class OverlayController {
    private var windows: [NSWindow] = []
    private let model: AppModel

    init(model: AppModel) {
        self.model = model
        rebuild()
        track()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.rebuild() }
        }
    }

    private func rebuild() {
        windows.forEach { $0.orderOut(nil) }
        windows = NSScreen.screens.map { screen in
            let w = NSWindow(contentRect: screen.frame, styleMask: [.borderless], backing: .buffered, defer: false)
            w.level = .screenSaver
            w.isOpaque = false
            w.backgroundColor = .clear
            w.hasShadow = false
            w.ignoresMouseEvents = true
            w.isReleasedWhenClosed = false
            w.sharingType = Capture.exclude ? .none : .readOnly
            w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
            let primaryHeight = NSScreen.screens.first?.frame.height ?? screen.frame.height
            // AX frames are top-left global; convert this screen's Cocoa frame to the same space.
            let topLeft = CGRect(x: screen.frame.minX, y: primaryHeight - screen.frame.maxY,
                                 width: screen.frame.width, height: screen.frame.height)
            let host = NSHostingView(rootView: OverlayView(model: model, screen: topLeft))
            host.sizingOptions = []
            w.contentView = host
            w.setFrame(screen.frame, display: false)
            return w
        }
        sync()
    }

    /// Full-screen windows are only on screen while there is something to mark: idle, the window
    /// server composites nothing for us.
    private func track() {
        withObservationTracking { _ = model.target } onChange: { [weak self] in
            DispatchQueue.main.async { self?.sync(); self?.track() }
        }
    }

    private func sync() {
        if model.target != nil {
            windows.forEach { $0.orderFrontRegardless() }
        } else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
                guard let self, self.model.target == nil else { return }
                self.windows.forEach { $0.orderOut(nil) }
            }
        }
    }
}

struct OverlayView: View {
    let model: AppModel
    let screen: CGRect

    var body: some View {
        ZStack(alignment: .topLeading) {
            if let t = model.target, t.rect.intersects(screen) || (t.kind == "point" && screen.contains(t.rect.origin)) {
                TargetMark(target: t, local: t.rect.offsetBy(dx: -screen.minX, dy: -screen.minY))
                    .id(t.id)
                    .transition(.opacity)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .animation(.easeOut(duration: 0.25), value: model.target?.id)
        .allowsHitTesting(false)
    }
}

private struct TargetMark: View {
    let target: Target
    let local: CGRect

    var body: some View {
        let r = target.kind == "point" ? CGRect(x: local.minX - 22, y: local.minY - 22, width: 44, height: 44)
            : local.insetBy(dx: -4, dy: -4)
        let shape = RoundedRectangle(cornerRadius: target.kind == "point" ? 22 : min(10, r.height / 2), style: .continuous)
        ZStack(alignment: .topLeading) {
            shape
                .fill(Color.white.opacity(0.06))
                .overlay(shape.stroke(Color.white, lineWidth: 1.6))
                .overlay(shape.stroke(Color.black.opacity(0.55), lineWidth: 0.8).padding(-1.6))
                .shadow(color: .black.opacity(0.4), radius: 8)
                .frame(width: r.width, height: r.height)
                .phaseAnimator([0.0, 1.0]) { v, p in
                    v.scaleEffect(1 + 0.06 * (1 - p)).opacity(0.55 + 0.45 * p)
                } animation: { _ in .spring(response: 0.38, dampingFraction: 0.7) }
                .offset(x: r.minX, y: r.minY)

            HStack(spacing: 5) {
                Image(systemName: icon).font(.system(size: 9, weight: .bold))
                Text(target.label.isEmpty ? target.verb : "\(target.verb) · \(target.label)").lineLimit(1)
            }
            .font(.system(size: 11, weight: .medium))
            .foregroundStyle(Color.white)
            .padding(.horizontal, 8).padding(.vertical, 4)
            .background(Capsule().fill(Color.black.opacity(0.88)))
            .overlay(Capsule().stroke(Color.white.opacity(0.18), lineWidth: 0.7))
            .shadow(color: .black.opacity(0.35), radius: 6, y: 2)
            .fixedSize()
            .offset(x: r.minX, y: r.minY > 30 ? r.minY - 28 : r.maxY + 6)
        }
    }

    private var icon: String {
        switch target.verb {
        case "press", "click": return "cursorarrow.click"
        case "set": return "character.cursor.ibeam"
        default: return "scope"
        }
    }
}
