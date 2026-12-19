import AppKit
import SwiftUI
import Testing
@testable import Infinite

@MainActor @Test(.enabled(if: ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"] != nil))
func renderVoice() throws {
    let folder = URL(fileURLWithPath: ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"]!)
        .deletingLastPathComponent()
    let frames = ProcessInfo.processInfo.environment["INFINITE_FRAMES"] == nil ? 1 : 96
    for frame in 0..<frames {
        let phase = Double(frame) / 96
        let surface = ListeningView(transcript: "Find the notes from yesterday’s review", level: 0.54 + 0.4 * sin(phase * 6 * .pi),
                                    title: "Listening", detail: "Infinite 2   ·   ChatGPT", canFinish: true, still: phase,
                                    cancel: {}, finish: {})
            .frame(width: 420, height: 200).background(.black).clipShape(Lip())
            .foregroundStyle(Theme.text).environment(\.colorScheme, .dark).buttonStyle(.plain)
        let renderer = ImageRenderer(content: surface)
        renderer.scale = 2
        let image = try #require(renderer.cgImage)
        let rep = NSBitmapImageRep(cgImage: image)
        let data = try #require(rep.representation(using: .png, properties: [:]))
        try data.write(to: folder.appendingPathComponent("astra-\(frame).png"))
    }
}
