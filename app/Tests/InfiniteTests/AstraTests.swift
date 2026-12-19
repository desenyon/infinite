import AppKit
import SwiftUI
import Testing
@testable import Infinite

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"] != nil))
func renderVoice() throws {
    let folder = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"]!)
        .deletingLastPathComponent()
    let speaking = VStack(spacing: -2) {
        InfiniteOrb(active: true, level: 0.61, still: 0.36)
        FloatingLabel(title: "Find my notes from yesterday and summarize the meeting.", lines: 3) {
            OrbControl(icon: "xmark", title: "Cancel", perform: {})
            OrbControl(icon: "pencil", title: "Edit", perform: {})
            OrbControl(icon: "arrow.up", title: "Send", perform: {})
        }
    }
    .frame(width: 340, height: 124)
    .padding(12)
    .foregroundStyle(Theme.text).environment(\.colorScheme, .dark).buttonStyle(.plain)
    .background(Color(hex: 0x42425E))
    let preview = ImageRenderer(content: speaking)
    preview.scale = 2
    let bitmap = NSBitmapImageRep(cgImage: try #require(preview.cgImage))
    try #require(bitmap.representation(using: .png, properties: [:])).write(to: folder.appendingPathComponent("listening.png"))
    let frames = ProcessInfo.processInfo.environment["INFINITE_FRAMES"] == nil ? 1 : 96
    for frame in 0..<frames {
        let phase = Double(frame) / 96
        let surface = VStack(spacing: -2) {
            InfiniteOrb(active: true, level: 0.54 + 0.4 * sin(phase * 6 * .pi), still: phase)
            FloatingLabel(title: "Summarize my notes") {
                OrbControl(icon: "stop.fill", title: "Stop", perform: {})
            }
        }
        .frame(width: 216, height: 122)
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
                for size in [CGSize(width: 118, height: 94), CGSize(width: 340, height: 124),
                             CGSize(width: 396, height: 430), CGSize(width: 396, height: 378)] {
                    let frame = restored.frame(in: area, size: size)
                    #expect(area.insetBy(dx: 8, dy: 8).contains(frame))
                    #expect(frame.width > 0 && frame.height > 0)
                }
            }
        }
    }
}
