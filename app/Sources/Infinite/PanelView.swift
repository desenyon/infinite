import SwiftUI

/// Request our natural height independently of the height AppKit can grant.
/// The middle scroll view yields space first on a short display.
private struct HeightKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value += nextValue() }
}

enum ComposerAnchor: Hashable {
    case approval(Int), question, answer, bottom

    static func destination(firstApproval: Int?, asking: Bool, finished: Bool, inspecting: Bool) -> Self? {
        if let firstApproval { return .approval(firstApproval) }
        if asking { return .question }
        if finished { return .answer }
        return inspecting ? nil : .bottom
    }
}

// MARK: - Root

struct PanelView: View {
    let model: AppModel
    var onHeight: (CGFloat) -> Void
    var onHide: () -> Void
    @FocusState private var inputFocused: Bool
    @FocusState private var replyFocused: Bool
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        VStack(spacing: 0) {
            InputBar(model: model, focused: $inputFocused)
                .fixedSize(horizontal: false, vertical: true)
                .background(GeometryReader { g in Color.clear.preference(key: HeightKey.self, value: g.size.height) })
            Hairline()
            if showsBody {
                BodyView(model: model, replyFocused: $replyFocused)
                    .layoutPriority(-1)
                    .transition(.opacity)
                Hairline()
            }
            FooterBar(model: model)
        }
        .frame(maxWidth: Layout.width)
        .onPreferenceChange(HeightKey.self) { h in
            if h > 0 { onHeight(ceil(h) + 40 + (showsBody ? 2 : 1)) }
        }
        .frame(maxHeight: .infinity, alignment: .top)
        .environment(\.colorScheme, .dark)
        .tint(.white)
        .onExitCommand {
            if model.showHistory && !model.hasRun {
                model.showHistory = false
                inputFocused = true
            } else { onHide() }
        }
        .onChange(of: model.focusTick) { inputFocused = true }
        .onChange(of: model.replyFocusTick) { replyFocused = true }
        .onAppear { inputFocused = true }
        .animation(Theme.spring, value: showsBody)
        .transaction { if reduce { $0.disablesAnimations = true; $0.animation = nil } }
    }

    private var showsBody: Bool {
        model.hasRun || model.showHistory || model.error != nil
            || model.hostState != .ready || model.loginPending != nil
    }
}

// MARK: - Input

private struct InputBar: View {
    let model: AppModel
    var focused: FocusState<Bool>.Binding

    var body: some View {
        HStack(spacing: 10) {
            Astra(active: model.listening || (model.isRunning && !model.needsUser))
                .frame(width: 32, height: 22)
            ZStack(alignment: .leading) {
                if model.draft.isEmpty {
                    Text(placeholder)
                        .font(.system(size: 19, weight: .regular))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .allowsHitTesting(false)
                        .contentTransition(.opacity)
                        .animation(Theme.quick, value: placeholder)
                }
                TextField("Task", text: Binding(get: { model.draft }, set: { model.draft = $0 }),
                          prompt: Text(""), axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...4)
                    .accessibilityLabel("Task")
                    .accessibilityHint("Return to send, Shift Return for a new line")
                    .font(.system(size: 19, weight: .regular))
                    .foregroundStyle(Theme.text)
                    .focused(focused)
                    .disabled(model.isRunning || model.listening)
                    .onSubmit { model.submit() }
            }
            .frame(maxWidth: .infinity)

            if model.isRunning {
                Button(action: model.stop) {
                    HStack(spacing: 6) {
                        RoundedRectangle(cornerRadius: 1.5).frame(width: 7, height: 7)
                        Text("Stop")
                        Text("⌘.").foregroundStyle(Theme.faint)
                    }
                }
                .buttonStyle(GlassButtonStyle())
                .keyboardShortcut(".", modifiers: .command)
                .transition(.opacity.combined(with: .scale(scale: 0.94)))
            } else {
                if !model.hasRun {
                    Button { model.showHistory.toggle() } label: {
                        Image(systemName: "clock.arrow.circlepath").font(.system(size: 15))
                            .foregroundStyle(model.showHistory ? Theme.text : Theme.dim)
                            .frame(width: 28, height: 30).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).keyboardShortcut("r", modifiers: .command)
                    .accessibilityLabel("Recent tasks and examples").help("Recent tasks and examples (⌘ R)")
                }
                if !model.listening && !model.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    Button { model.submit() } label: {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 14, weight: .semibold))
                            .frame(width: 30, height: 30)
                            .foregroundStyle(.black)
                            .background(Color(hex: 0xC1DEFF), in: Circle())
                    }
                    .buttonStyle(.plain)
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(model.hostState != .ready)
                    .accessibilityLabel("Send task")
                    .help("Send task (⌘ Return)")
                }
                MicButton(model: model).transition(.opacity.combined(with: .scale(scale: 0.94)))
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 16)
        .frame(minHeight: 62)
        .animation(Theme.snappy, value: model.isRunning)
    }

    private var placeholder: String {
        if model.listening { return "Listening…" }
        if model.isRunning { return model.needsUser ? "Waiting for you below" : "Working" }
        switch model.hostState {
        case .starting: return "Starting…"
        case .failed: return "Agent unavailable"
        case .ready:
            if model.canFollowUp && !model.lastWasVoice { return "Follow up" }
            return "What should I do?"
        }
    }
}

