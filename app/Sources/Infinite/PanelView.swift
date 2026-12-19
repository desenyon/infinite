import SwiftUI

private struct HeightKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

private struct BodyHeightKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

// MARK: - Root

struct PanelView: View {
    let model: AppModel
    var onHeight: (CGFloat) -> Void
    var onHide: () -> Void
    @FocusState private var inputFocused: Bool
    @FocusState private var replyFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            InputBar(model: model, focused: $inputFocused)
            if showsBody {
                Hairline()
                BodyView(model: model, replyFocused: $replyFocused)
                    .transition(.opacity)
            }
            Hairline()
            FooterBar(model: model)
        }
        .frame(width: Layout.width)
        .fixedSize(horizontal: false, vertical: true)
        .background(GeometryReader { g in Color.clear.preference(key: HeightKey.self, value: g.size.height) })
        .onPreferenceChange(HeightKey.self) { h in onHeight(h) }
        .frame(maxHeight: .infinity, alignment: .top)
        .environment(\.colorScheme, .dark)
        .onExitCommand { onHide() }
        .onChange(of: model.focusTick) { inputFocused = true }
        .onChange(of: model.replyFocusTick) { replyFocused = true }
        .onAppear { inputFocused = true }
        .animation(Theme.spring, value: showsBody)
    }

    private var showsBody: Bool {
        model.hasRun || !model.recent.isEmpty || model.showsAXBanner || model.error != nil
            || model.hostState != .ready
    }
}

// MARK: - Input

private struct InputBar: View {
    let model: AppModel
    var focused: FocusState<Bool>.Binding

    var body: some View {
        HStack(spacing: 14) {
            Glyph(active: model.isRunning || model.listening, size: 26, level: model.micLevel,
                  color: model.listening ? Theme.err : model.needsUser ? Theme.warn : Theme.accent)
            ZStack(alignment: .leading) {
                if model.draft.isEmpty {
                    Text(placeholder)
                        .font(.system(size: 19, weight: .regular))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .allowsHitTesting(false)
                }
                TextField("", text: Binding(get: { model.draft }, set: { model.draft = $0 }))
                    .textFieldStyle(.plain)
                    .font(.system(size: 19, weight: .regular))
                    .foregroundStyle(Theme.text)
                    .focused(focused)
                    .disabled(model.isRunning)
                    .onSubmit { model.submit() }
            }
            .frame(maxWidth: .infinity)

            if model.isRunning {
                Button(action: model.stop) {
                    HStack(spacing: 5) {
                        Image(systemName: "stop.fill").font(.system(size: 9))
                        Text("Stop")
                    }
                }
                .buttonStyle(GlassButtonStyle(tint: Theme.err))
                .keyboardShortcut(".", modifiers: .command)
                .help("Stop (⌘.)")
            } else {
                MicButton(model: model)
            }
        }
        .padding(.horizontal, 18)
        .frame(height: 64)
    }

    private var placeholder: String {
        if model.listening { return "Listening…" }
        if model.isRunning { return model.needsUser ? "Waiting for you below…" : "Working… ⌘. to stop" }
        switch model.hostState {
        case .starting: return "Starting the agent…"
        case .failed: return "Agent unavailable — see below"
        case .ready:
            if model.canFollowUp { return "Follow up — it remembers this session" }
            return "Type a task — or hold ⌥Space and say it"
        }
    }
}

private struct MicButton: View {
    let model: AppModel
    private let hover = State(initialValue: false)

    var body: some View {
        Button { NotificationCenter.default.post(name: .infiniteToggleVoice, object: nil) } label: {
            ZStack {
                Circle().fill(model.listening ? Theme.err.opacity(0.22) : Color.white.opacity(hover.wrappedValue ? 0.12 : 0.06))
                if model.listening {
                    Bars(level: model.micLevel).frame(width: 14, height: 14)
                } else {
                    Image(systemName: "mic.fill").font(.system(size: 13, weight: .semibold)).foregroundStyle(Theme.dim)
                }
            }
            .frame(width: 32, height: 32)
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
        .help("Dictate (hold ⌥Space anywhere)")
    }
}

private struct Bars: View {
    var level: Double
    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            HStack(spacing: 2) {
                ForEach(0..<4, id: \.self) { i in
                    let wobble = 0.35 + 0.65 * abs(sin(t * 7 + Double(i) * 1.3))
                    Capsule().fill(Theme.err)
                        .frame(width: 2.2, height: max(3, 14 * min(1, 0.25 + level * 1.6) * wobble))
                }
            }
        }
    }
}

