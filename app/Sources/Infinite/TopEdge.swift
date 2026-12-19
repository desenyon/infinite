import AppKit
import SwiftUI

/// Only the compact control gets to occupy menu-bar space. The normal
/// AppKit window constraint pushes a title bar down into the visible frame.
final class EdgePanel: HUDPanel {
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
}

struct TopEdge: Equatable {
    let frame: CGRect
    let gap: CGFloat

    init(display: CGRect, usable: CGRect, left: CGRect? = nil, right: CGRect? = nil, scale: CGFloat) {
        let center: CGFloat
        if let l = left, let r = right, r.minX > l.maxX {
            gap = r.minX - l.maxX
            center = (l.maxX + r.minX) / 2
        } else {
            gap = 0
            center = display.midX
        }
        let menu = display.maxY - usable.maxY
        let height = (22...44).contains(menu) ? menu : 28
        // AppKit rounds cross-display window origins to whole points even
        // when moving onto Retina. Use even widths for a stable center.
        let width = gap > 0 ? ceil(gap / 2) * 2 + 192 : 164.0
        let x = ((center - width / 2) * scale).rounded() / scale
        frame = CGRect(x: x, y: display.maxY - height, width: width, height: height)
    }

    @MainActor init(_ screen: NSScreen) {
        self.init(display: screen.frame, usable: screen.companionArea,
                  left: screen.auxiliaryTopLeftArea, right: screen.auxiliaryTopRightArea,
                  scale: screen.backingScaleFactor)
    }

    func below(in usable: CGRect) -> CGRect {
        var result = usable
        result.size.height = min(usable.height, frame.minY - usable.minY)
        return result
    }
}

struct EdgeView: View {
    let notch: NotchController

    var body: some View {
        let group = notch.workspace
        let speech = notch.voice
        let edge = notch.edge
        ShelfTab(count: group.sessions.count, parked: group.parked, waiting: group.waiting,
                 microphone: speech.armed || speech.active, talk: {
                     if speech.active { speech.finish() }
                     else { notch.collapse(); speech.begin(.speak) }
                 }, speaking: speech.active, gap: edge.gap, expanded: notch.expanded,
                 working: group.running > 0, toggle: {
                     if notch.expanded { notch.collapse() } else { notch.expand() }
                 })
            .frame(width: edge.frame.width, height: edge.frame.height)
            .environment(\.colorScheme, .dark)
            .onChange(of: group.sessions.count) { notch.position() }
            .contextMenu {
                Button(notch.pinned ? "Follow Pointer" : "Pin to This Display") { notch.togglePin() }
                Button("Hide Notch") { notch.toggleVisibility() }
                Divider()
                Button("Settings…") {
                    notch.collapse()
                    group.selected.model.onOpenSettings()
                }
            }
    }
}