private struct MicButton: View {
    let model: AppModel
    private let hover = State(initialValue: false)

    var body: some View {
        Button { NotificationCenter.default.post(name: .infiniteToggleVoice, object: nil) } label: {
            ZStack {
                Circle().fill(model.listening ? Theme.err.opacity(0.18) : Color.white.opacity(hover.wrappedValue ? 0.1 : 0.05))
                Circle().stroke(Theme.hair, lineWidth: 0.8)
                if model.listening {
                    Image(systemName: "checkmark").foregroundStyle(Theme.text)
                } else {
                    Image(systemName: "mic").font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(hover.wrappedValue ? Theme.text : Theme.dim)
                }
            }
            .frame(width: 30, height: 30)
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
        .animation(Theme.quick, value: hover.wrappedValue)
        .accessibilityLabel(model.listening ? "Finish dictation" : "Dictate a draft")
        .help(model.listening ? "Finish dictation" : "Dictate a draft for review")
    }
}

// MARK: - Body

private struct BodyView: View {
    let model: AppModel
    var replyFocused: FocusState<Bool>.Binding
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.vertical) {
                VStack(alignment: .leading, spacing: 14) {
                    Banners(model: model)
                    if model.hasRun {
                        RunView(model: model, replyFocused: replyFocused)
                    } else if model.showHistory {
                        IdleView(model: model)
                    }
                    Color.clear.frame(height: 1).id(ComposerAnchor.bottom)
                }
                .padding(.horizontal, 20)
                .padding(.top, 16)
                .padding(.bottom, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(GeometryReader { g in
                    Color.clear.preference(key: HeightKey.self, value: min(Layout.maxBody, g.size.height))
                })
            }
            .frame(maxHeight: Layout.maxBody)
            .onChange(of: model.scrollTick, initial: true) {
                guard model.hasRun, let destination = ComposerAnchor.destination(
                    firstApproval: model.approvals.first?.id, asking: model.question != nil,
                    finished: model.phase == .finished, inspecting: !model.expanded.isEmpty
                ) else { return }
                withAnimation(reduce ? nil : .easeOut(duration: 0.16)) {
                    proxy.scrollTo(destination, anchor: destination == .bottom ? .bottom : .top)
                }
            }
        }
    }
}

private struct Banners: View {
    let model: AppModel

    var body: some View {
        VStack(spacing: 8) {
            if case .failed(let why) = model.hostState {
                Banner(icon: "exclamationmark.circle", color: Theme.err, title: "The agent backend isn't running", detail: why) {
                    Button("Settings") { model.onOpenSettings() }.buttonStyle(GlassButtonStyle())
                }
            }
            if let p = model.loginPending {
                Banner(icon: "person.badge.key", color: .white, title: "Finish signing in to \(p) in your browser",
                       detail: "Infinite picks up the connection on its own once you approve.") {
                    Spinner(size: 12)
                }
            }
            if model.hostState == .ready && model.showsAXBanner && (model.showHistory || model.hasRun) {
                Banner(icon: "hand.raised", color: Theme.warn, title: "Allow Accessibility to work inside apps",
                       detail: "Infinite reads apps as compact text — no screenshots, no cursor takeover.") {
                    Button("Later") { model.axBannerDismissed = true }.buttonStyle(GlassButtonStyle())
                    Button("Allow") { Permissions.requestAccessibility() }.buttonStyle(GlassButtonStyle(prominent: true))
                }
            }
            if let e = model.error {
                Banner(icon: "exclamationmark.triangle", color: Theme.err, title: e, detail: nil) {
                    if e.contains("Settings") || e.contains("connect") {
                        Button("Settings") { model.onOpenSettings() }.buttonStyle(GlassButtonStyle())
                    }
                    Button { model.error = nil } label: { Image(systemName: "xmark").font(.system(size: 10, weight: .semibold)) }
                        .buttonStyle(GlassButtonStyle())
                }
            }
        }
        .animation(Theme.spring, value: model.error)
        .animation(Theme.spring, value: model.loginPending)
    }
}