// MARK: - Body

private struct BodyView: View {
    let model: AppModel
    var replyFocused: FocusState<Bool>.Binding
    private let contentHeight = State(initialValue: CGFloat(80))

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: .leading, spacing: 12) {
                    Banners(model: model)
                    if model.hasRun {
                        RunView(model: model, replyFocused: replyFocused)
                    } else {
                        IdleView(model: model)
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .padding(.horizontal, 18)
                .padding(.top, 14)
                .padding(.bottom, 8)
                .background(GeometryReader { g in Color.clear.preference(key: BodyHeightKey.self, value: g.size.height) })
            }
            .frame(height: min(contentHeight.wrappedValue, Layout.maxBody))
            .onPreferenceChange(BodyHeightKey.self) { h in contentHeight.wrappedValue = h }
            .onChange(of: model.scrollTick) {
                withAnimation(.easeOut(duration: 0.22)) { proxy.scrollTo("bottom", anchor: .bottom) }
            }
        }
    }
}

private struct Banners: View {
    let model: AppModel

    var body: some View {
        if case .failed(let why) = model.hostState {
            Banner(icon: "bolt.horizontal.circle", color: Theme.err, title: "The agent backend isn't running", detail: why) {
                Button("Settings") { model.onOpenSettings() }.buttonStyle(GlassButtonStyle(tint: Theme.err))
            }
        }
        if model.hostState == .ready && model.showsAXBanner {
            Banner(icon: "hand.raised", color: Theme.warn, title: "Allow Accessibility to work in apps",
                   detail: "Infinite reads apps as compact text through the accessibility tree — no screenshots, no cursor takeover.") {
                Button("Later") { model.axBannerDismissed = true }.buttonStyle(GlassButtonStyle(tint: Theme.dim))
                Button("Allow…") { Permissions.requestAccessibility() }.buttonStyle(GlassButtonStyle(tint: Theme.warn, prominent: true))
            }
        }
        if let e = model.error {
            Banner(icon: "exclamationmark.triangle", color: Theme.err, title: e, detail: nil) {
                if e.contains("Settings") {
                    Button("Settings") { model.onOpenSettings() }.buttonStyle(GlassButtonStyle(tint: Theme.err))
                }
                Button { model.error = nil } label: { Image(systemName: "xmark") }.buttonStyle(GlassButtonStyle(tint: Theme.dim))
            }
        }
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
            Image(systemName: icon).font(.system(size: 15, weight: .semibold)).foregroundStyle(color)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Theme.text)
                if let detail { Text(detail).font(.system(size: 11.5)).foregroundStyle(Theme.dim).lineLimit(3) }
            }
            Spacer(minLength: 8)
            actions()
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(color.opacity(0.09)))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(color.opacity(0.22), lineWidth: 0.8))
    }
}

// MARK: - Idle

private struct IdleView: View {
    let model: AppModel

    private let ideas: [(String, String)] = [
        ("play.fill", "Run the demo (no key)"),
        ("folder", "Tidy my Desktop"),
        ("doc.text.magnifyingglass", "Largest files in Downloads"),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                ForEach(ideas, id: \.1) { icon, text in
                    Button {
                        if text.hasPrefix("Run the demo") {
                            model.provider = "demo"; model.draft = ""; model.submit()
                        } else {
                            model.draft = text; model.focusTick += 1
                        }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: icon).font(.system(size: 10.5, weight: .semibold))
                            Text(text).lineLimit(1)
                        }
                    }
                    .buttonStyle(GlassButtonStyle(tint: icon == "play.fill" ? Theme.accent : Theme.dim))
                }
            }
            if !model.recent.isEmpty {
                Text("RECENT")
                    .font(.system(size: 10, weight: .bold)).tracking(0.8).foregroundStyle(Theme.faint)
                    .padding(.top, 6)
                VStack(spacing: 2) {
                    ForEach(model.recent.prefix(6)) { r in RecentRow(run: r) { model.reuse(r) } }
                }
                .padding(.horizontal, -8)
            }
        }
    }
}

