// swiftc -parse-as-library app/Sources/Infinite/WindowShelf.swift app/scripts/shelf-smoke.swift -o /tmp/InfiniteDisplayFixture
// Run alone for app hide/restore in the current Stage Manager set, or use
// --ordinary to see how macOS groups regular document windows on restore.
// Use --serve <uuid> before launching Infinite --check-displays <uuid>.
import AppKit

@MainActor @main struct ShelfSmoke {
    static func main() async {
        setbuf(stdout, nil)
        let args = CommandLine.arguments
        _ = NSApplication.shared
        if args.count == 4, ["--window", "--ordinary-window"].contains(args[1]),
           let id = Int(args[2]), let token = UUID(uuidString: args[3]) {
            show(id: id, token: token, ordinary: args[1] == "--ordinary-window")
            return
        }
        // Keep the windowless supervisor out of the regular-app picker.
        NSApp.setActivationPolicy(.accessory)
        let serve = args.count == 3 && args[1] == "--serve"
        let ordinary = args.count == 2 && args[1] == "--ordinary"
        guard args.count == 1 || serve || ordinary, let token = serve ? UUID(uuidString: args[2]) : UUID() else {
            print("Usage: InfiniteDisplayFixture [--ordinary | --serve <uuid>]")
            exit(2)
        }
        do {
            guard try await test(serve: serve, ordinary: ordinary, token: token) else { print("DISPLAY_FIXTURE_FAIL"); exit(1) }
        } catch { print("DISPLAY_FIXTURE_FAIL", error); exit(1) }
    }

    static func displayID(_ screen: NSScreen) -> Int {
        (screen.deviceDescription[.init("NSScreenNumber")] as? NSNumber)?.intValue ?? -1
    }

    static func show(id: Int, token: UUID, ordinary: Bool) {
        let parent = getppid()
        guard let screen = NSScreen.screens.first(where: { displayID($0) == id }) else { print("Screen unavailable", id); exit(2) }
        NSApp.setActivationPolicy(.regular)
        let area = screen.visibleFrame
        let rect = NSRect(x: area.minX + 40, y: area.minY + 54, width: 260, height: 72)
        let window = NSWindow(contentRect: rect, styleMask: [.titled, .miniaturizable], backing: .buffered, defer: false)
        // Remain in the user's current set on Stage Manager. A regular
        // single-window app otherwise returns as a strip thumbnail.
        if !ordinary { window.collectionBehavior = [.canJoinAllApplications] }
        window.title = "Infinite check \(id) \(token.uuidString)"
        let label = NSTextField(labelWithString: "Checking \(screen.localizedName)")
        label.alignment = .center
        label.frame = NSRect(x: 4, y: 26, width: 252, height: 20)
        window.contentView?.addSubview(label)
        // AppKit interprets an initializer's rect relative to a screen.
        // Reapply the global origin explicitly before showing the window.
        window.setFrameOrigin(rect.origin)
        window.orderFrontRegardless()
        guard area.contains(window.frame) else { print("Out of bounds", screen.localizedName, area, window.frame); exit(2) }
        // A failed test or interrupted launcher must not leave an extra app behind.
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in if getppid() != parent { exit(2) } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 190) { exit(2) }
        withExtendedLifetime(window) { NSApp.run() }
    }

    static func test(serve: Bool, ordinary: Bool, token: UUID) async throws -> Bool {
        var children = [Process]()
        defer { for child in children where child.isRunning { child.terminate() } }
        let screens = NSScreen.screens
        guard let top = screens.first?.frame.maxY else { return false }
        for screen in screens {
            let child = Process()
            child.executableURL = Bundle.main.executableURL
            child.arguments = [ordinary ? "--ordinary-window" : "--window", String(displayID(screen)), token.uuidString]
            try child.run()
            children.append(child)
        }
        try await Task.sleep(for: .seconds(1.5))
        let apps = children.compactMap { NSRunningApplication(processIdentifier: $0.processIdentifier) }
        guard apps.count == screens.count, apps.allSatisfy({ !$0.isHidden && $0.isFinishedLaunching }) else {
            print("Children did not start", children.map(\.isRunning), apps.map(\.isHidden), apps.map(\.isFinishedLaunching))
            return false
        }
        if (serve || Bundle.main.executableURL?.lastPathComponent == "InfiniteDisplayFixture")
            && !apps.allSatisfy({ $0.executableURL?.lastPathComponent == "InfiniteDisplayFixture" && $0.activationPolicy == .regular }) {
            print("Compile the helper as InfiniteDisplayFixture")
            return false
        }
        let pids = apps.map(\.processIdentifier)
        func frames(requireOriginalScreen: Bool = true) -> [CGWindowID: CGRect]? {
            var result: [CGWindowID: CGRect] = [:]
            guard let windows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]] else { return nil }
            for w in windows {
                guard let pid = w[kCGWindowOwnerPID as String] as? pid_t, let index = pids.firstIndex(of: pid),
                      w[kCGWindowLayer as String] as? Int == 0, let id = w[kCGWindowNumber as String] as? CGWindowID,
                      let bounds = w[kCGWindowBounds as String] as? [String: Any],
                      var frame = CGRect(dictionaryRepresentation: bounds as CFDictionary) else { continue }
                frame.origin.y = top - frame.maxY
                guard !requireOriginalScreen || screens[index].frame.contains(frame) else { return nil }
                result[id] = frame
            }
            return result
        }
        guard let before = frames(), before.count == screens.count else { print("Missing fixture windows"); return false }
        let shelf = WindowShelf()
        for hide in [true, false] {
            let start = ContinuousClock.now
            shelf.change(hide ? apps.map(ShelfItem.application) : nil)
            while shelf.busy { try await Task.sleep(for: .milliseconds(10)) }
            for _ in 0..<100 {
                if frames() == (hide ? [:] : before) { break }
                try await Task.sleep(for: .milliseconds(20))
            }
            print(hide ? "Hide" : "Unhide", start.duration(to: .now), "stored", shelf.parked.count, shelf.warning)
            if ordinary && !hide && shelf.stagedAppName != nil {
                // Only our disposable children are in this shelf. Simulate the
                // explicit Show button if Stage Manager kept a strip thumbnail.
                let clicked = ContinuousClock.now
                shelf.bringForward()
                for _ in 0..<80 {
                    if frames() == before { break }
                    try await Task.sleep(for: .milliseconds(20))
                }
                print("Show", clicked.duration(to: .now), "restored", frames() == before, shelf.warning)
            }
            guard shelf.warning.isEmpty, apps.allSatisfy({ $0.isHidden == hide }),
                  shelf.parked.count == (hide ? screens.count : 0), frames() == (hide ? [:] : before) else {
                print("Frame mismatch", before, frames() as Any, apps.map(\.isHidden))
                return false
            }
        }
        print("DISPLAY_FIXTURE_READY", apps.map(\.processIdentifier), before)
        if serve {
            let deadline = ContinuousClock.now.advanced(by: .seconds(180))
            var minimized = false
            while .now < deadline && children.allSatisfy(\.isRunning) {
                let current = frames(requireOriginalScreen: false)
                if let current, current.allSatisfy({ key, frame in
                    guard let original = before[key] else { return false }
                    return frame.width * frame.height < original.width * original.height * 0.8
                }) { minimized = true }
                if minimized && current == before {
                    print("DISPLAY_FIXTURE_RESTORED", before)
                    try await Task.sleep(for: .seconds(3))
                    return true
                }
                try await Task.sleep(for: .milliseconds(100))
            }
            return false
        }
        return true
    }
}