private struct Banner<Actions: View>: View {
    var icon: String
    var color: Color
    var title: String
    var detail: String?
    @ViewBuilder var actions: () -> Actions

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Image(systemName: icon).font(.system(size: 14, weight: .medium)).foregroundStyle(color)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 12.5, weight: .medium)).foregroundStyle(Theme.text)
                if let detail { Text(detail).font(.system(size: 11.5)).foregroundStyle(Theme.dim).lineLimit(3) }
            }
            Spacer(minLength: 8)
            actions()
        }
        .padding(12)
        .card()
        .transition(Theme.rise)
    }
}

private extension View {
    func card(_ stroke: Color = Theme.hair) -> some View {
        background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.card))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(stroke, lineWidth: 0.8))
    }
}

// MARK: - Idle

private struct IdleView: View {
    let model: AppModel

    private let ideas: [(String, String)] = [
        ("play", "Run the demo"),
        ("folder", "list files ~/Desktop"),
        ("arrow.down.circle", "list files ~/Downloads"),
        ("note.text", "find notes ideas"),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 158), spacing: 8)], alignment: .leading, spacing: 8) {
                ForEach(ideas, id: \.1) { icon, text in
                    Button {
                        if text == "Run the demo" {
                            model.runDemo()
                        } else {
                            model.draft = text; model.focusTick += 1
                        }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: icon).font(.system(size: 10, weight: .medium)).foregroundStyle(Theme.faint)
                            Text(text).lineLimit(1)
                        }
                    }
                    .buttonStyle(GlassButtonStyle())
                }
            }
            if !model.recent.isEmpty {
                SectionLabel("Recent")
                VStack(spacing: 1) {
                    ForEach(Array(model.recent.prefix(6).enumerated()), id: \.element.id) { i, r in
                        RecentRow(run: r) { model.reuse(r) }
                            .transition(Theme.rise)
                    }
                }
                .padding(.horizontal, -8)
            }
        }
    }
}

private struct SectionLabel: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View {
        Text(text)
            .font(.system(size: 12, weight: .medium)).foregroundStyle(Theme.dim)
    }
}

private struct RecentRow: View {
    let run: RunSummary
    let action: () -> Void

    var body: some View {
        HoverRow(action: action) {
            HStack(spacing: 10) {
                StatusGlyph(status: run.status)
                Text(run.task).font(.system(size: 13)).foregroundStyle(Theme.text.opacity(0.88)).lineLimit(1)
                Spacer(minLength: 12)
                if run.rawObs > run.sentObs && run.rawObs > 0 {
                    Text("−" + Fmt.saved(1 - Double(run.sentObs) / Double(run.rawObs)))
                        .font(.system(size: 11, weight: .medium)).monospacedDigit().foregroundStyle(Theme.cached.opacity(0.85))
                        .help("Share of tool output kept out of the model's context")
                }
                Text(Receipt.historyUsage(provider: run.provider, tokens: run.prompt + run.output))
                    .font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                Text(Fmt.ago(run.date)).font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.ghost)
                    .frame(width: 28, alignment: .trailing)
            }
            .padding(.horizontal, 8).padding(.vertical, 7)
        }
    }
}

private struct StatusGlyph: View {
    var status: String
    var body: some View {
        let (icon, color): (String, Color) = switch status {
        case "done": ("checkmark", Theme.ok)
        case "uncertain": ("exclamationmark.triangle", Theme.warn)
        case "ask": ("questionmark", Theme.warn)
        case "interrupted": ("stop.fill", Theme.faint)
        case "running": ("circle.dotted", Theme.text)
        case "limit": ("gauge.with.dots.needle.100percent", Theme.warn)
        default: ("xmark", Theme.err)
        }
        Image(systemName: icon).font(.system(size: 9.5, weight: .bold)).foregroundStyle(color).frame(width: 14)
    }
}

// MARK: - Run