private struct RecentRow: View {
    let run: RunSummary
    let action: () -> Void

    var body: some View {
        HoverRow(action: action) {
            HStack(spacing: 10) {
                StatusGlyph(status: run.status)
                Text(run.task).font(.system(size: 13)).foregroundStyle(Theme.text).lineLimit(1)
                Spacer(minLength: 12)
                if run.rawObs > run.sentObs && run.rawObs > 0 {
                    Chip(text: "↓ " + Fmt.saved(1 - Double(run.sentObs) / Double(run.rawObs)), color: Theme.cached)
                        .help("Share of tool output kept out of the model's context")
                }
                Text(run.steps == 0 && run.status == "done" ? "replayed · 0 tok" : "\(run.steps) steps · \(Fmt.tok(run.prompt + run.output)) tok")
                    .font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                Text(Fmt.ago(run.date)).font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                    .frame(width: 30, alignment: .trailing)
            }
            .padding(.horizontal, 8).padding(.vertical, 7)
        }
    }
}

private struct StatusGlyph: View {
    var status: String
    var body: some View {
        let (icon, color): (String, Color) = switch status {
        case "done": ("checkmark.circle.fill", Theme.ok)
        case "ask": ("questionmark.circle.fill", Theme.warn)
        case "interrupted": ("stop.circle.fill", Theme.dim)
        case "running": ("circle.dotted", Theme.accent)
        default: ("xmark.circle.fill", Theme.err)
        }
        Image(systemName: icon).font(.system(size: 12)).foregroundStyle(color)
    }
}

// MARK: - Run

private struct RunView: View {
    let model: AppModel
    var replyFocused: FocusState<Bool>.Binding

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !model.previous.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(model.previous) { t in PastTurnRow(turn: t) }
                }
                .padding(.horizontal, -8)
                .transition(.opacity)
            }
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                if model.turn > 1 {
                    Image(systemName: "arrowshape.turn.up.right.fill")
                        .font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.accent)
                        .help("Follow-up: same session, so everything above is served from the prompt cache")
                }
                Text(model.runTask)
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .lineLimit(2)
                Spacer(minLength: 8)
                RunStatus(model: model)
            }
            if !model.contextApp.isEmpty {
                HStack(spacing: 6) {
                    Image(systemName: "eye").font(.system(size: 9.5, weight: .semibold))
                    Text(model.contextDetail ? "Read \(model.contextApp) up front · \(Fmt.tok(model.contextTokens)) tok · no look step"
                                             : "Knows you're in \(model.contextApp) · \(model.contextTokens) tok")
                }
                .font(.system(size: 11)).foregroundStyle(Theme.faint)
                .help("Sent with the task, so the first model call can act right away instead of spending a round trip observing")
            }
            ForEach(model.steps) { step in
                StepView(step: step, model: model)
                    .transition(.asymmetric(insertion: .move(edge: .bottom).combined(with: .opacity), removal: .opacity))
            }
            if !model.typing.isEmpty {
                HStack(spacing: 8) {
                    Text(model.typing).font(Theme.mono(12)).foregroundStyle(Theme.accent.opacity(0.75)).lineLimit(1)
                    Caret()
                }
                .padding(.leading, 26)
                .transition(.opacity)
            }
            ForEach(model.approvals) { a in ApprovalCard(approval: a, model: model).transition(.scale(scale: 0.97).combined(with: .opacity)) }
            if let q = model.question {
                AskCard(question: q, model: model, focused: replyFocused).transition(.scale(scale: 0.97).combined(with: .opacity))
            }
            if model.phase == .finished { FinalCard(model: model).transition(.move(edge: .bottom).combined(with: .opacity)) }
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
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 9) {
                    StatusGlyph(status: turn.status)
                    Text(turn.task).font(.system(size: 12.5, weight: .medium)).foregroundStyle(Theme.dim).lineLimit(1)
                    Spacer(minLength: 10)
                    Text("\(turn.calls) \(turn.calls == 1 ? "call" : "calls") · \(Fmt.tok(turn.tokens)) tok")
                        .font(.system(size: 10.5)).monospacedDigit().foregroundStyle(Theme.faint)
                    if turn.cachedShare > 0 {
                        Chip(text: Fmt.pct(turn.cachedShare) + " cached", color: Theme.cached)
                    }
                }
                if !turn.answer.isEmpty {
                    Text(turn.answer)
                        .font(.system(size: 12)).foregroundStyle(Theme.faint)
                        .lineLimit(open.wrappedValue ? nil : 1)
                        .fixedSize(horizontal: false, vertical: open.wrappedValue)
                        .textSelection(.enabled)
                        .padding(.leading, 21)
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
                Chip(text: Fmt.model(model.escalatedTo), color: Theme.write, icon: "arrow.up.right")
                    .help("The cheap model stalled; the run moved to \(model.escalatedTo) with its history intact")
                    .transition(.scale.combined(with: .opacity))
            }
            phaseChip
        }
        .animation(Theme.spring, value: model.escalatedTo)
    }

    @ViewBuilder private var phaseChip: some View {
        switch model.phase {
        case .running:
            if model.needsUser {
                Chip(text: "Needs you", color: Theme.warn, icon: "hand.raised.fill")
            } else {
                HStack(spacing: 6) {
                    Spinner(size: 10)
                    Text(model.replayed && model.currentStep == 0 ? "Replaying" : "Step \(max(1, model.currentStep))")
                        .font(.system(size: 11, weight: .semibold)).foregroundStyle(Theme.accent)
                }
            }
        case .finished:
            switch model.status {
            case "done": Chip(text: "Done", color: Theme.ok, icon: "checkmark")
            case "interrupted": Chip(text: "Stopped", color: Theme.dim, icon: "stop.fill")
            case "max_steps": Chip(text: "Step limit", color: Theme.warn)
            case "limit": Chip(text: "Spend cap", color: Theme.warn, icon: "gauge.with.dots.needle.100percent")
            case "ask": Chip(text: "Question", color: Theme.warn, icon: "questionmark")
            default: Chip(text: model.status.capitalized, color: Theme.err)
            }
        case .idle:
            EmptyView()
        }
    }
}

