import AppKit
import SwiftUI

/// The stored point is the top center, relative to the usable rectangle of
/// one display. Expanding temporarily shifts the panel without changing it.
struct CompanionPlacement: Codable, Equatable {
    var display: Int
    var x: Double
    var y: Double

    init(display: Int, area: CGRect, top: CGPoint) {
        self.display = display
        x = min(1, max(0, (top.x - area.minX) / max(1, area.width)))
        y = min(1, max(0, (area.maxY - top.y) / max(1, area.height)))
    }

    func frame(in area: CGRect, size: CGSize) -> CGRect {
        let safe = area.insetBy(dx: 8, dy: 8)
        let w = min(size.width, safe.width), h = min(size.height, safe.height)
        let left = (area.minX + area.width * x - w / 2).rounded()
        let bottom = (area.maxY - area.height * y - h).rounded()
        return CGRect(x: max(safe.minX, min(left, safe.maxX - w)),
                      y: max(safe.minY, min(bottom, safe.maxY - h)), width: w, height: h)
    }
}

extension NSScreen {
    static var workingDisplay: NSScreen? {
        let point = NSEvent.mouseLocation
        return screens.first { NSMouseInRect(point, $0.frame, false) } ?? main ?? screens.first
    }

    var companionID: Int { (deviceDescription[.init("NSScreenNumber")] as? NSNumber)?.intValue ?? -1 }

    var companionArea: CGRect {
        let inset = safeAreaInsets
        let safe = CGRect(x: frame.minX + inset.left, y: frame.minY + inset.bottom,
                          width: frame.width - inset.left - inset.right,
                          height: frame.height - inset.top - inset.bottom)
        return visibleFrame.intersection(safe)
    }
}

/// Identical measurements for the AppKit frame and SwiftUI label. Long
/// utterances keep the latest lines visible. Controls never enter the text box.
struct CompanionLayout {
    let width: CGFloat
    let height: CGFloat
    let textWidth: CGFloat
    let lines: Int
    let keepTail: Bool
    static let font = NSFont.systemFont(ofSize: 13, weight: .medium)

    init(title: String, controls: Int, transcript: Bool, available: CGFloat, keepTail: Bool = true) {
        self.keepTail = keepTail
        let availableWidth = min(available, transcript ? 400 : 316)
        let padding = CGFloat(24 + controls * 30)
        let style: [NSAttributedString.Key: Any] = [.font: Self.font]
        let natural = ceil((title as NSString).size(withAttributes: style).width)
        textWidth = min(max(transcript ? min(164, availableWidth - padding) : 60, natural + 8), max(1, availableWidth - padding))
        width = textWidth + padding
        lines = transcript ? 4 : 1
        let textHeight = (title as NSString).boundingRect(
            with: CGSize(width: textWidth, height: 1000),
            options: [.usesLineFragmentOrigin, .usesFontLeading], attributes: style).height
        height = max(40, min(ceil(textHeight) + 20, CGFloat(lines * 18 + 20)))
    }
}

struct FloatingLabel<Actions: View>: View {
    let title: String
    let layout: CompanionLayout
    @ViewBuilder let actions: () -> Actions

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 20, style: .continuous)
        HStack(spacing: 0) {
            Text(title)
                .font(Font(CompanionLayout.font))
                .foregroundStyle(Color(hex: 0xF5F7FD))
                .lineLimit(layout.lines)
                .truncationMode(layout.lines == 1 || !layout.keepTail ? .tail : .head)
                .frame(width: layout.textWidth, alignment: .leading)
                .padding(.leading, 15)
            actions()
        }
        .frame(width: layout.width, height: layout.height, alignment: .leading)
        .background(Color(hex: 0x101114, 0.93), in: shape)
        .background(.ultraThinMaterial, in: shape)
        .overlay(shape.strokeBorder(.white.opacity(0.1), lineWidth: 0.75))
    }
}

struct CompactAction: View {
    let icon: String
    let title: String
    var primary = false
    let perform: () -> Void
    private let hover = State(initialValue: false)

    var body: some View {
        Button(action: perform) {
            Image(systemName: icon)
                .font(.system(size: icon == "stop.fill" ? 10 : 13, weight: .medium))
                .foregroundStyle(primary ? Color(hex: 0x101B38) : .white.opacity(hover.wrappedValue ? 1 : 0.8))
                .frame(width: 26, height: 26)
                .background(primary ? Color(hex: 0xC1DEFF) : .white.opacity(hover.wrappedValue ? 0.12 : 0),
                            in: Circle())
                .frame(width: 30, height: 32)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover.wrappedValue = $0 }
        .accessibilityLabel(title).help(title)
    }
}

/// Concave shoulders meet the menu bar. Padding stays inside the two wings.
struct ShelfShape: Shape {
    let radius: CGFloat