private struct RunView: View {
    let model: AppModel
    var replyFocused: FocusState<Bool>.Binding

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !model.previous.isEmpty {
                VStack(alignment: .leading, spacing: 1) {
                    ForEach(model.previous) { t in PastTurnRow(turn: t).transition(Theme.rise) }
                }
                .padding(.horizontal, -8)
            }
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    if model.turn > 1 {
                        Image(systemName: "arrow.turn.down.right")
                            .font(.system(size: 11, weight: .semibold)).foregroundStyle(Theme.faint)
                            .help("Follow-up in the same conversation")
                    }
                    Text(model.runTask)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                    Spacer(minLength: 8)
                    RunStatus(model: model)
                }
                if !model.contextApp.isEmpty {
                    HStack(spacing: 5) {
                        Image(systemName: "eye").font(.system(size: 9, weight: .medium))
                        Text(model.contextDetail ? "Read \(model.contextApp) up front · \(Fmt.tok(model.contextTokens)) tok"
                                                 : "In \(model.contextApp) · \(model.contextTokens) tok")
                    }
                    .font(.system(size: 11)).foregroundStyle(Theme.faint)
                    .help("Sent with the task, so the first call acts instead of looking")
                }
            }
            VStack(alignment: .leading, spacing: 10) {
                ForEach(model.steps) { step in
                    StepView(step: step, model: model).transition(Theme.rise)
                }
                if !model.typing.isEmpty {
                    HStack(spacing: 6) {
                        Text(model.typing).font(Theme.mono(12)).foregroundStyle(Theme.dim).lineLimit(1)
                        Caret()
                    }
                    .padding(.leading, 30)
                    .transition(.opacity)
                }
            }
            if !model.desktopWait.isEmpty {
                Label("Waiting for desktop access · " + model.desktopWait, systemImage: "macwindow")
                    .font(.system(size: 12, weight: .medium)).foregroundStyle(Theme.warn)
                Text("Select this Infinite and pull out any tucked windows to continue.")
                    .font(.system(size: 12)).foregroundStyle(Theme.dim)
            }
            ForEach(model.approvals) { a in
                ApprovalCard(approval: a, model: model)
                    .id(ComposerAnchor.approval(a.id)).transition(Theme.rise)
            }
            if let q = model.question {
                AskCard(question: q, model: model, focused: replyFocused)
                    .id(ComposerAnchor.question).transition(Theme.rise)
            }
            if model.phase == .finished { FinalCard(model: model).id(ComposerAnchor.answer).transition(Theme.rise) }
        }
        .animation(Theme.spring, value: model.steps.count)
        .animation(Theme.spring, value: model.approvals)
        .animation(Theme.spring, value: model.question)
        .animation(Theme.spring, value: model.phase)
        .animation(Theme.spring, value: model.previous)
    }
}

private struct PastTurnRow: View {
    let turn: PastTurn
    private let open = State(initialValue: false)

    var body: some View {
        HoverRow(radius: 8, action: { open.wrappedValue.toggle() }) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 9) {
                    StatusGlyph(status: turn.status)
                    Text(turn.task).font(.system(size: 12.5)).foregroundStyle(Theme.dim).lineLimit(1)
                    Spacer(minLength: 10)
                    Text("\(turn.calls) \(turn.calls == 1 ? "call" : "calls") · \(Fmt.tok(turn.tokens)) tok")
                        .font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                    if turn.cachedShare > 0 {
                        Text("\(Fmt.pct(turn.cachedShare)) cached")
                            .font(.system(size: 11, weight: .medium)).monospacedDigit().foregroundStyle(Theme.cached.opacity(0.85))
                    }
                }
                if !turn.answer.isEmpty {
                    Text(turn.answer)
                        .font(.system(size: 12)).foregroundStyle(Theme.faint)
                        .lineLimit(open.wrappedValue ? nil : 1)
                        .fixedSize(horizontal: false, vertical: open.wrappedValue)
                        .textSelection(.enabled)
                        .padding(.leading, 23)
                }
            }
            .padding(.horizontal, 8).padding(.vertical, 6)
        }
        .animation(Theme.spring, value: open.wrappedValue)
    }
}

private struct RunStatus: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 8) {
            if !model.escalatedTo.isEmpty {
                Chip(text: "→ " + Fmt.model(model.escalatedTo), color: Theme.text, icon: nil)
                    .help("The first model stalled; the run moved to \(model.escalatedTo) with its history intact")
                    .transition(.opacity.combined(with: .scale(scale: 0.9)))
            }
            phaseChip
        }
        .animation(Theme.spring, value: model.escalatedTo)
    }

    @ViewBuilder private var phaseChip: some View {
        switch model.phase {
        case .running:
            if model.needsUser {
                HStack(spacing: 6) { PulseDot(color: Theme.warn, live: true); Text("Needs you") }
                    .font(.system(size: 11, weight: .medium)).foregroundStyle(Theme.warn)
            } else {
                HStack(spacing: 6) {
                    Spinner(size: 10)
                    Text(model.replayed && model.currentStep == 0 ? "Replaying" : "Step \(max(1, model.currentStep))")
                        .contentTransition(.numericText())
                }
                .font(.system(size: 11, weight: .medium)).foregroundStyle(Theme.dim)
            }
        case .finished:
            switch model.status {
            case "denied": label("Denied", "hand.raised", Theme.warn)
            case "uncertain": label("Check result", "exclamationmark.triangle", Theme.warn)
            case "done": label("Done", "checkmark", Theme.ok)
            case "interrupted": label("Stopped", "stop.fill", Theme.faint)
            case "max_steps": label("Step limit", "exclamationmark", Theme.warn)
            case "limit": label("Spend cap", "gauge.with.dots.needle.100percent", Theme.warn)
            case "ask": label("Question", "questionmark", Theme.warn)
            default: label(model.status.capitalized, "xmark", Theme.err)
            }
        case .idle:
            EmptyView()
        }
    }

    private func label(_ t: String, _ icon: String, _ c: Color) -> some View {
        HStack(spacing: 5) {
            Image(systemName: icon).font(.system(size: 9, weight: .bold))
            Text(t)
        }
        .font(.system(size: 11, weight: .medium)).foregroundStyle(c)
        .transition(.opacity.combined(with: .scale(scale: 0.9)))
    }
}