private struct StepView: View {
    let step: StepRow
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                ZStack {
                    Circle().fill(step.replay ? Theme.write.opacity(0.2) : Theme.accent.opacity(0.16))
                    if step.replay {
                        Image(systemName: "arrow.triangle.2.circlepath").font(.system(size: 8.5, weight: .bold)).foregroundStyle(Theme.write)
                    } else {
                        Text("\(step.id)").font(.system(size: 9.5, weight: .bold)).monospacedDigit().foregroundStyle(Theme.accent)
                    }
                }
                .frame(width: 18, height: 18)
                if step.replay {
                    Text("Replaying saved trajectory").font(.system(size: 11.5, weight: .semibold)).foregroundStyle(Theme.write)
                    Text(step.replayName).font(Theme.mono(11)).foregroundStyle(Theme.faint)
                    Spacer()
                    Chip(text: "0 model tokens", color: Theme.write)
                } else {
                    StepMeta(step: step)
                }
            }
            VStack(alignment: .leading, spacing: 1) {
                ForEach(step.notes.filter { !$0.isEmpty }, id: \.self) { n in
                    Text(n).font(.system(size: 11.5)).italic().foregroundStyle(Theme.dim).padding(.leading, 10).padding(.vertical, 2)
                }
                ForEach(step.actions) { a in ActionView(action: a, expanded: model.expanded.contains(a.id)) { model.toggle(a) } }
                if !step.tail.isEmpty {
                    Text(step.tail.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: ""))
                        .font(.system(size: 11)).foregroundStyle(Theme.warn.opacity(0.85)).padding(.leading, 10).padding(.vertical, 2)
                }
                if !step.escalation.isEmpty {
                    HStack(spacing: 6) {
                        Image(systemName: "arrow.up.right.circle.fill").font(.system(size: 11))
                        Text("Escalated \(step.escalation)").fontWeight(.semibold)
                        Text("· same history, picks up from here").foregroundStyle(Theme.faint)
                    }
                    .font(.system(size: 11.5)).foregroundStyle(Theme.write)
                    .padding(.leading, 10).padding(.vertical, 3)
                    .transition(.opacity)
                }
            }
            .padding(.leading, 8)
            .overlay(alignment: .leading) {
                Rectangle().fill(LinearGradient(colors: [Theme.accent.opacity(0.35), Theme.accent.opacity(0.05)],
                                                startPoint: .top, endPoint: .bottom))
                    .frame(width: 1.2).padding(.leading, 8.4)
            }
            .padding(.leading, 0)
        }
    }
}

