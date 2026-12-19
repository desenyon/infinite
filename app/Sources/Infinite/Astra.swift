import SwiftUI

/// Unwrap the loop once into arc length and signed transverse distance.
/// Two depth layers let the current travel under the bridge without a cut.
enum AstraRibbon {
    private struct Pixel {
        var index: Int
        var distance: Float
        var arc: Float
        var light: Float
    }

    private struct Field {
        let width: Int
        let height: Int
        let scale: Float
        var pixels = [Pixel]()

        init(scale: Int) {
            self.scale = Float(scale)
            width = 88 * scale
            height = 48 * scale
            let count = 512
            var points = [CGPoint]()
            var lengths = [0.0]
            for i in 0...count {
                let t = Double.pi * (0.5 + 2 * Double(i) / Double(count))
                let s = sin(t)
                let point = CGPoint(x: 44 + 35.5 * s * (0.85 + 0.15 * s * s), y: 24 + 15.4 * sin(2 * t))
                if let prev = points.last {
                    lengths.append(lengths.last! + hypot(point.x - prev.x, point.y - prev.y))
                }
                points.append(point)
            }
            let total = lengths[count]
            for half in 0...1 {
                var samples = [Int: Pixel]()
                for i in (half * count / 2)..<((half + 1) * count / 2) {
                    let p = points[i], q = points[i + 1]
                    let length = lengths[i + 1] - lengths[i]
                    let u = (q.x - p.x) / length, v = (q.y - p.y) / length
                    let cx = Int(p.x * Double(scale)), cy = Int(p.y * Double(scale))
                    let r = 7 * scale
                    for y in (cy - r)...(cy + r) {
                        for x in (cx - r)...(cx + r) {
                            let dx = (Double(x) + 0.5) / Double(scale) - p.x
                            let dy = (Double(y) + 0.5) / Double(scale) - p.y
                            let along = dx * u + dy * v
                            guard along > -0.25 && along <= length + 0.25 else { continue }
                            let d = dy * u - dx * v
                            guard abs(d) <= 6.8 else { continue }
                            // Split on the two outermost tangents, away from the crossing.
                            if abs(dx + p.x - 44) > 27 && (((y < height / 2) == (x >= width / 2)) != (half == 0)) { continue }
                            let key = y * width + x
                            if let previous = samples[key], abs(previous.distance) < abs(Float(d)) { continue }
                            let arc = Float((lengths[i] + along) / total)
                            let shadow = half == 0 ? min(1, abs(arc - 0.25) * 13) : 1
                            samples[key] = Pixel(index: key, distance: Float(d), arc: arc,
                                                 light: 0.36 + 0.64 * shadow)
                        }
                    }
                }
                pixels.append(contentsOf: samples.values.sorted { $0.index < $1.index })
            }
        }
    }

    private static let full = Field(scale: 2)
    private static let small = Field(scale: 1)
    private static let space = CGColorSpace(name: CGColorSpace.sRGB)!

    @inline(__always) private static func clamp(_ v: Float) -> Float { min(1, max(0, v)) }
    @inline(__always) private static func ridge(_ d: Float) -> Float { 1 / (1 + d * d) }

    /// The waves all complete integer turns per cycle. A narrow caustic runs
    /// ahead of the wider body of light, with a quieter counterflow inside.
    private static func frame(_ field: Field, phase: Float, level: Float) -> CGImage {
        let stride = field.width * 4
        var data = Data(count: stride * field.height)
        let tau = Float.pi * 2
        let radius: Float = (field.width < 100 ? 5.25 : 4.8) + 0.85 * level
        data.withUnsafeMutableBytes { raw in
            let bytes = raw.bindMemory(to: UInt8.self)
            for p in field.pixels {
                let t = (p.arc - phase) * tau
                let a = sin(2 * t + 0.64 * sin(3 * t))
                let b = sin(3 * t + phase * tau + a * 0.8)
                let d = p.distance / (radius + 0.32 * b)
                let alpha = clamp((1 - abs(d)) * radius * field.scale + 0.5)
                if alpha == 0 { continue }
                let wake = ridge(3.8 * sin(t * 0.5))
                let fold = d - 0.49 * a - 0.17 * b
                let stream = ridge(2.1 * fold)
                let silk = ridge(12 * (fold + 0.18 * b))
                let crest = ridge(18 * (d + 0.5 * b + 0.12 * a))
                let rim = ridge(17 * (abs(d) - 0.86))
                let indigo = clamp(0.5 + 0.5 * sin(t + d * 2.8 + b))
                let glint = 0.5 * silk + 0.29 * crest + 0.38 * rim + wake * (0.31 + 0.58 * stream)
                let red = 0.045 + 0.23 * indigo + glint
                let green = 0.14 + 0.49 * stream + 0.21 * (1 - indigo) + glint
                let blue = 0.76 + 0.24 * stream + 0.42 * glint
                let i = p.index * 4
                let mix = (1 - alpha)
                let gain = alpha * 255 * p.light
                bytes[i] = UInt8(min(255, clamp(red) * gain + Float(bytes[i]) * mix))
                bytes[i + 1] = UInt8(min(255, clamp(green) * gain + Float(bytes[i + 1]) * mix))
                bytes[i + 2] = UInt8(min(255, clamp(blue) * gain + Float(bytes[i + 2]) * mix))
                bytes[i + 3] = UInt8(min(255, 255 * alpha + Float(bytes[i + 3]) * mix))
            }
        }
        return CGImage(width: field.width, height: field.height, bitsPerComponent: 8, bitsPerPixel: 32,
                       bytesPerRow: stride, space: space,
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                       provider: CGDataProvider(data: data as CFData)!, decode: nil,
                       shouldInterpolate: true, intent: .defaultIntent)!
    }

    private static let idle = frame(small, phase: 0.16, level: 0)

    static func draw(in ctx: CGContext, size: CGSize, phase: Double, level: Double) {
        let scale = min(size.width / 88, size.height / 48)
        guard scale > 0 else { return }
        let tiny = size.width < 48
        let image = tiny && phase == 0.16 && level == 0 ? idle :
            frame(tiny ? small : full, phase: Float(phase), level: clamp(Float(level)))
        ctx.saveGState()
        ctx.translateBy(x: size.width / 2, y: size.height / 2)
        ctx.scaleBy(x: scale, y: -scale)
        ctx.interpolationQuality = .high
        ctx.draw(image, in: CGRect(x: -44, y: -24, width: 88, height: 48))
        ctx.restoreGState()
    }
}

struct Astra: View {
    var active = false
    var level = 0.0
    var still: Double?
    @Environment(\.accessibilityReduceMotion) private var reduce
    private let start = State(initialValue: Date.now)

    var body: some View {
        let moving = active && !reduce && still == nil
        TimelineView(.animation(minimumInterval: 1 / 60, paused: !moving)) { tick in
            let seconds = max(0, tick.date.timeIntervalSince(start.wrappedValue))
            let phase = still ?? (moving ? (0.16 + seconds / 2.4).truncatingRemainder(dividingBy: 1) : 0.16)
            Canvas { ctx, size in
                ctx.withCGContext { cg in
                    AstraRibbon.draw(in: cg, size: size, phase: phase, level: reduce ? 0 : level)
                }
            }
        }
        .onChange(of: moving) { if moving { start.wrappedValue = .now } }
        .accessibilityHidden(true)
    }
}