private struct StepView: View {
    let step: StepRow
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 10) {
                Group {
                    if step.replay {
                        Image(systemName: "arrow.triangle.2.circlepath").font(.system(size: 9.5, weight: .semibold))
                    } else {
                        Text(String(format: "%02d", step.id)).font(Theme.mono(10.5, .medium))
                    }
                }
                .foregroundStyle(Theme.faint)
                .frame(width: 20, alignment: .leading)
                if step.replay {
                    Text("Replaying saved trajectory").font(.system(size: 11.5, weight: .medium)).foregroundStyle(Theme.text)
                    Text("0 model tokens").font(.system(size: 11)).foregroundStyle(Theme.cached)
                    Spacer()
                } else {
                    if model.runProvider == "native" {
                        Text("On device · no model call").font(.system(size: 11.5)).foregroundStyle(Theme.dim)
                        Spacer()
                    } else {
                        StepMeta(step: step)
                    }
                }
            }
            VStack(alignment: .leading, spacing: 0) {
                ForEach(step.notes.filter { !$0.isEmpty }, id: \.self) { n in
                    Text(n).font(.system(size: 11.5)).foregroundStyle(Theme.faint).padding(.leading, 10).padding(.vertical, 2)
                }
                ForEach(step.actions) { a in
                    ActionView(action: a, expanded: model.expanded.contains(a.id)) { model.toggle(a) }
                        .transition(Theme.rise)
                }
                if !step.tail.isEmpty {
                    Text(step.tail.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: ""))
                        .font(.system(size: 11)).foregroundStyle(Theme.warn.opacity(0.8)).padding(.leading, 10).padding(.vertical, 2)
                }
                if !step.escalation.isEmpty {
                    HStack(spacing: 6) {
                        Image(systemName: "arrow.up.right").font(.system(size: 9.5, weight: .bold))
                        Text("Escalated \(step.escalation)").fontWeight(.medium)
                        Text("· same history").foregroundStyle(Theme.faint)
                    }
                    .font(.system(size: 11.5)).foregroundStyle(Theme.text)
                    .padding(.leading, 10).padding(.vertical, 3)
                    .transition(Theme.rise)
                }
            }
            .padding(.leading, 20)
            .overlay(alignment: .leading) {
                Rectangle().fill(Theme.hair).frame(width: 1).padding(.leading, 5)
            }
            .animation(Theme.spring, value: step.actions.count)
        }
    }
}

private struct StepMeta: View {
    let step: StepRow
    var body: some View {
        HStack(spacing: 12) {
            if let u = step.usage {
                Meta(value: Fmt.tok(u.input + u.cacheWrite), label: "new", color: Theme.text)
                Meta(value: Fmt.tok(u.cacheRead), label: "cached", color: Theme.cached)
                Meta(value: Fmt.tok(u.output), label: "out", color: Theme.text)
                Text(Fmt.secs(step.latency)).font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                if step.cutEarly {
                    HStack(spacing: 4) {
                        Image(systemName: "scissors").font(.system(size: 9, weight: .semibold))
                        Text("cut early")
                    }
                    .font(.system(size: 11)).foregroundStyle(Theme.dim)
                    .help("The stream was closed the moment a command failed or the task finished: no tokens spent on commands that wouldn't run.")
                }
            } else {
                Text("thinking").font(.system(size: 11, weight: .medium)).foregroundStyle(Theme.dim).shimmer(true)
                if step.context > 0 {
                    Text("\(Fmt.tok(step.context)) in context").font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                }
            }
            Spacer(minLength: 0)
        }
        .transition(.opacity)
        .animation(Theme.quick, value: step.usage)
    }
}

private struct Meta: View {
    var value: String
    var label: String
    var color: Color
    var body: some View {
        HStack(spacing: 3) {
            Text(value).font(.system(size: 11, weight: .medium)).monospacedDigit().foregroundStyle(color.opacity(0.9))
            Text(label).font(.system(size: 11)).foregroundStyle(Theme.faint)
        }
    }
}