private struct StepMeta: View {
    let step: StepRow
    var body: some View {
        HStack(spacing: 10) {
            if let u = step.usage {
                Meta(label: "new", value: Fmt.tok(u.input + u.cacheWrite), color: Theme.write)
                Meta(label: "cached", value: Fmt.tok(u.cacheRead), color: Theme.cached)
                Meta(label: "out", value: Fmt.tok(u.output), color: Theme.output)
                Text(Fmt.secs(step.latency)).font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                if step.cutEarly {
                    Chip(text: "cut early", color: Theme.warn, icon: "scissors")
                        .help("The stream was closed as soon as a command failed or the task finished — no tokens spent on commands that wouldn't run.")
                }
            } else {
                Text("thinking").font(.system(size: 11, weight: .medium)).foregroundStyle(Theme.faint)
                if step.context > 0 {
                    Text("· \(Fmt.tok(step.context)) in context").font(.system(size: 11)).monospacedDigit().foregroundStyle(Theme.faint)
                }
            }
            Spacer(minLength: 0)
        }
    }
}

private struct Meta: View {
    var label: String
    var value: String
    var color: Color
    var body: some View {
        HStack(spacing: 4) {
            Circle().fill(color).frame(width: 5, height: 5)
            Text(value).font(.system(size: 11, weight: .semibold)).monospacedDigit().foregroundStyle(Theme.text.opacity(0.85))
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
                HStack(spacing: 8) {
                    Group {
                        switch action.state {
                        case .running: Spinner(size: 10)
                        case .ok: Image(systemName: "checkmark").font(.system(size: 9, weight: .heavy)).foregroundStyle(Theme.ok)
                        case .failed: Image(systemName: "xmark").font(.system(size: 9, weight: .heavy)).foregroundStyle(Theme.err)
                        }
                    }
                    .frame(width: 12)
                    Image(systemName: ToolKind.icon(action.command))
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(Theme.faint)
                        .frame(width: 14)
                    Text(action.title)
                        .font(Theme.mono(12))
                        .foregroundStyle(action.state == .failed ? Theme.err.opacity(0.95) : Theme.text.opacity(0.9))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 10)
                    if action.state != .running {
                        if action.saved >= 0.25 {
                            Text("↓\(Fmt.saved(action.saved))")
                                .font(.system(size: 10.5, weight: .semibold)).monospacedDigit().foregroundStyle(Theme.cached)
                                .help("\(Fmt.tok(action.raw)) tokens of output compressed to \(Fmt.tok(action.tokens))")
                        }
                        Text("\(Fmt.tok(action.tokens)) tok")
                            .font(.system(size: 10.5)).monospacedDigit().foregroundStyle(Theme.faint)
                    }
                    Image(systemName: "chevron.right")
                        .font(.system(size: 8, weight: .bold)).foregroundStyle(Theme.faint)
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
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.black.opacity(0.28)))
                .padding(.leading, 28).padding(.trailing, 4).padding(.bottom, 4)
                .transition(.opacity)
            }
        }
        .animation(Theme.spring, value: expanded)
        .animation(Theme.quick, value: action.state)
    }
}

// MARK: - Cards

