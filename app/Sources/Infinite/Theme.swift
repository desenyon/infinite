import SwiftUI

extension Color {
    init(hex: UInt32, _ alpha: Double = 1) {
        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255, opacity: alpha)
    }
}

enum Theme {
    static let accent = Color(hex: 0x8B9DFF)
    static let cached = Color(hex: 0x2DD4BF)
    static let write = Color(hex: 0xA78BFA)
    static let output = Color(hex: 0xF5A524)
    static let ok = Color(hex: 0x3DD68C)
    static let err = Color(hex: 0xFF6B6B)
    static let warn = Color(hex: 0xF5A524)

    static let text = Color.white.opacity(0.93)
    static let dim = Color.white.opacity(0.58)
    static let faint = Color.white.opacity(0.34)
    static let hair = Color.white.opacity(0.08)
    static let card = Color.white.opacity(0.045)
    static let cardHi = Color.white.opacity(0.075)


    static func mono(_ size: CGFloat = 12, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }
    static let spring = Animation.spring(response: 0.32, dampingFraction: 0.86)
    static let quick = Animation.easeOut(duration: 0.16)
}

enum Layout {
    static let width: CGFloat = 720
    static let maxBody: CGFloat = 470
    static let radius: CGFloat = 22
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

    /// "claude-sonnet-5-5" → "sonnet 5.5", "gpt-5.2-mini" stays, "org/model" → "model".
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

/// The signature mark: a lemniscate. Idle it is a quiet outline; working, a bright segment runs the
/// loop; listening, the line swells with the voice. One stroke, no blur, no gradient soup.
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
                let w = max(1.6, sz.width * 0.075) * (1 + min(level, 1) * 0.9)
                ctx.stroke(loop, with: .color(active ? color.opacity(0.28) : Theme.dim.opacity(0.9)),
                           style: StrokeStyle(lineWidth: w, lineCap: .round, lineJoin: .round))
                guard active else { return }
                let head = (t * 0.55).truncatingRemainder(dividingBy: 1)
                let len = 0.32
                for (a, b) in Self.segments(head, len) {
                    ctx.stroke(loop.trimmedPath(from: a, to: b), with: .color(color),
                               style: StrokeStyle(lineWidth: w, lineCap: .round, lineJoin: .round))
                }
            }
        }
        .frame(width: size, height: size)
        .accessibilityLabel(active ? "Working" : "Infinite")
    }

    /// Trim ranges for a segment that may wrap past the end of the closed path.
    static func segments(_ head: Double, _ len: Double) -> [(Double, Double)] {
        let a = head - len
        return a >= 0 ? [(a, head)] : [(0, head), (1 + a, 1)]
    }

    static func loop(in r: CGRect) -> Path {
        var p = Path()
        let n = 96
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

/// A ring that fills to `value` (0…1).
struct Ring: View {
    var value: Double
    var color: Color
    var size: CGFloat = 14
    var line: CGFloat = 2.4

    var body: some View {
        ZStack {
            Circle().stroke(Color.white.opacity(0.12), lineWidth: line)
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

struct Chip: View {
    var text: String
    var color: Color = Theme.dim
    var icon: String? = nil

    var body: some View {
        HStack(spacing: 4) {
            if let icon { Image(systemName: icon).font(.system(size: 9, weight: .bold)) }
            Text(text).font(.system(size: 10.5, weight: .semibold)).monospacedDigit()
        }
        .foregroundStyle(color)
        .padding(.horizontal, 7).padding(.vertical, 2.5)
        .background(Capsule().fill(color.opacity(0.13)))
    }
}

struct Keycap: View {
    var text: String
    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .semibold, design: .rounded))
            .foregroundStyle(Theme.faint)
            .padding(.horizontal, 5).padding(.vertical, 1.5)
            .background(RoundedRectangle(cornerRadius: 4).stroke(Theme.faint.opacity(0.6), lineWidth: 0.8))
    }
}

/// Buttons that read well on dark glass, with a hover lift.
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
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(prominent ? Color.black.opacity(0.85) : tint)
            .padding(.horizontal, 11).padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(prominent ? AnyShapeStyle(tint) : AnyShapeStyle(tint.opacity(hover.wrappedValue ? 0.18 : 0.11)))
            )
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(tint.opacity(prominent ? 0 : 0.18), lineWidth: 0.8))
            .brightness(prominent && hover.wrappedValue ? 0.06 : 0)
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .animation(Theme.quick, value: configuration.isPressed)
            .animation(Theme.quick, value: hover.wrappedValue)
            .onHover { hover.wrappedValue = $0 }
    }
}

/// Plain hover-highlight row/button.
struct HoverRow<Content: View>: View {
    var radius: CGFloat = 10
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

/// A rotating arc spinner that matches the palette (ProgressView is gray on glass).
struct Spinner: View {
    var size: CGFloat = 11
    var color: Color = Theme.accent

    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            Circle().trim(from: 0, to: 0.7)
                .stroke(AngularGradient(colors: [color.opacity(0), color], center: .center),
                        style: StrokeStyle(lineWidth: 1.8, lineCap: .round))
                .rotationEffect(.degrees((t * 360).truncatingRemainder(dividingBy: 360)))
        }
        .frame(width: size, height: size)
    }
}

/// Blinking caret for the live typing preview.
struct Caret: View {
    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.53)) { tl in
            let on = Int(tl.date.timeIntervalSinceReferenceDate / 0.53) % 2 == 0
            RoundedRectangle(cornerRadius: 1).fill(Theme.accent).frame(width: 6, height: 13).opacity(on ? 0.9 : 0.15)
        }
    }
}