private struct ActionView: View {
    let action: ActionRow
    let expanded: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HoverRow(radius: 7, action: toggle) {
                HStack(spacing: 9) {
                    Group {
                        switch action.state {
                        case .running: Spinner(size: 10)
                        case .ok: Image(systemName: "checkmark").font(.system(size: 8.5, weight: .bold)).foregroundStyle(Theme.ok)
                        case .failed: Image(systemName: "xmark").font(.system(size: 8.5, weight: .bold)).foregroundStyle(Theme.err)
                        }
                    }
                    .frame(width: 12)
                    .transition(.scale(scale: 0.6).combined(with: .opacity))
                    Image(systemName: ToolKind.icon(action.command))
                        .font(.system(size: 10, weight: .regular))
                        .foregroundStyle(Theme.faint)
                        .frame(width: 14)
                    Text(action.title)
                        .font(Theme.mono(12))
                        .foregroundStyle(action.state == .failed ? Theme.err.opacity(0.9) : Theme.text.opacity(0.88))
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .shimmer(action.state == .running)
                    Spacer(minLength: 10)
                    if action.state != .running {
                        if !action.route.isEmpty {
                            Text(action.route).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        }
                        if action.verified {
                            Label("Verified", systemImage: "checkmark.seal")
                                .font(.system(size: 10.5)).foregroundStyle(Theme.ok)
                        }
                        if action.saved >= 0.25 {
                            Text("−" + Fmt.saved(action.saved))
                                .font(.system(size: 10.5, weight: .medium)).monospacedDigit().foregroundStyle(Theme.cached.opacity(0.85))
                                .help("\(Fmt.tok(action.raw)) tokens of output compressed to \(Fmt.tok(action.tokens))")
                        }
                        Text("\(Fmt.tok(action.tokens))")
                            .font(.system(size: 10.5)).monospacedDigit().foregroundStyle(Theme.faint)
                    }
                    Image(systemName: "chevron.right")
                        .font(.system(size: 8, weight: .semibold)).foregroundStyle(Theme.ghost)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                        .opacity(action.text.isEmpty ? 0 : 1)
                }
                .padding(.horizontal, 8).padding(.vertical, 4.5)
            }
            if expanded && !action.text.isEmpty {
                ScrollView(.vertical) {
                    Text(action.text)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(10)
                }
                .frame(maxHeight: 180)
                .fixedSize(horizontal: false, vertical: true)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.white.opacity(0.03)))
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(Theme.hair, lineWidth: 0.8))
                .padding(.leading, 30).padding(.trailing, 4).padding(.bottom, 4)
                .transition(.opacity.combined(with: .offset(y: -4)))
            }
        }
        .animation(Theme.spring, value: expanded)
        .animation(Theme.snappy, value: action.state)
    }
}

// MARK: - Cards

private struct ApprovalCard: View {
    let approval: Approval
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                PulseDot(color: Theme.warn, live: true)
                Text(title).font(.system(size: 12.5, weight: .medium)).foregroundStyle(Theme.text)
            }
            Text(verbatim: approval.command)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(10)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.black.opacity(0.5)))
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(Theme.hair, lineWidth: 0.8))
            HStack(spacing: 8) {
                Spacer()
                Button("Deny") { model.approve(approval, false) }
                    .buttonStyle(GlassButtonStyle())
                    .keyboardShortcut(model.approvals.count == 1 ? KeyboardShortcut(.escape, modifiers: []) : nil)
                Button { model.approve(approval, true) } label: {
                    HStack(spacing: 6) {
                        Text("Allow")
                        if model.approvals.count == 1 { Text("⌘⏎").opacity(0.65) }
                    }
                }
                .buttonStyle(GlassButtonStyle(prominent: true))
                .keyboardShortcut(model.approvals.count == 1 ? KeyboardShortcut(.return, modifiers: .command) : nil)
            }
        }
        .padding(14)
        .card(Theme.warn.opacity(0.28))
    }

    private var title: String {
        switch approval.reason {
        case "capture": return "Allow local text recognition?"
        case "pointer": return "Last resort · allow one pointer click?"
        case "foreground": return "Allow control of the foreground app?"
        case "object": return "Review this change"
        case "risky": return "Matches the risky-command policy"
        case "policy": return "Your policy asks before this"
        default: return "Allow this step?"
        }
    }
}

private struct AskCard: View {
    let question: String
    let model: AppModel
    var focused: FocusState<Bool>.Binding

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 8) {
                PulseDot(color: Theme.warn, live: true).padding(.top, 5)
                Text(question).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                TextField("Reply", text: Binding(get: { model.reply }, set: { model.reply = $0 }), axis: .vertical)
                    .lineLimit(1...4)
                    .textFieldStyle(.plain)
                    .font(.system(size: 13))
                    .focused(focused)
                    .onSubmit { model.sendReply() }
                    .padding(.horizontal, 10).padding(.vertical, 7)
                    .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.black.opacity(0.5)))
                    .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(Theme.hair, lineWidth: 0.8))
                Button("Send") { model.sendReply() }
                    .buttonStyle(GlassButtonStyle(prominent: true))
                    .disabled(model.reply.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(14)
        .card(Theme.warn.opacity(0.28))
    }
}

private struct FinalCard: View {
    let model: AppModel
    private let copied = State(initialValue: false)
    private let expanded = State(initialValue: false)