private struct ApprovalCard: View {
    let approval: Approval
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: approval.reason == "risky" ? "exclamationmark.shield.fill" : "hand.raised.fill")
                    .foregroundStyle(Theme.warn)
                Text(approval.reason == "risky" ? "This command matches the risky-command policy" : "Allow this step?")
                    .font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Theme.text)
            }
            Text(approval.command)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.text)
                .textSelection(.enabled)
                .lineLimit(8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(10)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.black.opacity(0.3)))
            HStack {
                Spacer()
                Button("Deny") { model.approve(approval, false) }
                    .buttonStyle(GlassButtonStyle(tint: Theme.dim))
                    .keyboardShortcut(.escape, modifiers: [])
                Button("Allow") { model.approve(approval, true) }
                    .buttonStyle(GlassButtonStyle(tint: Theme.warn, prominent: true))
                    .keyboardShortcut(.return, modifiers: .command)
            }
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Theme.warn.opacity(0.08)))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Theme.warn.opacity(0.3), lineWidth: 0.8))
    }
}

private struct AskCard: View {
    let question: String
    let model: AppModel
    var focused: FocusState<Bool>.Binding

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "bubble.left.and.text.bubble.right.fill").foregroundStyle(Theme.accent)
                Text(question).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                TextField("Reply…", text: Binding(get: { model.reply }, set: { model.reply = $0 }))
                    .textFieldStyle(.plain)
                    .font(.system(size: 13))
                    .focused(focused)
                    .onSubmit { model.sendReply() }
                    .padding(.horizontal, 10).padding(.vertical, 7)
                    .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.black.opacity(0.28)))
                Button("Send") { model.sendReply() }
                    .buttonStyle(GlassButtonStyle(tint: Theme.accent, prominent: true))
                    .disabled(model.reply.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Theme.accent.opacity(0.08)))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Theme.accent.opacity(0.3), lineWidth: 0.8))
    }
}

private struct FinalCard: View {
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !model.answer.isEmpty {
                Text(model.answer)
                    .font(.system(size: 13.5))
                    .foregroundStyle(Theme.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 14) {
                if let fa = model.firstAction {
                    Stat(value: fa < 1 ? "\(Int(fa * 1000)) ms" : Fmt.secs(fa), label: "to first action", color: Theme.accent)
                }
                Stat(value: Fmt.secs(model.elapsed), label: "total")
                Stat(value: "\(model.steps.filter { !$0.replay }.count)", label: model.steps.filter { !$0.replay }.count == 1 ? "model call" : "model calls")
                Stat(value: Fmt.tok(model.totals.prompt), label: "prompt")
                Stat(value: Fmt.pct(model.totals.cachedShare), label: "cached", color: Theme.cached)
                if model.kept > 0 { Stat(value: Fmt.tok(model.kept), label: "kept out", color: Theme.cached) }
                Stat(value: Fmt.cost(model.cost), label: "cost")
                Spacer()
                if model.canFollowUp {
                    HStack(spacing: 4) {
                        Keycap(text: "⏎"); Text("follow up").foregroundStyle(Theme.faint)
                    }
                    .font(.system(size: 11))
                    .help("Type above: the next task continues this session from the prompt cache")
                }
                Button("New task") { model.clearRun() }.buttonStyle(GlassButtonStyle(tint: Theme.dim))
                    .keyboardShortcut("n", modifiers: .command)
            }
            if !model.savedMacro.isEmpty {
                HStack(spacing: 6) {
                    Image(systemName: "arrow.triangle.2.circlepath").font(.system(size: 10, weight: .bold))
                    Text("Saved as a trajectory — run the same task again and it replays with zero model calls.")
                }
                .font(.system(size: 11.5)).foregroundStyle(Theme.write)
            }
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(tint.opacity(0.07)))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(tint.opacity(0.25), lineWidth: 0.8))
    }

    private var tint: Color { model.status == "done" ? Theme.ok : model.status == "interrupted" ? Color.white : Theme.err }
}

private struct Stat: View {
    var value: String
    var label: String
    var color: Color = Theme.text
    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).font(.system(size: 13, weight: .semibold)).monospacedDigit().foregroundStyle(color)
            Text(label).font(.system(size: 10)).foregroundStyle(Theme.faint)
        }
    }
}

// MARK: - Footer

