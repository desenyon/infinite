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
    static let font = NSFont.systemFont(ofSize: 13, weight: .medium)

    init(title: String, controls: Int, transcript: Bool, available: CGFloat) {
        let availableWidth = min(available, transcript ? 376 : 292)
        let padding = CGFloat(24 + controls * 30)
        let style: [NSAttributedString.Key: Any] = [.font: Self.font]
        let natural = ceil((title as NSString).size(withAttributes: style).width)
        textWidth = min(max(60, natural + 6), max(1, availableWidth - padding))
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
                .truncationMode(layout.lines == 1 ? .tail : .head)
                .frame(width: layout.textWidth, alignment: .leading)
                .padding(.leading, 15)
            actions()
        }
        .frame(width: layout.width, height: layout.height, alignment: .leading)
        .background(Color(hex: 0x14161F, 0.88), in: shape)
        .background(.ultraThinMaterial, in: shape)
        .overlay(shape.strokeBorder(.white.opacity(0.16), lineWidth: 0.7))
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
                .background(primary ? Color(hex: 0xB6D8FF) : .white.opacity(hover.wrappedValue ? 0.12 : 0),
                            in: Circle())
                .frame(width: 30, height: 32)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover.wrappedValue = $0 }
        .accessibilityLabel(title).help(title)
    }
}

/// A single unobtrusive handle at the edge of the usable display.
struct ShelfTab: View {
    let count: Int
    let parked: Int
    let waiting: Int
    let microphone: Bool
    let toggle: () -> Void
    private let hover = State(initialValue: false)

    var body: some View {
        Button(action: toggle) {
            HStack(spacing: 7) {
                Image(systemName: parked > 0 ? "rectangle.stack.fill" : "rectangle.stack")
                    .foregroundStyle(parked > 0 ? Color(hex: 0xB6D8FF) : .white)
                Text(parked > 0 ? "\(parked) tucked" : count > 1 ? "\(count) Infinites" : "Windows")
                    .monospacedDigit().lineLimit(1)
                if waiting > 0 {
                    Circle().fill(Theme.warn).frame(width: 6, height: 6)
                }
                if microphone {
                    Image(systemName: "mic.fill").font(.system(size: 10)).foregroundStyle(Color(hex: 0xB6D8FF))
                }
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .semibold)).foregroundStyle(Theme.dim)
            }
            .padding(.bottom, 2)
            .font(.system(size: 11.5, weight: .medium)).foregroundStyle(.white)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(hover.wrappedValue ? Color(hex: 0x191A20) : .black,
                        in: UnevenRoundedRectangle(bottomLeadingRadius: 14, bottomTrailingRadius: 14))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
        .help("Infinites · Minimize apps or windows and pull them back out")
        .accessibilityLabel("\(count) Infinites, \(parked) tucked away, \(waiting) waiting. Microphone \(microphone ? "on" : "off")")
    }
}
