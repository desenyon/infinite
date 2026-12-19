// Renders the app icon: a black squircle with a white infinity loop. Usage: swift make-icon.swift out.png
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
ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 36, color: rgb(0x000000, 0.5))
ctx.addPath(shape); ctx.setFillColor(rgb(0x000000)); ctx.fillPath()
ctx.restoreGState()
ctx.saveGState()
ctx.addPath(shape); ctx.clip()
// Near-black with the faintest lift toward the top, like a lit glass edge.
let bg = CGGradient(colorsSpace: cs, colors: [rgb(0x161616), rgb(0x050505), rgb(0x000000)] as CFArray, locations: [0, 0.45, 1])!
ctx.drawLinearGradient(bg, start: CGPoint(x: 0, y: size - inset), end: CGPoint(x: 0, y: inset), options: [])

// Lemniscate of Bernoulli.
let path = CGMutablePath()
let a: CGFloat = 292, cx = size / 2, cy = size / 2
for i in 0...720 {
    let t = CGFloat(i) / 720 * 2 * .pi
    let d = 1 + sin(t) * sin(t)
    let p = CGPoint(x: cx + a * cos(t) / d, y: cy + a * sin(t) * cos(t) / d * 1.05)
    i == 0 ? path.move(to: p) : path.addLine(to: p)
}
path.closeSubpath()
let stroke = path.copy(strokingWithWidth: 62, lineCap: .round, lineJoin: .round, miterLimit: 10)

// Soft white bloom under the loop.
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: 54, color: rgb(0xFFFFFF, 0.28))
ctx.addPath(stroke); ctx.setFillColor(rgb(0xFFFFFF)); ctx.fillPath()
ctx.restoreGState()

// White, falling off to light gray toward the bottom for depth.
ctx.saveGState()
ctx.addPath(stroke); ctx.clip()
let fill = CGGradient(colorsSpace: cs, colors: [rgb(0xFFFFFF), rgb(0xD9D9D9)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(fill, start: CGPoint(x: 0, y: cy + 160), end: CGPoint(x: 0, y: cy - 160), options: [])
ctx.restoreGState()

// Hairline rim.
ctx.addPath(shape); ctx.setStrokeColor(rgb(0xFFFFFF, 0.12)); ctx.setLineWidth(3); ctx.strokePath()
ctx.restoreGState()

NSGraphicsContext.current = nil
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