private struct FooterBar: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 10) {
            ProviderMenu(model: model)
            ModeToggle(model: model)
            Spacer(minLength: 8)
            if model.hasRun {
                TokenMeter(model: model).transition(.opacity)
            } else {
                HStack(spacing: 5) {
                    Keycap(text: "⏎"); Text("run").foregroundStyle(Theme.faint)
                    Keycap(text: "esc").padding(.leading, 6); Text("hide").foregroundStyle(Theme.faint)
                    Keycap(text: "⌥ Space").padding(.leading, 6); Text("hold to talk").foregroundStyle(Theme.faint)
                }
                .font(.system(size: 11))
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
            ForEach(model.providers) { p in
                Button {
                    model.provider = p.id
                } label: {
                    if p.id == model.selectedProvider?.id {
                        Label("\(p.label) — \(p.model)", systemImage: "checkmark")
                    } else {
                        Text("\(p.label) — \(p.model)" + (p.ready ? "" : "  (\(p.note.isEmpty ? "unavailable" : p.note))"))
                    }
                }
            }
            Divider()
            Button("API keys & settings…") { model.onOpenSettings() }
        } label: {
            HStack(spacing: 6) {
                Circle().fill(dotColor).frame(width: 6, height: 6)
                Text(model.selectedProvider.map { "\($0.label) · \($0.model)" } ?? "Provider")
                    .font(.system(size: 11.5, weight: .medium)).foregroundStyle(Theme.dim).lineLimit(1)
                Image(systemName: "chevron.up.chevron.down").font(.system(size: 8, weight: .bold)).foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 9).padding(.vertical, 5)
            .background(Capsule().fill(Color.white.opacity(0.06)))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(model.isRunning)
    }

    private var dotColor: Color {
        guard let p = model.selectedProvider else { return Theme.faint }
        return p.ready ? (p.id == "demo" ? Theme.write : Theme.ok) : Theme.warn
    }
}

private struct ModeToggle: View {
    let model: AppModel
    @Namespace private var ns

    var body: some View {
        HStack(spacing: 0) {
            seg("auto", "Autonomous", "bolt.fill")
            seg("confirm", "Ask before acting", "hand.raised.fill")
        }
        .padding(2)
        .background(Capsule().fill(Color.white.opacity(0.06)))
        .disabled(model.isRunning)
        .animation(Theme.spring, value: model.mode)
    }

    private func seg(_ id: String, _ help: String, _ icon: String) -> some View {
        let on = model.mode == id
        return Button { model.mode = id } label: {
            HStack(spacing: 4) {
                Image(systemName: icon).font(.system(size: 8.5, weight: .bold))
                Text(id == "auto" ? "Auto" : "Confirm").font(.system(size: 11, weight: .semibold))
            }
            .foregroundStyle(on ? Theme.text : Theme.faint)
            .padding(.horizontal, 9).padding(.vertical, 3.5)
            .background {
                if on { Capsule().fill(Color.white.opacity(0.13)).matchedGeometryEffect(id: "seg", in: ns) }
            }
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help(help)
    }
}

/// Live token accounting: what was sent, what the cache absorbed, what never entered the context.
private struct TokenMeter: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 12) {
            HStack(spacing: 5) {
                Ring(value: model.totals.cachedShare, color: Theme.cached, size: 13, line: 2.2)
                Text(Fmt.tok(model.totals.prompt)).fontWeight(.semibold).foregroundStyle(Theme.text.opacity(0.9))
                    .contentTransition(.numericText())
                Text("prompt").foregroundStyle(Theme.faint)
            }
            .help("Prompt tokens; the ring is the share served from cache (\(Fmt.pct(model.totals.cachedShare)))")
            HStack(spacing: 4) {
                Text(Fmt.tok(model.totals.output)).fontWeight(.semibold).foregroundStyle(Theme.output)
                    .contentTransition(.numericText())
                Text("out").foregroundStyle(Theme.faint)
            }
            if model.kept > 0 {
                HStack(spacing: 4) {
                    Text(Fmt.tok(model.kept)).fontWeight(.semibold).foregroundStyle(Theme.cached)
                        .contentTransition(.numericText())
                    Text("kept out").foregroundStyle(Theme.faint)
                }
                .help("Tool output compressed away before it reached the model (\(Fmt.pct(model.keptShare)) of \(Fmt.tok(model.keptRaw)))")
            }
            Text(Fmt.cost(model.cost)).fontWeight(.semibold).foregroundStyle(Theme.dim)
                .contentTransition(.numericText())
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
