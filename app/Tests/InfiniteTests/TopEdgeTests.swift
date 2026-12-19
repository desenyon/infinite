import AppKit
import SwiftUI
import Testing
@testable import Infinite

@Test func topEdgeFollowsMenuHeightAndPhysicalCenter() {
    for width: CGFloat in [1080, 1512, 3440, 5120] {
        for height: CGFloat in [0, 22, 24, 30, 32, 44] {
            let display = CGRect(x: -width, y: -230, width: width, height: 1080)
            let usable = CGRect(x: display.minX + 65, y: display.minY, width: width - 65, height: display.height - height)
            let edge = TopEdge(display: display, usable: usable, scale: 2)
            #expect(edge.frame.maxY == display.maxY)
            #expect(edge.frame.midX == display.midX)
            #expect(edge.frame.height == (height == 0 ? 28 : height))
            #expect(edge.below(in: usable).maxY == edge.frame.minY)
            #expect(!edge.frame.intersects(edge.below(in: usable)))
        }
    }
}

@MainActor @Test func topEdgeCameraClearance() throws {
    let display = CGRect(x: 3440, y: 109, width: 1512, height: 982)
    let usable = CGRect(x: 3440, y: 109, width: 1512, height: 950)
    let l = CGRect(x: 3440, y: 1059, width: 663.5, height: 32)
    let r = CGRect(x: 4288.5, y: 1059, width: 663.5, height: 32)
    let edge = TopEdge(display: display, usable: usable, left: l, right: r, scale: 2)
    #expect(edge.gap == 185)
    #expect(edge.frame.minX + 96 <= l.maxX)
    #expect(edge.frame.maxX - 96 >= r.minX)
    #expect(edge.frame.minY == usable.maxY)
    if let folder = ProcessInfo.processInfo.environment["INFINITE_RENDER_NOTCH"] {
        let view = ShelfTab(count: 100, parked: 120, waiting: 3, microphone: true, gap: edge.gap, toggle: {})
            .frame(width: edge.frame.width, height: edge.frame.height)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 2
        let rep = NSBitmapImageRep(cgImage: try #require(renderer.cgImage))
        let data = try #require(rep.representation(using: .png, properties: [:]))
        try data.write(to: URL(fileURLWithPath: folder).deletingLastPathComponent().appendingPathComponent("camera.png"))
    }
}

@MainActor @Test func shelfPinAndVisibility() {
    _ = NSApplication.shared
    let group = Infinites()
    let controller = NotchController(workspace: group, present: false, open: { _ in }, create: {})
    controller.togglePin()
    let pinned = controller.actualTabFrame
    for screen in NSScreen.screens {
        controller.followDisplay(screen, dragging: false)
        controller.followDisplay(screen, dragging: false)
        #expect(controller.actualTabFrame == pinned)
    }
    controller.expand()
    #expect(controller.target.maxY == controller.actualTabFrame.minY)
    controller.toggleVisibility()
    #expect(controller.hidden && !controller.expanded)
    controller.expand()
    #expect(controller.expanded)
    controller.toggleVisibility()
    controller.togglePin()
    #expect(!controller.pinned && !controller.hidden)
}
