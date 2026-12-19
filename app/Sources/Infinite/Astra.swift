import SwiftUI

/// A continuous glass loop. Cache its centerline and normals once. Light
/// travels around the arc while both the silhouette and the crossing stay put.
enum AstraRibbon {
    private struct Sample {
        let center: CGPoint
        let nx: Double
        let ny: Double
        let distance: Double

        func point(_ width: Double) -> CGPoint {
            CGPoint(x: center.x + nx * width, y: center.y + ny * width)
        }
    }

    private static let halves: [[Sample]] = {
        let n = 96
        var path = [Sample]()
        var length = 0.0
        for i in 0...(2 * n) {
            let t = .pi * (Double(i) / Double(n) + 0.5)
            let s = sin(t), c = cos(t)
            let p = CGPoint(x: 36 * s * (0.82 + 0.18 * s * s), y: 15.6 * sin(2 * t))
            let dx = 36 * c * (0.82 + 0.54 * s * s)
            let dy = 31.2 * cos(2 * t)
            let d = hypot(dx, dy)
            if let last = path.last?.center { length += hypot(p.x - last.x, p.y - last.y) }
            path.append(Sample(center: p, nx: -dy / d, ny: dx / d, distance: length))
        }
        let points = path.map { Sample(center: $0.center, nx: $0.nx, ny: $0.ny, distance: $0.distance / length) }
        return [Array(points[...n]), Array(points[n...])]
    }()

    private static let colors = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB),
        colors: [
            CGColor(red: 0.18, green: 0.82, blue: 1, alpha: 1),
            CGColor(red: 0.15, green: 0.37, blue: 0.95, alpha: 1),
            CGColor(red: 0.36, green: 0.25, blue: 0.9, alpha: 1),
            CGColor(red: 0.12, green: 0.72, blue: 1, alpha: 1)
        ] as CFArray, locations: [0, 0.4, 0.65, 1])!

    static func draw(in ctx: CGContext, size: CGSize, phase: Double, level: Double) {
        let scale = min(size.width / 88, size.height / 48)
        guard scale > 0 else { return }
        let tiny = size.width < 48
        let radius = tiny ? 4.65 : 3.9 + min(1, max(0, level)) * 0.9
        ctx.saveGState()
        ctx.translateBy(x: size.width / 2, y: size.height / 2)
        ctx.scaleBy(x: scale, y: scale)
        ctx.setLineJoin(.round)
        ctx.setLineCap(.butt)
        for (index, path) in halves.enumerated() {
            let center = path.map(\.center)
            func stroke(_ points: [CGPoint], _ width: Double, _ color: CGColor) {
                ctx.setLineWidth(width)
                ctx.setStrokeColor(color)
                ctx.addLines(between: points)
                ctx.strokePath()
            }
            if index == 1 {
                stroke(Array(center[34...62]), 2 * radius + 3, CGColor(gray: 0.03, alpha: 0.84))
            }
            stroke(center, 2 * radius + 1.1, CGColor(red: 0.68, green: 0.9, blue: 1, alpha: 0.94))
            ctx.saveGState()
            ctx.setLineWidth(2 * radius)
            ctx.addLines(between: center)
            ctx.replacePathWithStrokedPath()
            ctx.clip()
            ctx.drawLinearGradient(colors, start: CGPoint(x: -38, y: -14), end: CGPoint(x: 38, y: 14),
                                   options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
            // Strands travel at different harmonics, confined to the band.
            let angle = path.map { ($0.distance - phase) * (.pi * 2) }
            func strand(_ frequency: Double, _ offset: Double, _ thickness: Double, _ color: CGColor) {
                let points = path.indices.map { i in
                    let t = angle[i]
                    let wave = 0.62 * sin(t * frequency + offset) + 0.23 * cos(3 * t - offset)
                    return path[i].point(radius * wave)
                }
                stroke(points, radius * thickness, color)
            }
            strand(2, 0.2, 1.08, CGColor(red: 0.27, green: 0.94, blue: 1, alpha: 0.66))
            strand(2, 2.8, 0.76, CGColor(red: 0.56, green: 0.65, blue: 1, alpha: 0.79))
            if !tiny {
                strand(4, 1.4, 0.22, CGColor(gray: 1, alpha: 0.7))
                strand(2, -0.4, 0.3, CGColor(gray: 1, alpha: 0.88))
            }
            // A tapered glint passes over and under itself once per orbit.
            var top = [CGPoint](), bottom = [CGPoint]()
            for i in path.indices {
                let width = radius * pow(max(0, cos(angle[i])), 7)
                let shift = 0.28 * radius * sin(angle[i] * 5)
                top.append(path[i].point(shift + width))
                bottom.append(path[i].point(shift - width))
            }
            ctx.addLines(between: top + bottom.reversed())
            ctx.setFillColor(gray: 1, alpha: 0.94)
            ctx.fillPath()
            ctx.restoreGState()
        }
        ctx.restoreGState()
    }
}

struct Astra: View {
    var active = false
    var level = 0.0
    var still: Double?
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        let moving = active && !reduce && still == nil
        TimelineView(.animation(minimumInterval: 1 / 60, paused: !moving)) { tick in
            let phase = still ?? (moving ? (tick.date.timeIntervalSinceReferenceDate / 2.4)
                .truncatingRemainder(dividingBy: 1) : 0.16)
            Canvas { ctx, size in
                ctx.withCGContext { cg in
                    AstraRibbon.draw(in: cg, size: size, phase: phase, level: reduce ? 0 : level)
                }
            }
        }
        .accessibilityHidden(true)
    }
}
