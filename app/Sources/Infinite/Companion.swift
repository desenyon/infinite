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

/// Translucent lobes refract light around the same infinity path as the composer.
struct InfiniteOrb: View {
    var active: Bool
    var level: Double = 0
    var still: Double?
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        let moving = active && !reduce && still == nil
        TimelineView(.animation(minimumInterval: 1 / 60, paused: !moving)) { tick in
            let phase = still ?? (moving ? (tick.date.timeIntervalSinceReferenceDate / 3.2)
                .truncatingRemainder(dividingBy: 1) : 0.12)
            let power = reduce ? 0 : level
            Canvas { context, size in
                let center = CGPoint(x: size.width / 2, y: size.height / 2)
                let radius = size.width * (0.395 + power * 0.04)
                for layer in 0..<3 {
                    let f = Double(layer)
                    var path = Path()
                    for i in 0...144 {
                        let a = 2 * Double.pi * Double(i) / 144
                        let angle = phase * 2 * .pi
                        let ripple = sin(5 * a + angle + f * 1.24) * (0.061 + power * 0.03)
                            + cos(3 * a - 2 * angle + f) * 0.044
                        let r = radius * (1 - 0.05 * f + ripple)
                        let p = CGPoint(x: center.x + cos(a) * r, y: center.y + sin(a) * r)
                        if i == 0 { path.move(to: p) } else { path.addLine(to: p) }
                    }
                    path.closeSubpath()
                    let colors = [Color(hex: 0xBBF4FF), Color(hex: 0x53C4FF), Color(hex: 0x1463DA),
                                  Color(hex: 0x3065EC), Color(hex: 0xA7F2FF)]
                    let light = CGPoint(x: center.x - radius * 0.28, y: center.y - radius * 0.38)
                    context.opacity = layer == 0 ? 0.96 : 0.52
                    context.fill(path, with: .radialGradient(Gradient(colors: colors), center: light,
                                                              startRadius: 0, endRadius: radius * 1.43))
                    context.stroke(path, with: .color(.white.opacity(0.50)), lineWidth: 0.65)
                }
                context.opacity = 1
                context.translateBy(x: center.x - 20, y: center.y - 12)
                context.withCGContext { cg in
                    cg.setShadow(offset: .zero, blur: 3, color: CGColor(red: 0, green: 0.1, blue: 0.48, alpha: 1))
                    AstraRibbon.draw(in: cg, size: CGSize(width: 40, height: 24), phase: phase, level: power)
                }
            }
        }
        .frame(width: 60, height: 60)
        .accessibilityHidden(true)
    }
}

struct FloatingLabel<Actions: View>: View {
    let title: String
    var lines = 1
    @ViewBuilder let actions: () -> Actions

    var body: some View {
        HStack(spacing: 6) {
            Text(title).font(.system(size: 12, weight: .medium))
                .lineLimit(lines).truncationMode(lines == 1 ? .tail : .head)
                .multilineTextAlignment(.leading)
                .padding(.leading, 8)
            actions()
        }
        .padding(.horizontal, 5).padding(.vertical, 4)
        .frame(minHeight: 30)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .background(Color(hex: 0x201E38, 0.64), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous)
            .strokeBorder(.white.opacity(0.24), lineWidth: 0.7))
    }
}

struct OrbControl: View {
    let icon: String
    let title: String
    let perform: () -> Void

    var body: some View {
        Button(action: perform) {
            Image(systemName: icon).font(.system(size: 10, weight: .bold))
                .foregroundStyle(Color(hex: 0x242433))
                .frame(width: 21, height: 21).background(.white.opacity(0.96), in: Circle())
                .contentShape(Circle())
        }.accessibilityLabel(title).help(title)
    }
}
