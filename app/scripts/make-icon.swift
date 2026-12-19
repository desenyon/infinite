// Renders the app icon: a dark squircle with a spectrum infinity loop. Usage: swift make-icon.swift out.png
import AppKit

let size: CGFloat = 1024
let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon.png"
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size), bitsPerSample: 8,
                           samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext
let cs = CGColorSpaceCreateDeviceRGB()
func rgb(_ h: UInt32, _ a: CGFloat = 1) -> CGColor {
    CGColor(red: CGFloat((h >> 16) & 255) / 255, green: CGFloat((h >> 8) & 255) / 255, blue: CGFloat(h & 255) / 255, alpha: a)
}

// Squircle body (Big Sur grid: 824pt body inside 1024 canvas).
let inset: CGFloat = 100
let body = CGRect(x: inset, y: inset, width: size - 2 * inset, height: size - 2 * inset)
let shape = CGPath(roundedRect: body, cornerWidth: 185, cornerHeight: 185, transform: nil)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 36, color: rgb(0x000000, 0.45))
ctx.addPath(shape); ctx.setFillColor(rgb(0x0B0D14)); ctx.fillPath()
ctx.restoreGState()
ctx.saveGState()
ctx.addPath(shape); ctx.clip()
let bg = CGGradient(colorsSpace: cs, colors: [rgb(0x1A1F35), rgb(0x0A0C13)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(bg, start: CGPoint(x: 0, y: size - inset), end: CGPoint(x: 0, y: inset), options: [])
let glow = CGGradient(colorsSpace: cs, colors: [rgb(0x8B9DFF, 0.30), rgb(0x8B9DFF, 0)] as CFArray, locations: [0, 1])!
ctx.drawRadialGradient(glow, startCenter: CGPoint(x: size / 2, y: size / 2), startRadius: 0,
                       endCenter: CGPoint(x: size / 2, y: size / 2), endRadius: 420, options: [])

// Lemniscate of Bernoulli.
let path = CGMutablePath()
let a: CGFloat = 300, cx = size / 2, cy = size / 2
for i in 0...720 {
    let t = CGFloat(i) / 720 * 2 * .pi
    let d = 1 + sin(t) * sin(t)
    let p = CGPoint(x: cx + a * cos(t) / d, y: cy + a * sin(t) * cos(t) / d * 1.05)
    i == 0 ? path.move(to: p) : path.addLine(to: p)
}
path.closeSubpath()
let stroke = path.copy(strokingWithWidth: 74, lineCap: .round, lineJoin: .round, miterLimit: 10)

// Soft bloom under the loop.
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: 60, color: rgb(0x2DD4BF, 0.55))
ctx.addPath(stroke); ctx.setFillColor(rgb(0x8B9DFF, 0.9)); ctx.fillPath()
ctx.restoreGState()

// Spectrum fill along x.
ctx.saveGState()
ctx.addPath(stroke); ctx.clip()
let spec = CGGradient(colorsSpace: cs, colors: [rgb(0x8B9DFF), rgb(0x2DD4BF), rgb(0xA78BFA), rgb(0x8B9DFF)] as CFArray,
                      locations: [0, 0.38, 0.72, 1])!
ctx.drawLinearGradient(spec, start: CGPoint(x: cx - a, y: cy + 120), end: CGPoint(x: cx + a, y: cy - 120), options: [])
let sheen = CGGradient(colorsSpace: cs, colors: [rgb(0xFFFFFF, 0.45), rgb(0xFFFFFF, 0)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(sheen, start: CGPoint(x: 0, y: cy + 160), end: CGPoint(x: 0, y: cy), options: [])
ctx.restoreGState()

// Hairline rim.
ctx.addPath(shape); ctx.setStrokeColor(rgb(0xFFFFFF, 0.10)); ctx.setLineWidth(3); ctx.strokePath()
ctx.restoreGState()

NSGraphicsContext.current = nil
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