    func path(in r: CGRect) -> Path {
        var p = Path()
        let b = r.maxY, x = r.maxX, t = r.minY
        let a: CGFloat = 9
        let k = radius
        p.move(to: .init(x: r.minX, y: t))
        p.addLine(to: .init(x: x, y: t))
        p.addQuadCurve(to: .init(x: x-a, y: t+a), control: .init(x: x-a, y: t))
        p.addLine(to: .init(x: x-a, y: b-k))
        p.addQuadCurve(to: .init(x: x-a-k, y: b), control: .init(x: x-a, y: b))
        p.addLine(to: .init(x: a+k, y: b))
        p.addQuadCurve(to: .init(x: a, y: b-k), control: .init(x: a, y: b))
        p.addLine(to: .init(x: a, y: t+a))
        p.addQuadCurve(to: .init(x: r.minX, y: t), control: .init(x: a, y: t))
        return p
    }
}

struct ShelfTab: View {
    let count: Int
    let parked: Int
    let waiting: Int
    let microphone: Bool
    var talk: () -> Void = {}
    var speaking = false
    var gap: CGFloat = 0
    var expanded = false
    var working = false
    let toggle: () -> Void
    private let hover = State(initialValue: false)

    var body: some View {
        HStack(spacing: 0) {
            Button(action: talk) {
                HStack(spacing: 5) {
                    if speaking {
                        Image(systemName: "waveform").foregroundStyle(Color(hex: 0xA9C7FF))
                            .frame(width: 32)
                    } else {
                        Astra(active: hover.wrappedValue).frame(width: 32, height: 18)
                    }
                    if microphone {
                        Image(systemName: "mic.fill").font(.system(size: 10))
                            .foregroundStyle(Color(hex: 0xB6D8FF))
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle())
            }
            .onHover { hover.wrappedValue = $0 }
            .accessibilityLabel(speaking ? "Finish speaking" : "Speak")
            .help(speaking ? "Finish speaking" : "Talk to Infinite")
            if gap > 0 {
                Color.clear.frame(width: gap).accessibilityHidden(true)
            } else {
                Rectangle().fill(.white.opacity(0.18)).frame(width: 1, height: 13)
            }
            Button(action: toggle) {
                HStack(spacing: 4) {
                    Image(systemName: parked > 0 ? "rectangle.stack.fill" : "rectangle.stack")
                        .foregroundStyle(parked > 0 ? Color(hex: 0xB6D8FF) : .white)
                    if parked > 0 || count > 1 {
                        let number = parked > 0 ? parked : count
                        Text(number > 99 ? "99+" : String(number)).monospacedDigit().lineLimit(1)
                            .minimumScaleFactor(0.85)
                    }
                    if waiting > 0 || working {
                        Circle().fill(waiting > 0 ? Theme.warn : Color(hex: 0xA9C7FF)).frame(width: 5, height: 5)
                    }
                    Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold))
                        .rotationEffect(.degrees(expanded ? 180 : 0))
                        .foregroundStyle(Theme.dim)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity).contentShape(Rectangle())
            }
            .help(expanded ? "Close Infinites" : "Infinites · Minimize or restore windows")
            .accessibilityLabel("\(count) Infinites, \(parked) tucked, \(waiting) waiting. Microphone \(microphone ? "on" : "off")")
        }
        .padding(.bottom, 1).padding(.horizontal, 16)
        .font(.system(size: 11, weight: .medium))
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(gap > 0 ? Color.black : Color(hex: 0x0D0E11),
                    in: ShelfShape(radius: expanded ? 0 : 12))
        .buttonStyle(.plain)
    }
}

struct ShelfButtonStyle: ButtonStyle {
    private let hover = State(initialValue: false)

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(.white.opacity(configuration.isPressed ? 0.17 : hover.wrappedValue ? 0.08 : 0),
                        in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .onHover { hover.wrappedValue = $0 }
    }
}

enum DisplayLayout {
    static func shelf(in area: CGRect, requested: CGSize, scale: CGFloat) -> CGRect {
        let width = min(requested.width, area.width - 16)
        let height = min(requested.height, area.height - 16)
        let left = ((area.midX - width / 2) * scale).rounded() / scale
        return CGRect(x: left, y: area.maxY - height, width: width, height: height)
    }

    static func window(in area: CGRect, requested: CGSize, center: CGFloat, top: CGFloat) -> CGRect {
        let safe = area.insetBy(dx: 12, dy: 12)
        let width = min(requested.width, safe.width), height = min(requested.height, safe.height)
        return CGRect(x: min(safe.maxX - width, max(safe.minX, (center - width / 2).rounded())),
                      y: min(safe.maxY - height, max(safe.minY, (top - height).rounded())),
                      width: width, height: height)
    }
}
