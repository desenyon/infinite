// Compile with WindowShelf.swift. Exercise only disposable child processes.
import AppKit

@main struct ShelfSmoke {
    @MainActor static func main() async throws {
        if CommandLine.arguments.count > 1 {
            let app = NSApplication.shared
            app.setActivationPolicy(.regular)
            let window = NSWindow(contentRect: NSRect(x: 80, y: 80, width: 220, height: 90),
                                  styleMask: [.titled, .miniaturizable], backing: .buffered, defer: false)
            window.title = "Infinite window check " + CommandLine.arguments[1]
            window.orderFrontRegardless()
            DispatchQueue.main.asyncAfter(deadline: .now() + 25) { exit(0) }
            withExtendedLifetime(window) { app.run() }
            return
        }
        setbuf(stdout, nil)
        var children = [Process]()
        defer { for child in children where child.isRunning { child.terminate() } }
        for n in 1...3 {
            let child = Process()
            child.executableURL = Bundle.main.executableURL
            child.arguments = [String(n)]
            try child.run()
            children.append(child)
        }
        try await Task.sleep(for: .seconds(2))
        let apps = children.compactMap { NSRunningApplication(processIdentifier: $0.processIdentifier) }
        guard apps.count == 3, apps.allSatisfy({ !$0.isHidden && $0.isFinishedLaunching }) else { print("Children did not start"); children.forEach { $0.terminate() }; exit(2) }
        let shelf = WindowShelf()
        let items = apps.map(ShelfItem.application)
        shelf.change(items)
        while shelf.busy { try await Task.sleep(for: .milliseconds(40)) }
        try await Task.sleep(for: .milliseconds(250))
        print("Hidden", apps.map(\.isHidden), "stored", shelf.parked.count, shelf.warning)
        let hidden = apps.allSatisfy(\.isHidden) && shelf.parked.count == 3
        shelf.change()
        while shelf.busy { try await Task.sleep(for: .milliseconds(40)) }
        try await Task.sleep(for: .milliseconds(250))
        print("Visible", apps.map { !$0.isHidden }, "stored", shelf.parked.count, shelf.warning)
        guard hidden, apps.allSatisfy({ !$0.isHidden }), shelf.parked.isEmpty else { children.forEach { $0.terminate() }; exit(1) }
    }
}