    var body: some View {
        let receipt = model.receipt
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(receipt.billing).foregroundStyle(Theme.text)
                    Text(receipt.evidence).foregroundStyle(receipt.verified > 0 ? Theme.ok : Theme.dim)
                }
                .font(.system(size: 12, weight: .medium))
                .accessibilityElement(children: .combine)
                Spacer(minLength: 0)
                if !model.answer.isEmpty {
                    Button {
                        let board = NSPasteboard.general
                        board.clearContents()
                        copied.wrappedValue = board.setString(model.answer, forType: .string)
                    } label: {
                        Image(systemName: copied.wrappedValue ? "checkmark" : "doc.on.doc")
                            .frame(width: 16, height: 16)
                    }
                    .accessibilityLabel(copied.wrappedValue ? "Answer copied" : "Copy answer")
                    .help("Copy answer (⇧ ⌘ C)")
                    .keyboardShortcut("c", modifiers: [.shift, .command])
                    .buttonStyle(GlassButtonStyle())
                    .task(id: copied.wrappedValue) {
                        if copied.wrappedValue {
                            try? await Task.sleep(for: .seconds(2))
                            if !Task.isCancelled { copied.wrappedValue = false }
                        }
                    }
                }
                Button("New") { model.clearRun() }
                    .buttonStyle(GlassButtonStyle())
                    .keyboardShortcut("n", modifiers: .command)
                    .help("Start a new conversation (⌘ N)")
            }
            if !model.answer.isEmpty {
                Text(verbatim: model.answer)
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.text)
                    .textSelection(.enabled)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Hairline()
            DisclosureGroup(isExpanded: expanded.projectedValue) {
                ReceiptDetails(receipt: receipt, totals: model.totals, first: model.firstAction,
                               kept: model.kept, cost: model.cost)
                    .padding(.top, 10)
            } label: {
                Text(receipt.summary(elapsed: model.elapsed))
                    .font(.system(size: 12, weight: .medium)).monospacedDigit()
                    .foregroundStyle(Theme.dim)
            }
            if !model.savedMacro.isEmpty {
                Label("Saved as a trajectory", systemImage: "arrow.triangle.2.circlepath")
                    .font(.system(size: 12)).foregroundStyle(Theme.dim)
            }
        }
        .padding(16)
        .card()
    }
}

struct ReceiptDetails: View {
    let receipt: Receipt
    let totals: Usage
    let first: Double?
    let kept: Int
    let cost: Double?

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 84), spacing: 12, alignment: .leading)],
                  alignment: .leading, spacing: 12) {
            if let first {
                Stat(value: Receipt.duration(first), label: "first action")
            }
            Stat(value: "\(receipt.calls)", label: receipt.calls == 1 ? "model call" : "model calls")
            if receipt.calls > 0 {
                Stat(value: Fmt.tok(totals.prompt), label: "input tokens")
                Stat(value: Fmt.tok(totals.output), label: "output tokens")
                Stat(value: Fmt.pct(totals.cachedShare), label: "cached")
                if kept > 0 { Stat(value: Fmt.tok(kept), label: "kept out") }
            }
            if let cost, receipt.showsCost {
                Stat(value: Fmt.cost(cost), label: "est. cost")
            }
        }
    }
}

private struct Stat: View {
    var value: String
    var label: String
    var color: Color = Theme.text
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value).font(.system(size: 14, weight: .semibold)).monospacedDigit().foregroundStyle(color)
                .contentTransition(.numericText())
            Text(label).font(.system(size: 11)).foregroundStyle(Theme.dim)
        }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Footer

private struct FooterBar: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 8) {
            ProviderMenu(model: model)
                .frame(minWidth: 84, maxWidth: 256, alignment: .leading)
            ModeToggle(model: model).fixedSize()
            Spacer(minLength: 0)
            ViewThatFits(in: .horizontal) {
                if model.hasRun {
                    TokenMeter(model: model).fixedSize()
                    Text(Receipt.historyUsage(provider: model.runProvider,
                                              tokens: model.totals.prompt + model.totals.output))
                        .font(.system(size: 11)).monospacedDigit()
                        .foregroundStyle(Theme.dim).fixedSize()
                } else {
                    Text("Hold ⌥ Space to talk").font(.system(size: 12))
                        .foregroundStyle(Theme.faint).fixedSize()
                }
                Color.clear.frame(width: 0, height: 0)
            }
        }
        .padding(.horizontal, 14)
        .frame(height: 40)
        .animation(Theme.spring, value: model.hasRun)
    }
}

private struct ProviderMenu: View {
    let model: AppModel

