import SwiftUI

extension Color {
    init(hex: UInt32, _ alpha: Double = 1) {
        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255, opacity: alpha)
    }
}

/// Black, white, and three signal colors that only ever mean one thing:
/// green = done / served from cache, amber = waiting on you, red = failed.
enum Theme {
    static let bg = Color(hex: 0x000000)
    static let accent = Color.white
    static let ok = Color(hex: 0x3DDC97)
    static let cached = Color(hex: 0x3DDC97)
    static let warn = Color(hex: 0xF5B544)
    static let err = Color(hex: 0xFF5F57)
    static let output = Color.white.opacity(0.72)
    static let write = Color.white.opacity(0.9)

    static let text = Color.white.opacity(0.95)
    static let dim = Color.white.opacity(0.73)
    static let faint = Color.white.opacity(0.56)
    static let ghost = Color.white.opacity(0.46)
    static let hair = Color.white.opacity(0.075)
    static let card = Color.white.opacity(0.035)
    static let cardHi = Color.white.opacity(0.065)

    static func mono(_ size: CGFloat = 12, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }
    static let spring = Animation.spring(response: 0.34, dampingFraction: 0.88)
    static let snappy = Animation.spring(response: 0.26, dampingFraction: 0.82)
    static let quick = Animation.easeOut(duration: 0.14)
    /// Rows rise a few points as they fade in: motion that says "new", not "look at me".
    static let rise = AnyTransition.asymmetric(insertion: .opacity.combined(with: .offset(y: 6)), removal: .opacity)
}

enum Layout {
    static let width: CGFloat = 720
    static let maxBody: CGFloat = 480
    static let radius: CGFloat = 20
}

enum Fmt {
    static func tok(_ n: Int) -> String {
        switch n {
        case 1_000_000...: return String(format: "%.1fM", Double(n) / 1e6)
        case 100_000...: return "\(n / 1000)k"
        case 1000...: return String(format: "%.1fk", Double(n) / 1000)
        default: return "\(n)"
        }
    }

    static func cost(_ c: Double?) -> String {
        guard let c else { return "—" }
        if c == 0 { return "$0" }
        return c < 0.01 ? String(format: "$%.4f", c) : String(format: "$%.3f", c)
    }

    /// "claude-sonnet-5-5" → "sonnet 5.5", "org/model" → "model".
    static func model(_ m: String) -> String {
        var s = m.split(separator: "/").last.map(String.init) ?? m
        if s.hasPrefix("claude-") {
            s.removeFirst(7)
            let parts = s.split(separator: "-")
            if let name = parts.first {
                let ver = parts.dropFirst().prefix { $0.allSatisfy(\.isNumber) }.joined(separator: ".")
                return ver.isEmpty ? String(name) : "\(name) \(ver)"
            }
        }
        return s
    }

    static func pct(_ x: Double) -> String { "\(Int((x * 100).rounded()))%" }

    /// Savings shares never round up to a misleading 100%.
    static func saved(_ x: Double) -> String {
        let p = x * 100
        return p >= 99.5 && p < 100 ? String(format: "%.1f%%", min(p, 99.9)) : "\(Int(p.rounded()))%"
    }

    static func secs(_ s: Double) -> String {
        s < 10 ? String(format: "%.1fs", s) : s < 90 ? "\(Int(s))s" : "\(Int(s) / 60)m \(Int(s) % 60)s"
    }

    static func ago(_ d: Date?) -> String {
        guard let d else { return "" }
        let s = Date().timeIntervalSince(d)
        switch s {
        case ..<60: return "now"
        case ..<3600: return "\(Int(s / 60))m"
        case ..<86400: return "\(Int(s / 3600))h"
        default: return "\(Int(s / 86400))d"
        }
    }
}

