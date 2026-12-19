import AppKit
import ApplicationServices
import Observation

/// A live reference, never a title or ordinal used to find a replacement window.
struct ShelfItem: Identifiable {
    enum Position { case visible, parked, gone, unknown }
    let id = UUID()
    let pid: pid_t
    let app: String
    let name: String
    let icon: NSImage?
    let position: () -> Position
    let move: (Bool) -> Bool

    static func apps() -> [NSRunningApplication] {
        NSWorkspace.shared.runningApplications.filter {
            $0.activationPolicy == .regular && !$0.isTerminated && !$0.isHidden
                && $0.processIdentifier != ProcessInfo.processInfo.processIdentifier
        }.sorted { ($0.localizedName ?? "") < ($1.localizedName ?? "") }
    }

    // NSRunningApplication refreshes cached state on the main run loop.
    private static func onMain<T>(_ body: () -> T) -> T {
        if Thread.isMainThread { return body() }
        return DispatchQueue.main.sync(execute: body)
    }

    static func application(_ app: NSRunningApplication) -> Self {
        Self(pid: app.processIdentifier, app: app.localizedName ?? "App", name: "All windows", icon: app.icon,
             position: {
                 onMain {
                     if app.isTerminated { return .gone }
                     return app.isHidden ? .parked : .visible
                 }
             }, move: { hidden in
                 onMain {
                     guard !app.isTerminated else { return false }
                     return hidden ? app.hide() : app.unhide()
                 }
             })
    }

    private static func attribute(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
        return value
    }

    static func windows(of app: NSRunningApplication) -> [Self] {
        guard AXIsProcessTrusted(), !app.isTerminated else { return [] }
        let pid = app.processIdentifier
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.3)
        let windows = attribute(root, kAXWindowsAttribute) as? [AXUIElement] ?? []
        return windows.enumerated().compactMap { index, window in
            AXUIElementSetMessagingTimeout(window, 0.3)
            let key = kAXMinimizedAttribute as CFString
            var writable = DarwinBoolean(false)
            guard AXUIElementIsAttributeSettable(window, key, &writable) == .success, writable.boolValue,
                  attribute(window, "AXFullScreen") as? Bool != true else { return nil }
            let position: () -> Position = {
                guard !app.isTerminated else { return .gone }
                var value: CFTypeRef?
                let status = AXUIElementCopyAttributeValue(window, key, &value)
                if status == .invalidUIElement { return .gone }
                guard status == .success, let minimized = value as? Bool else { return .unknown }
                return minimized ? .parked : .visible
            }
            guard position() == .visible else { return nil }
            let title = attribute(window, kAXTitleAttribute) as? String ?? ""
            return Self(pid: pid, app: app.localizedName ?? "App", name: title.isEmpty ? "Window \(index + 1)" : title,
                        icon: app.icon, position: position, move: { minimize in
                guard !app.isTerminated else { return false }
                return AXUIElementSetAttributeValue(window, key, minimize ? kCFBooleanTrue : kCFBooleanFalse) == .success
            })
        }
    }
}

@MainActor @Observable
final class WindowShelf {
    private(set) var parked: [ShelfItem] = []
    private(set) var busy = false
    var warning = ""
    @ObservationIgnored var availability: (Bool) -> Void = { _ in }

    /// Serialize AX calls off the main thread. Keep an uncertain restore for a later retry.
    nonisolated static func transition(_ items: [ShelfItem], parking: Bool) -> (kept: [ShelfItem], failures: Int) {
        var kept: [ShelfItem] = []
        var failures = 0
        for item in items {
            let before = item.position()
            if before == .gone || (!parking && before == .visible) { continue }
            guard before == (parking ? .visible : .parked) else {
                if !parking { kept.append(item) }
                failures += 1
                continue
            }
            let sent = item.move(parking)
            var after = item.position()
            for _ in 0..<12 where after == before {
                Thread.sleep(forTimeInterval: 0.04)
                after = item.position()
            }
            if after == .gone { continue }
            if after == .parked || (after == .unknown && (sent || !parking)) || (parking && sent) { kept.append(item) }
            if after != (parking ? .parked : .visible) { failures += 1 }
        }
        return (kept, failures)
    }

    func change(_ selection: [ShelfItem]? = nil) {
        guard !busy, selection == nil || parked.isEmpty else { return }
        let items = selection ?? parked
        guard !items.isEmpty else { return }
        busy = true
        warning = ""
        availability(false)
        let parking = selection != nil
        Task {
            let result = await Task.detached(priority: .userInitiated) {
                Self.transition(items, parking: parking)
            }.value
            parked = result.kept
            if result.failures > 0 {
                warning = parking ? "Some items couldn’t be minimized." : "Some items are still hidden. Retry Pull out."
            }
            busy = false
            availability(parked.isEmpty)
        }
    }
}
