import AppKit

/// Opt-in hardware check for --check-displays. Only exercise the one-time
/// fixtures started by scripts/shelf-smoke.swift. Never drive the pointer.
@MainActor enum DisplayCheck {
    private struct Window: Equatable {
        let pid: pid_t
        let id: CGWindowID
        let frame: CGRect
    }

    /// Inspect WindowServer geometry independently of NSWindow and AX. An
    /// unavailable snapshot must never count as all windows being hidden.
    private static func visible(_ pids: Set<pid_t>, layer: Int? = nil) -> [Window]? {
        guard let top = NSScreen.screens.first?.frame.maxY,
              let rows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]] else { return nil }
        var windows: [Window] = []
        for row in rows {
            guard let pid = row[kCGWindowOwnerPID as String] as? pid_t, pids.contains(pid),
                  layer == nil || row[kCGWindowLayer as String] as? Int == layer else { continue }
            guard let id = row[kCGWindowNumber as String] as? CGWindowID,
                  let values = row[kCGWindowBounds as String] as? [String: Any],
                  var frame = CGRect(dictionaryRepresentation: values as CFDictionary) else { return nil }
            frame.origin.y = top - frame.maxY
            windows.append(Window(pid: pid, id: id, frame: frame))
        }
        return windows.sorted { $0.id < $1.id }
    }

    private static func checkPanels(_ notch: NotchController, on screen: NSScreen) -> Bool {
        let tab = notch.actualTabFrame
        let drawer = notch.actualDrawerFrame
        let area = screen.companionArea
        let shown = visible([getpid()])?.map(\.frame) ?? []
        return notch.expanded && notch.pinned && screen.frame.contains(tab)
            && tab.maxY == screen.frame.maxY && abs(tab.midX - screen.frame.midX) <= 0.5
            && area.contains(drawer) && drawer.maxY == min(tab.minY, area.maxY)
            && abs(drawer.midX - area.midX) <= 0.5 && drawer == notch.target
            && shown.contains(tab) && shown.contains(drawer)
    }

    static func run(notch: NotchController, token: String) async {
        defer { fflush(stdout) }
        guard let token = UUID(uuidString: token) else { print("DISPLAY_CHECK_FAIL invalid UUID"); return }
        print("DISPLAY_CHECK_WAIT waiting for Accessibility and fixtures")
        fflush(stdout)
        var prior: [Window]?
        var stable = 0
        for _ in 0..<330 {
            guard !Task.isCancelled else { return }
            let screens = NSScreen.screens
            if AXIsProcessTrusted(), !screens.isEmpty, !notch.voice.visible {
                let apps = ShelfItem.apps().filter { $0.executableURL?.lastPathComponent == "InfiniteDisplayFixture" }
                let pids = Set(apps.map(\.processIdentifier))
                if pids.count == screens.count, let before = visible(pids, layer: 0),
                   before.count == screens.count, Set(before.map(\.pid)) == pids {
                    // The helper first tests hiding whole apps. Allow that
                    // round trip to settle even if Infinite launched first.
                    stable = prior == before ? stable + 1 : 0
                    prior = before
                    if stable >= 4 {
                        let result = await exercise(notch, screens: screens, apps: apps, before: before, token: token)
                        print(result ? "DISPLAY_CHECK_PASS" : "DISPLAY_CHECK_FAIL", screens.count, "displays")
                        return
                    }
                } else { prior = nil }
            }
            try? await Task.sleep(for: .milliseconds(500))
        }
        print("DISPLAY_CHECK_FAIL fixtures unavailable, Accessibility =", AXIsProcessTrusted())
    }

    private static func exercise(_ notch: NotchController, screens: [NSScreen], apps: [NSRunningApplication],
                                 before: [Window], token: UUID) async -> Bool {
        let session = notch.workspace.selected
        let shelf = session.shelf
        func idle() -> Bool {
            !notch.voice.visible && !notch.hidden && session.canClose && notch.workspace.selected === session
                && notch.workspace.sessions.count == 1 && NSEvent.pressedMouseButtons == 0
        }
        guard idle(), !notch.expanded, !notch.pinned else { print("Display check interrupted"); return false }
        var expected: [pid_t: (title: String, display: String)] = [:]
        for screen in screens {
            guard let window = before.first(where: { screen.frame.contains($0.frame) }) else { return false }
            expected[window.pid] = ("Infinite check \(screen.companionID) \(token.uuidString)", screen.localizedName)
        }
        guard expected.count == screens.count else { return false }
        for (index, screen) in screens.enumerated() {
            notch.followDisplay(screen, dragging: false)
            notch.followDisplay(screen, dragging: false)
            notch.togglePin()
            notch.expand()
            defer {
                if idle() && notch.expanded && notch.marked.isEmpty { notch.collapse() }
                if notch.pinned { notch.togglePin() }
            }
            try? await Task.sleep(for: .milliseconds(200))
            guard idle(), notch.picker == nil, checkPanels(notch, on: screen) else {
                print("Drawer mismatch", screen.localizedName, notch.actualTabFrame, notch.actualDrawerFrame)
                return false
            }
            let drawer = notch.actualDrawerFrame
            let start = ContinuousClock.now
            notch.pick(session, windows: true, candidates: apps)
            for _ in 0..<200 where notch.loading { try? await Task.sleep(for: .milliseconds(10)) }
            let loaded = start.duration(to: .now)
            try? await Task.sleep(for: .milliseconds(160))
            let choices = notch.choices
            guard idle(), notch.picker === session, notch.windows, !notch.loading, notch.marked.isEmpty,
                  checkPanels(notch, on: screen), choices.count == screens.count,
                  Set(choices.map(\.pid)) == Set(expected.keys),
                  choices.allSatisfy({ $0.name == expected[$0.pid]?.title && $0.displayName == expected[$0.pid]?.display }) else {
                print("Fixture picker mismatch", screen.localizedName, choices.count, notch.actualDrawerFrame)
                return false
            }
            print("Display", screen.localizedName, "tab", notch.actualTabFrame, "drawer", drawer,
                  "picker", notch.actualDrawerFrame, "load", loaded)
            fflush(stdout)
            guard index == screens.count - 1 else { continue }
            let pids = Set(expected.keys)
            guard visible(pids, layer: 0) == before else { return false }
            let ids = Set(choices.map(\.id))
            notch.marked = ids
            let sent = ContinuousClock.now
            notch.minimize()
            while shelf.busy { try? await Task.sleep(for: .milliseconds(10)) }
            // A Dock minimization removes the ID from the visible list.
            // Stage Manager instead transforms that exact ID into a thumbnail.
            func compressed() -> Bool {
                guard let current = visible(pids, layer: 0) else { return false }
                return current.allSatisfy { row in
                    before.contains { original in
                        row.pid == original.pid && row.id == original.id &&
                            row.frame.size.width * row.frame.size.height <
                            original.frame.size.width * original.frame.size.height * 0.8
                    }
                }
            }
            for _ in 0..<80 {
                if compressed() { break }
                try? await Task.sleep(for: .milliseconds(20))
            }
            let states = await Task.detached { choices.map { $0.position() } }.value
            let parked = states.allSatisfy(\.isParked) && compressed()
                && Set(shelf.parked.map(\.id)) == ids && shelf.warning.isEmpty
            print("Minimize", parked, sent.duration(to: .now), shelf.parked.count, shelf.warning,
                  "thumbnails", states.filter { $0 == .thumbnail }.count)
            fflush(stdout)
            try? await Task.sleep(for: .milliseconds(200))
            guard !shelf.busy, !shelf.parked.isEmpty, shelf.parked.allSatisfy({ ids.contains($0.id) }) else { return false }
            let pulled = ContinuousClock.now
            shelf.change()
            while shelf.busy { try? await Task.sleep(for: .milliseconds(10)) }
            for _ in 0..<80 {
                if visible(pids, layer: 0) == before { break }
                try? await Task.sleep(for: .milliseconds(20))
            }
            let restored = await Task.detached { choices.allSatisfy { $0.position() == .visible } }.value
            let same = visible(pids, layer: 0) == before
            print("Pull out", restored && same, pulled.duration(to: .now), "matching PIDs, IDs and frames", same, shelf.warning)
            if !same { print("Expected", before, "observed", visible(pids, layer: 0) as Any) }
            return parked && restored && same && shelf.available && shelf.warning.isEmpty
        }
        return false
    }
}