    var body: some View {
        Menu {
            Section("Ready") {
                ForEach(model.providers.filter(\.ready)) { p in item(p) }
            }
            let rest = model.providers.filter { !$0.ready }
            if !rest.isEmpty {
                Section("Set up") {
                    ForEach(rest) { p in
                        Button(p.account != nil ? "Connect \(p.label)…" : "\(p.label) — \(p.note.isEmpty ? "unavailable" : p.note)") {
                            if let a = p.account { model.connect(a) } else { model.onOpenSettings() }
                        }
                    }
                }
            }
            Divider()
            Button("Accounts & keys…") { model.onOpenSettings() }
        } label: {
            HStack(spacing: 7) {
                PulseDot(color: dotColor, live: model.isRunning)
                Text(providerTitle)
                    .font(.system(size: 11.5, weight: .medium)).foregroundStyle(Theme.dim).lineLimit(1)
                Image(systemName: "chevron.up.chevron.down").font(.system(size: 7.5, weight: .bold)).foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 10).padding(.vertical, 5)
            .background(Capsule().fill(Color.white.opacity(0.05)))
            .overlay(Capsule().stroke(Theme.hair, lineWidth: 0.8))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .disabled(model.isRunning)
        .help(providerTitle)
        .accessibilityLabel("Provider, " + providerTitle)
    }

    private var providerTitle: String {
        if model.isRunning && !model.runProvider.isEmpty {
            if model.runProvider == "native" { return "On device" }
            if model.runProvider == "demo" { return "Demo" }
        }
        guard let selection = model.selectedProvider else { return "Choose a model" }
        if selection.id == "native" { return "On device" }
        return selection.model.isEmpty ? selection.label : "\(selection.label) · \(Fmt.model(selection.model))"
    }

    @ViewBuilder private func item(_ p: ProviderInfo) -> some View {
        let name = "\(p.label) — \(p.model)" + (p.subscription ? "  · subscription" : "")
        Button { model.provider = p.id } label: {
            if p.id == model.selectedProvider?.id { Label(name, systemImage: "checkmark") } else { Text(name) }
        }
    }

    private var dotColor: Color {
        guard let p = model.selectedProvider else { return Theme.faint }
        return p.ready ? Theme.ok : Theme.warn
    }
}

private struct ModeToggle: View {
    let model: AppModel
    @Namespace private var ns

    var body: some View {
        HStack(spacing: 0) {
            seg("auto", "Act without asking (risky commands still ask)")
            seg("confirm", "Ask before every change")
        }
        .padding(2)
        .background(Capsule().fill(Color.white.opacity(0.05)))
        .overlay(Capsule().stroke(Theme.hair, lineWidth: 0.8))
        .disabled(model.isRunning)
        .animation(Theme.snappy, value: model.mode)
    }

    private func seg(_ id: String, _ help: String) -> some View {
        let on = (model.isRunning && model.lastWasVoice ? "confirm" : model.mode) == id
        return Button { model.mode = id } label: {
            Text(id == "auto" ? "Auto" : "Confirm")
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(on ? Color.black : Theme.faint)
                .padding(.horizontal, 10).padding(.vertical, 3.5)
                .background {
                    if on { Capsule().fill(Color.white.opacity(0.92)).matchedGeometryEffect(id: "seg", in: ns) }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
        .help(help)
    }
}

/// Live token accounting: what was sent, what the cache absorbed, what never entered the context.
private struct TokenMeter: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 12) {
            HStack(spacing: 5) {
                Ring(value: model.totals.cachedShare, color: Theme.cached, size: 12, line: 1.8)
                Text(Fmt.tok(model.totals.prompt)).fontWeight(.medium).foregroundStyle(Theme.text.opacity(0.85))
                    .contentTransition(.numericText())
                Text("in").foregroundStyle(Theme.faint)
            }
            .help("Prompt tokens; the ring is the share served from cache (\(Fmt.pct(model.totals.cachedShare)))")
            HStack(spacing: 4) {
                Text(Fmt.tok(model.totals.output)).fontWeight(.medium).foregroundStyle(Theme.text.opacity(0.85))
                    .contentTransition(.numericText())
                Text("out").foregroundStyle(Theme.faint)
            }
            if model.kept > 0 {
                HStack(spacing: 4) {
                    Text(Fmt.tok(model.kept)).fontWeight(.medium).foregroundStyle(Theme.cached.opacity(0.9))
                        .contentTransition(.numericText())
                    Text("kept out").foregroundStyle(Theme.faint)
                }
                .help("Tool output compressed away before it reached the model (\(Fmt.pct(model.keptShare)) of \(Fmt.tok(model.keptRaw)))")
            }
            if let cost = model.cost, model.receipt.showsCost {
                Text(Fmt.cost(cost)).fontWeight(.medium).foregroundStyle(Theme.dim)
                    .contentTransition(.numericText())
            }
        }
        .font(.system(size: 11))
        .monospacedDigit()
        .animation(Theme.spring, value: model.totals)
        .animation(Theme.spring, value: model.kept)
    }
}

extension Notification.Name {
    static let infiniteToggleVoice = Notification.Name("dev.infinite.toggleVoice")
}