/// The mark: a lemniscate. Idle, a quiet outline. Working, a comet runs the loop with a fading
/// tail. Listening, the stroke swells with the voice.
struct Glyph: View {
    var active: Bool
    var size: CGFloat = 26
    var level: Double = 0
    var color: Color = Theme.accent

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 60, paused: !active)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            Canvas { ctx, sz in
                let loop = Self.loop(in: CGRect(origin: .zero, size: sz).insetBy(dx: 1.5, dy: sz.height * 0.22))
                let w = max(1.5, sz.width * 0.07) * (1 + min(level, 1) * 0.9)
                let style = StrokeStyle(lineWidth: w, lineCap: .round, lineJoin: .round)
                ctx.stroke(loop, with: .color(active ? color.opacity(0.14) : Theme.dim), style: style)
                guard active else { return }
                let head = (t * 0.5).truncatingRemainder(dividingBy: 1)
                let n = 14, len = 0.42
                for i in 0..<n {  // tail: short segments, each a little fainter
                    let b = head - len * Double(i) / Double(n)
                    let o = pow(1 - Double(i) / Double(n), 1.6)
                    for (x, y) in Self.segments(b, len / Double(n) + 0.004) {
                        ctx.stroke(loop.trimmedPath(from: x, to: y), with: .color(color.opacity(o)), style: style)
                    }
                }
            }
        }
        .frame(width: size, height: size)
        .accessibilityLabel(active ? "Working" : "Infinite")
    }

    /// Trim ranges for a segment ending at `head` that may wrap past the start of the closed path.
    static func segments(_ head: Double, _ len: Double) -> [(Double, Double)] {
        let h = head < 0 ? head + 1 : head
        let a = h - len
        return a >= 0 ? [(a, h)] : [(0, h), (1 + a, 1)]
    }

    static func loop(in r: CGRect) -> Path {
        var p = Path()
        let n = 120
        for i in 0...n {
            let th = Double(i) / Double(n) * 2 * .pi
            let d = 1 + sin(th) * sin(th)
            let x = r.midX + r.width / 2 * cos(th) / d
            let y = r.midY + r.height * 1.35 * sin(th) * cos(th) / d
            i == 0 ? p.move(to: CGPoint(x: x, y: y)) : p.addLine(to: CGPoint(x: x, y: y))
        }
        p.closeSubpath()
        return p
    }
}

/// A 1-pt line with a soft highlight sweeping across it: the "working" signal under the input.
struct ActivityLine: View {
    var active: Bool
    var color: Color = .white

    var body: some View {
        GeometryReader { g in
            TimelineView(.animation(minimumInterval: 1 / 60, paused: !active)) { tl in
                let p = (tl.date.timeIntervalSinceReferenceDate / 1.6).truncatingRemainder(dividingBy: 1)
                ZStack(alignment: .leading) {
                    Rectangle().fill(Theme.hair)
                    if active {
                        Rectangle()
                            .fill(LinearGradient(stops: [
                                .init(color: color.opacity(0), location: 0),
                                .init(color: color.opacity(0.8), location: 0.5),
                                .init(color: color.opacity(0), location: 1),
                            ], startPoint: .leading, endPoint: .trailing))
                            .frame(width: g.size.width * 0.35)
                            .offset(x: g.size.width * (-0.35 + 1.7 * p))
                            .transition(.opacity)
                    }
                }
            }
        }
        .frame(height: 1)
        .clipped()
        .animation(Theme.quick, value: active)
    }
}

/// Text that a light band passes over while something is in progress.
struct Shimmer: ViewModifier {
    var active: Bool

    func body(content: Content) -> some View {
        if active {
            TimelineView(.animation(minimumInterval: 1 / 60)) { tl in
                let p = (tl.date.timeIntervalSinceReferenceDate / 1.5).truncatingRemainder(dividingBy: 1)
                content.overlay {
                    GeometryReader { g in
                        LinearGradient(stops: [.init(color: .clear, location: 0),
                                               .init(color: .white, location: 0.5),
                                               .init(color: .clear, location: 1)],
                                       startPoint: .leading, endPoint: .trailing)
                            .frame(width: max(40, g.size.width * 0.35))
                            .offset(x: g.size.width * (-0.35 + 1.7 * p))
                    }
                    .mask(content)
                }
            }
        } else {
            content
        }
    }
}

extension View {
    func shimmer(_ active: Bool) -> some View { modifier(Shimmer(active: active)) }
}

/// A ring that fills to `value` (0…1).
struct Ring: View {
    var value: Double
    var color: Color
    var size: CGFloat = 14
    var line: CGFloat = 2

