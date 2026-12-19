import SwiftUI

/// A single continuous figure eight. Project a twisting bundle of filaments
/// along its normal, painting the rear crossing first so the braid reads in depth.
enum AstraRibbon {
    static func draw(in ctx: CGContext, size: CGSize, phase: Double, level: Double) {
        let width = size.width
        let small = width < 80
        let energy = max(0, min(1, level))
        let amplitude = min(width / 2.35, size.height / 1.14)
        let height = amplitude * (0.369 + 0.042 * energy)
        let twist = phase * .pi * 2
        let breadth = amplitude * (small ? 0.018 : 0.082 + 0.046 * energy)
        let n = small ? 44 : 128
        let count = small ? 1 : 17
        ctx.saveGState()
        ctx.translateBy(x: width / 2, y: size.height / 2)
        ctx.setLineCap(.butt)
        ctx.setLineJoin(.round)

        // The endpoints share tangent and normal so neither lobe has a seam.
        for half in [1, 0] {
            var samples: [(CGPoint, Double, Double, Double, Double)] = []
            samples.reserveCapacity(n + 1)
            for i in 0...n {
                let a = (Double(half) - 0.5 + Double(i) / Double(n)) * .pi
                let s = sin(a), c = cos(a)
                let x = amplitude * s * (0.82 + 0.18 * s * s)
                let y = height * sin(2 * a)
                let dx = amplitude * c * (0.82 + 0.54 * s * s)
                let dy = height * 2 * cos(2 * a)
                let d = hypot(dx, dy)
                let angle = 3 * a - twist + 0.6 * sin(2 * a + twist)
                let radius = breadth * (0.68 + 0.32 * cos(4 * a + twist))
                samples.append((CGPoint(x: x, y: y), -dy / d, dx / d, angle, radius))
            }
            func stroke(_ points: [CGPoint], _ w: Double, _ r: Double, _ g: Double, _ b: Double, _ alpha: Double) {
                ctx.setStrokeColor(red: r, green: g, blue: b, alpha: alpha)
                ctx.setLineWidth(w)
                ctx.addLines(between: points)
                ctx.strokePath()
            }
            let path = samples.map { $0.0 }
            if half == 0 {
                stroke(Array(path[(n * 3 / 8)...(n * 5 / 8)]), small ? 3.3 : breadth * 1.65, 0, 0, 0, 0.86)
            }
            ctx.setBlendMode(.plusLighter)
            if !small {
                for i in 1...10 {
                    stroke(path, breadth * Double(i) * 0.39, 0.18, 0.42, 1, 0.088 / Double(i))
                }
            }
            for j in 0..<count {
                let u = count == 1 ? 0 : Double(j) / Double(count - 1) * 2 - 1
                let points = samples.map { p, nx, ny, angle, radius in
                    let offset = radius * (u * cos(angle + u * 0.7) + 0.34 * sin(angle * 2 + u * 3))
                    return CGPoint(x: p.x + nx * offset, y: p.y + ny * offset)
                }
                let outer = abs(u)
                if small {
                    stroke(path, max(1.6, width * 0.078), 0.75, 0.86, 1, 0.86)
                    for i in 0..<n {
                        let a = Double(i) / Double(n) + Double(half)
                        let light = pow((1 + cos((a - 2 * phase) * .pi)) / 2, 8)
                        if light > 0.05 {
                            stroke([path[i], path[i + 1]], width * 0.102, 0.6, 0.9, 1, light)
                        }
                    }
                } else {
                    stroke(points, 0.54 + (1 - outer) * 0.66,
                           0.38 + u * 0.23, 0.72 - u * 0.19, 1, 0.18 + 0.20 * (1 - outer))
                }
            }
            if !small {
                // A pair of traveling glints. Their falloff is continuous through both joins.
                for i in 0..<n {
                    let p = Double(i) / Double(n) + Double(half)
                    let light = pow((1 + cos((p - 2 * phase) * 2 * .pi)) / 2, 14)
                    guard light > 0.01 else { continue }
                    stroke([path[i], path[i + 1]], 1.2 + 1.4 * light, 0.74, 0.94, 1, light * 0.64)
                }
                for i in 0..<42 {
                    let u = Double(i)
                    let t = (u * 0.61803399 + phase).truncatingRemainder(dividingBy: 1)
                    let a = (Double(half) - 0.5 + t) * .pi
                    let s = sin(a)
                    let spread = breadth * (0.9 + sin(u * 43) * 0.74)
                    let x = amplitude * s * (0.82 + 0.18 * s * s) + spread * cos(u * 17 + twist)
                    let y = height * sin(2 * a) + spread * sin(u * 29 + twist)
                    let opacity = pow(sin(.pi * t), 2) * (0.5 + 0.45 * cos(u * 9 - twist))
                    let r = 0.34 + 0.51 * opacity
                    ctx.setFillColor(red: 0.63, green: 0.86, blue: 1, alpha: opacity)
                    ctx.fillEllipse(in: CGRect(x: x - r, y: y - r, width: 2 * r, height: 2 * r))
                }
            }
            ctx.setBlendMode(.normal)
        }
        ctx.restoreGState()
    }
}

struct Astra: View {
    var active = false
    var level = 0.0
    var still: Double? = nil
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        let moving = active && !reduce && still == nil
        TimelineView(.animation(minimumInterval: 1 / 60, paused: !moving)) { tick in
            let time = tick.date.timeIntervalSinceReferenceDate
            let phase = still ?? (moving ? (time / 3.2).truncatingRemainder(dividingBy: 1) : 0.16)
            Canvas { ctx, size in
                ctx.withCGContext { cg in
                    AstraRibbon.draw(in: cg, size: size, phase: phase, level: reduce ? 0 : level)
                }
            }
        }
        .accessibilityHidden(true)
    }
}
