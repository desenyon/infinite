import AppKit
import SwiftUI
import Testing
@testable import Infinite

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"] != nil))
func renderVoice() throws {
    let folder = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"]!)
        .deletingLastPathComponent()
    let phrase = "Find my notes from yesterday and summarize the meeting."
    let layout = CompanionLayout(title: phrase, controls: 3, transcript: true, available: 400)
    let speaking = VStack(spacing: 8) {
        Astra(active: true, level: 0.61, still: 0.36).frame(width: 80, height: 46)
        FloatingLabel(title: phrase, layout: layout) {
            CompactAction(icon: "xmark", title: "Cancel", perform: {})
            CompactAction(icon: "pencil", title: "Edit", perform: {})
            CompactAction(icon: "arrow.up", title: "Send", primary: true, perform: {})
        }
    }
    .frame(width: 400, height: 140)
    .padding(12)
    .foregroundStyle(Theme.text).environment(\.colorScheme, .dark).buttonStyle(.plain)
    .background(Color(hex: 0x42425E))
    let preview = ImageRenderer(content: speaking)
    preview.scale = 2
    let bitmap = NSBitmapImageRep(cgImage: try #require(preview.cgImage))
    try #require(bitmap.representation(using: .png, properties: [:])).write(to: folder.appendingPathComponent("listening.png"))
    let tab = ShelfTab(count: 3, parked: 3, waiting: 1, microphone: true, toggle: {})
        .frame(width: NotchController.tabSize.width, height: NotchController.tabSize.height)
    let tabRenderer = ImageRenderer(content: tab)
    tabRenderer.scale = 2
    let tabImage = NSBitmapImageRep(cgImage: try #require(tabRenderer.cgImage))
    try #require(tabImage.representation(using: .png, properties: [:])).write(to: folder.appendingPathComponent("tab.png"))
    let frames = ProcessInfo.processInfo.environment["INFINITE_FRAMES"] == nil ? 1 : 72
    for frame in 0..<frames {
        let phase = Double(frame) / 72
        let surface = VStack(spacing: 8) {
            Astra(active: true, level: 0.54 + 0.4 * sin(phase * 6 * .pi), still: phase).frame(width: 80, height: 46)
            FloatingLabel(title: "Summarize my notes", layout: CompanionLayout(title: "Summarize my notes", controls: 1, transcript: false, available: 220)) {
                CompactAction(icon: "stop.fill", title: "Stop", perform: {})
            }
        }
        .frame(width: 240, height: 128)
        .foregroundStyle(Theme.text).environment(\.colorScheme, .dark).buttonStyle(.plain)
        .background(Color(hex: 0x42425E))
        let renderer = ImageRenderer(content: surface)
        renderer.scale = 2
        let image = try #require(renderer.cgImage)
        let rep = NSBitmapImageRep(cgImage: image)
        let data = try #require(rep.representation(using: .png, properties: [:]))
        try data.write(to: folder.appendingPathComponent("astra-\(frame).png"))
    }
}

@Test func floatingPanelStaysOnChosenDisplay() throws {
    let displays = [
        CGRect(x: 0, y: 0, width: 3440, height: 1410),
        CGRect(x: 3440, y: 109, width: 1512, height: 950),
        CGRect(x: -1080, y: -192, width: 1080, height: 1920),
        CGRect(x: 100, y: 600, width: 360, height: 350)
    ]
    for area in displays {
        for x in [area.minX - 20, area.midX, area.maxX + 40] {
            for y in [area.minY, area.midY, area.maxY] {
                let point = CompanionPlacement(display: 23, area: area, top: CGPoint(x: x, y: y))
                let restored = try JSONDecoder().decode(CompanionPlacement.self, from: JSONEncoder().encode(point))
                #expect(point == restored)
                for size in [CGSize(width: 82, height: 46), CGSize(width: 400, height: 140),
                             CGSize(width: 396, height: 430), CGSize(width: 396, height: 378)] {
                    let frame = restored.frame(in: area, size: size)
                    #expect(area.insetBy(dx: 8, dy: 8).contains(frame))
                    #expect(frame.width > 0 && frame.height > 0)
                }
            }
        }
    }
}

@MainActor @Test func compactControlsFit() {
    for width in [320, 390, 1080, 3440] {
        for buttons in 0...3 {
            for title in ["Waiting", "Find my notes from yesterday and summarize the meeting.", String(repeating: "Long request ", count: 60)] {
                let layout = CompanionLayout(title: title, controls: buttons, transcript: true, available: CGFloat(width))
                #expect(layout.width <= CGFloat(width))
                #expect(layout.height >= 40 && layout.height <= 92)
                #expect(layout.textWidth + 24 + CGFloat(buttons * 30) <= layout.width)
            }
        }
    }
}

@Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_FRAME_BENCH"] != nil))
func ribbonRenderBudget() throws {
    let context = try #require(CGContext(data: nil, width: 160, height: 92, bitsPerComponent: 8, bytesPerRow: 0,
                                         space: CGColorSpaceCreateDeviceRGB(),
                                         bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
    context.scaleBy(x: 2, y: 2)
    let size = CGSize(width: 80, height: 46)
    var samples = [Double]()
    for i in 0..<310 {
        let start = ContinuousClock.now
        context.clear(CGRect(origin: .zero, size: size))
        AstraRibbon.draw(in: context, size: size, phase: Double(i % 144) / 144, level: 0.7)
        context.flush()
        let time = start.duration(to: .now).components
        if i >= 10 { samples.append(Double(time.seconds) * 1000 + Double(time.attoseconds) / 1e15) }
    }
    samples.sort()
    print("Ribbon CPU ms, median", samples[150], "p95", samples[284])
}

@MainActor @Test func displayLayout() {
    let synthetic = [
        CGRect(x: -1200, y: -180, width: 1080, height: 1890),
        CGRect(x: 3550, y: 110, width: 1440, height: 888),
        CGRect(x: -320, y: 1000, width: 320, height: 360)
    ]
    for area in synthetic + NSScreen.screens.map(\.companionArea) {
        for scale: CGFloat in [1, 2] {
            for size in [NotchController.tabSize, CGSize(width: 396, height: 430), CGSize(width: 396, height: 378)] {
                let f = DisplayLayout.shelf(in: area, requested: size, scale: scale)
                #expect(area.contains(f))
                #expect(abs(f.midX - area.midX) <= 0.5 / scale)
                #expect(f.maxY == area.maxY)
                let w = DisplayLayout.window(in: area, requested: CGSize(width: 620, height: 700),
                                             center: f.minX - 400, top: f.minY - 500)
                #expect(area.insetBy(dx: 12, dy: 12).contains(w))
            }
        }
    }
}