    var body: some View {
        ZStack {
            Circle().stroke(Color.white.opacity(0.1), lineWidth: line)
            Circle().trim(from: 0, to: max(0.001, min(1, value)))
                .stroke(color, style: StrokeStyle(lineWidth: line, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .frame(width: size, height: size)
        .animation(Theme.spring, value: value)
    }
}

struct Hairline: View {
    var body: some View { Rectangle().fill(Theme.hair).frame(height: 1) }
}

/// Small label. Neutral by default; colored only for a signal.
struct Chip: View {
    var text: String
    var color: Color = Theme.dim
    var icon: String? = nil

    var body: some View {
        HStack(spacing: 4) {
            if let icon { Image(systemName: icon).font(.system(size: 8.5, weight: .bold)) }
            Text(text).font(.system(size: 10.5, weight: .medium)).monospacedDigit()
        }
        .foregroundStyle(color)
        .padding(.horizontal, 7).padding(.vertical, 2.5)
        .background(Capsule().fill(color.opacity(0.1)))
        .overlay(Capsule().stroke(color.opacity(0.16), lineWidth: 0.6))
    }
}

struct Keycap: View {
    var text: String
    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .medium, design: .rounded))
            .foregroundStyle(Theme.faint)
            .padding(.horizontal, 5).padding(.vertical, 1.5)
            .background(RoundedRectangle(cornerRadius: 4, style: .continuous).fill(Color.white.opacity(0.05)))
            .overlay(RoundedRectangle(cornerRadius: 4, style: .continuous).stroke(Theme.hair, lineWidth: 0.8))
    }
}

/// Buttons: quiet by default, solid white when prominent.
struct GlassButtonStyle: ButtonStyle {
    var tint: Color = .white
    var prominent = false

    func makeBody(configuration: Configuration) -> some View {
        GlassButtonBody(configuration: configuration, tint: tint, prominent: prominent)
    }
}

private struct GlassButtonBody: View {
    let configuration: ButtonStyleConfiguration
    let tint: Color
    let prominent: Bool
    private let hover = State(initialValue: false)

    var body: some View {
        configuration.label
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(prominent ? Color.black : tint.opacity(hover.wrappedValue ? 1 : 0.86))
            .padding(.horizontal, 11).padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(prominent ? AnyShapeStyle(tint.opacity(hover.wrappedValue ? 1 : 0.92))
                                    : AnyShapeStyle(Color.white.opacity(hover.wrappedValue ? 0.1 : 0.055)))
            )
            .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous)
                .stroke(Color.white.opacity(prominent ? 0 : 0.08), lineWidth: 0.8))
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .animation(Theme.quick, value: configuration.isPressed)
            .animation(Theme.quick, value: hover.wrappedValue)
            .onHover { hover.wrappedValue = $0 }
    }
}

/// Plain hover-highlight row/button.
struct HoverRow<Content: View>: View {
    var radius: CGFloat = 9
    var action: () -> Void
    @ViewBuilder var content: () -> Content
    private let hover = State(initialValue: false)

    var body: some View {
        Button(action: action) {
            content()
                .contentShape(Rectangle())
                .background(RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .fill(hover.wrappedValue ? Theme.cardHi : .clear))
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
        .animation(Theme.quick, value: hover.wrappedValue)
    }
}

/// A thin rotating arc.
struct Spinner: View {
    var size: CGFloat = 11
    var color: Color = Theme.accent

    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            Circle().trim(from: 0, to: 0.72)
                .stroke(AngularGradient(colors: [color.opacity(0), color], center: .center),
                        style: StrokeStyle(lineWidth: 1.5, lineCap: .round))
                .rotationEffect(.degrees((t * 380).truncatingRemainder(dividingBy: 360)))
        }
        .frame(width: size, height: size)
    }
}

/// Blinking block caret for the live typing preview.
struct Caret: View {
    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.53)) { tl in
            let on = Int(tl.date.timeIntervalSinceReferenceDate / 0.53) % 2 == 0
            RoundedRectangle(cornerRadius: 1).fill(Theme.text).frame(width: 6, height: 13).opacity(on ? 0.85 : 0.1)
        }
    }
}

/// A status dot that breathes while something is live.
struct PulseDot: View {
    var color: Color
    var live: Bool = false

    var body: some View {
        Circle().fill(color).frame(width: 6, height: 6)
            .overlay {
                if live {
                    TimelineView(.animation(minimumInterval: 1 / 30)) { tl in
                        let p = (tl.date.timeIntervalSinceReferenceDate / 1.4).truncatingRemainder(dividingBy: 1)
                        Circle().stroke(color, lineWidth: 1).scaleEffect(1 + p * 1.6).opacity(0.7 * (1 - p))
                    }
                }
            }
    }
}
