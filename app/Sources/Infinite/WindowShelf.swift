import AppKit
import ApplicationServices
import Observation

/// A live reference, never a title or ordinal used to find a replacement window.
struct ShelfItem: Identifiable {
    enum Position {
        case visible, parked, thumbnail, gone, unknown
        var isParked: Bool { self == .parked || self == .thumbnail }
    }
    let id = UUID()
    let pid: pid_t
    let app: String
    let name: String
    let icon: NSImage?
    let position: () -> Position
    let move: (Bool) -> Bool
    // Only cheap AppKit reads belong here. Never poll another app's AX tree on the main thread.
    var released: () -> Bool = { false }
    var displayName: String? = nil
    var wholeApp: NSRunningApplication? = nil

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

    /// PID alone is insufficient after an app relaunch. Distinguish a missing
    /// lookup from a confirmed exit so a transient failure cannot lose a restore.
    static func ownerPosition(terminated: Bool, sameInstance: Bool?, hidden: Bool) -> Position {
        if terminated || sameInstance == false { return .gone }
        guard sameInstance != nil else { return .unknown }
        return hidden ? .parked : .visible
    }

    private static func owner(_ app: NSRunningApplication) -> Position {
        onMain {
            let current = NSRunningApplication(processIdentifier: app.processIdentifier)
            return ownerPosition(terminated: app.isTerminated, sameInstance: current.map {
                $0.isEqual(app) && $0.launchDate == app.launchDate
            }, hidden: app.isHidden)
        }
    }

    static func application(_ app: NSRunningApplication) -> Self {
        Self(pid: app.processIdentifier, app: app.localizedName ?? "App", name: "All windows", icon: app.icon,
             position: { owner(app) }, move: { hidden in
                 onMain {
                     guard owner(app) == (hidden ? .visible : .parked) else { return false }
                     // AppKit can return false while it schedules a successful
                     // hide. Here true means dispatched. Only the subsequent
                     // owner/state observation determines success.
                     _ = hidden ? app.hide() : app.unhide()
                     return true
                 }
             }, released: { app.isTerminated || !app.isHidden }, wholeApp: app)
    }

    private static func attribute(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
        return value
    }

    typealias Display = (name: String, frame: CGRect)

    /// AX and AppKit share global points, including on mixed-scale desktops.
    /// AX measures down from the primary screen's top, not the focused screen.
    static func displayName(for frame: CGRect, screens: [Display]) -> String? {
        guard let primary = screens.first, !frame.isInfinite,
              frame.minX.isFinite, frame.minY.isFinite, frame.maxX.isFinite, frame.maxY.isFinite,
              frame.size.width > 0, frame.size.height > 0 else { return nil }
        let window = CGRect(x: primary.frame.minX + frame.minX, y: primary.frame.maxY - frame.maxY,
                            width: frame.width, height: frame.height)
        var largest: CGFloat = 0
        var name: String?
        for screen in screens {
            let overlap = screen.frame.intersection(window)
            guard !overlap.isEmpty else { continue }
            let area = overlap.width * overlap.height
            if area > largest {
                largest = area
                name = screen.name
            }
        }
        return name
    }

    static func windowFrame(position: CFTypeRef, size: CFTypeRef) -> CGRect? {
        // A batch may return CFNull or an AX error for individual attributes.
        var point = CGPoint.zero
        var extent = CGSize.zero
        guard CFGetTypeID(position) == AXValueGetTypeID(), CFGetTypeID(size) == AXValueGetTypeID(),
              AXValueGetValue(position as! AXValue, .cgPoint, &point),
              AXValueGetValue(size as! AXValue, .cgSize, &extent) else { return nil }
        return CGRect(origin: point, size: extent)
    }

    private static func details(_ window: AXUIElement) -> (title: String, frame: CGRect?) {
        // Replace the original title lookup with one round trip for all three attributes.
        let keys = [kAXTitleAttribute, kAXPositionAttribute, kAXSizeAttribute] as CFArray
        var results: CFArray?
        guard AXUIElementCopyMultipleAttributeValues(window, keys, [], &results) == .success,
              let values = results as? [AnyObject], values.count == 3 else {
            return (attribute(window, kAXTitleAttribute) as? String ?? "", nil)
        }
        let frame = windowFrame(position: values[1], size: values[2])
        return (values[0] as? String ?? "", frame)
    }

    static func windows(of app: NSRunningApplication) -> [Self] {
        guard AXIsProcessTrusted(), owner(app) == .visible else { return [] }
        let pid = app.processIdentifier
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.3)
        let windows = attribute(root, kAXWindowsAttribute) as? [AXUIElement] ?? []
        guard !windows.isEmpty else { return [] }
        let screens = onMain { NSScreen.screens.map { ($0.localizedName, $0.frame) } }
        let frames = ShelfWindow.frames(for: [pid])
        return windows.enumerated().compactMap { index, window in
            AXUIElementSetMessagingTimeout(window, 0.3)
            let key = kAXMinimizedAttribute as CFString
            func supportsMove() -> Bool {
                var actual: pid_t = 0
                var writable = DarwinBoolean(false)
                return AXUIElementGetPid(window, &actual) == .success && actual == pid
                    && AXUIElementIsAttributeSettable(window, key, &writable) == .success && writable.boolValue
                    && attribute(window, "AXFullScreen") as? Bool != true
            }
            guard supportsMove(), attribute(window, kAXMinimizedAttribute) as? Bool == false else { return nil }
            let (title, frame) = details(window)
            let handle = frame.flatMap { ShelfWindow.match(pid: pid, frame: $0, frames: frames) }
            let display = frame.flatMap { displayName(for: $0, screens: screens) }
            if let frame, handle == nil, frames.values.contains(where: {
                ShelfWindow.isThumbnail($0, original: frame, screens: screens)
            }) { return nil } // A staged window in this app cannot be disambiguated.
            let position: () -> Position = {
                let state = owner(app)
                guard state == .visible else { return state == .gone ? .gone : .unknown }
                var value: CFTypeRef?
                let status = AXUIElementCopyAttributeValue(window, key, &value)
                if status == .invalidUIElement { return .gone }
                guard status == .success, let minimized = value as? Bool else { return .unknown }
                // Stacked AX windows can share their frame, and some apps
                // omit geometry. Use only the exact AX state in that case.
                guard let handle, let frame else { return minimized ? .parked : .visible }
                guard let actual = ShelfWindow.frames(for: [pid], including: handle.id, offscreen: minimized)[handle]
                else { return .unknown }
                if minimized { return .parked }
                if actual == frame { return .visible }
                // Stage Manager keeps the AX frame unchanged. A real resize
                // updates both frames and must never be treated as a thumbnail.
                let reported = details(window).frame
                if reported == actual { return .visible }
                guard reported == frame else { return .unknown }
                return ShelfWindow.isThumbnail(actual, original: frame, screens: screens) ? .thumbnail : .unknown
            }
            return Self(pid: pid, app: app.localizedName ?? "App", name: title.isEmpty ? "Window \(index + 1)" : title,
                        icon: app.icon, position: position, move: { minimize in
                // The picker can stay open across full-screen switches, manual
                // minimizes, and application relaunches. Recheck at dispatch.
                guard supportsMove(), owner(app) == .visible else { return false }
                let current = position()
                guard minimize ? (current == .visible && (handle == nil || details(window).frame == frame)) : current.isParked
                else { return false }
                let result = AXUIElementSetAttributeValue(window, key, minimize ? kCFBooleanTrue : kCFBooleanFalse)
                // A timeout may have applied the change. Keep a handle until verified.
                return result == .success || result == .cannotComplete
            }, released: { app.isTerminated }, displayName: display)
        }
    }
}

/// A Stage Manager strip thumbnail can be reported as an unhidden window.
/// Geometry verifies the original handle. Only the held AX element is mutated.
struct ShelfWindow: Hashable {
    let pid: pid_t
    let id: CGWindowID
    typealias Sizes = [ShelfWindow: CGSize]

    static func match(pid: pid_t, frame: CGRect, frames: [Self: CGRect]) -> Self? {
        let matches = frames.filter { $0.key.pid == pid && $0.value == frame }
        return matches.count == 1 ? matches.first?.key : nil
    }

    static func isThumbnail(_ frame: CGRect, original: CGRect, screens: [ShelfItem.Display]) -> Bool {
        guard let top = screens.first?.frame.maxY, !frame.isEmpty,
              frame.width <= 240, frame.height <= 180,
              frame.width * frame.height < original.width * original.height * 0.8 else { return false }
        let center = CGPoint(x: original.midX, y: top - original.midY)
        let centerY = top - frame.midY
        return screens.contains { _, screen in
            // An auto-hidden strip may sit just beyond this screen, even
            // inside a neighboring display's coordinate range.
            guard screen.contains(center), centerY >= screen.minY, centerY <= screen.maxY else { return false }
            let inside = min(abs(screen.minX - frame.minX), abs(screen.maxX - frame.maxX))
            let outside = max(screen.minX - frame.maxX, frame.minX - screen.maxX)
            return inside <= 28 || (0...96).contains(outside)
        }
    }

    static func sizes(for pids: Set<pid_t>) -> Sizes { frames(for: pids).mapValues(\.size) }

    static func frames(for pids: Set<pid_t>, including id: CGWindowID? = nil, offscreen: Bool = false) -> [Self: CGRect] {
        let options: CGWindowListOption = id == nil ? .optionOnScreenOnly : .optionIncludingWindow
        guard !pids.isEmpty,
              let rows = CGWindowListCopyWindowInfo(options, id ?? kCGNullWindowID) as? [[String: Any]] else { return [:] }
        var result: [Self: CGRect] = [:]
        for row in rows {
            guard let pid = row[kCGWindowOwnerPID as String] as? pid_t, pids.contains(pid),
                  offscreen || row[kCGWindowIsOnscreen as String] as? Bool == true,
                  row[kCGWindowLayer as String] as? Int == 0,
                  let id = row[kCGWindowNumber as String] as? CGWindowID,
                  let bounds = row[kCGWindowBounds as String] as? [String: Any],
                  let frame = CGRect(dictionaryRepresentation: bounds as CFDictionary) else { continue }
            result[Self(pid: pid, id: id)] = frame
        }
        return result
    }

    static func thumbnails(before: Sizes, after: Sizes) -> Set<pid_t> {
        Set(after.compactMap { key, size in
            guard let prior = before[key], size.width > 0, size.height > 0,
                  size.width <= 128, size.height <= 128,
                  size.width * 2 < prior.width, size.height * 2 < prior.height else { return nil }
            return key.pid
        })
    }
}

/// Observe only while a group is tucked. A manual unhide or quit can
/// retire application handles without touching any user windows.
private final class ShelfNotifications {
    private let center = NSWorkspace.shared.notificationCenter
    private var tokens: [NSObjectProtocol] = []

    init(changed: @escaping @MainActor () -> Void) {
        for name in [NSWorkspace.didUnhideApplicationNotification, NSWorkspace.didTerminateApplicationNotification] {
            tokens.append(center.addObserver(forName: name, object: nil, queue: .main) { _ in
                Task { @MainActor in changed() }
            })
        }
    }

    deinit { for token in tokens { center.removeObserver(token) } }
}

@MainActor @Observable
final class WindowShelf {
    private(set) var parked: [ShelfItem] = []
    private(set) var busy = false
    var warning = ""
    @ObservationIgnored var availability: (Bool) -> Void = { _ in }
    @ObservationIgnored var canPark: (Set<pid_t>) -> Bool = { _ in true }
    @ObservationIgnored var mayResume: () -> Bool = { true }
    @ObservationIgnored private var awaitingPullOut = false
    @ObservationIgnored private var pending = Set<pid_t>()
    @ObservationIgnored private var notifications: ShelfNotifications?
    @ObservationIgnored private var needsReconcile = false
    @ObservationIgnored private var initialSizes: ShelfWindow.Sizes = [:]
    @ObservationIgnored private var stageCheck: Task<Void, Never>?
    private var stagedApps: [ShelfItem] = []

    var available: Bool { !busy && parked.isEmpty }
    var stagedAppName: String? { stagedApps.first?.app }

    /// Only an explicit click may switch Stage Manager groups. Revalidate
    /// the original process identity and never reopen a manually hidden app.
    func bringForward() {
        guard let item = stagedApps.first else { return }
        if item.position() == .visible, let app = item.wholeApp, !app.activate(options: []) {
            warning = "Select the app in Stage Manager."
            return
        }
        stagedApps.removeFirst()
        if stagedApps.isEmpty { warning = "" }
    }

    private func checkRestoredApps(_ apps: [ShelfItem]) {
        let before = initialSizes
        initialSizes = [:]
        guard !apps.isEmpty, !before.isEmpty else { return }
        let pids = Set(apps.map(\.pid))
        stageCheck = Task { [weak self] in
            // Let the system unhide animation settle without delaying desktop access.
            do { try await Task.sleep(for: .milliseconds(850)) } catch { return }
            let after = await Task.detached { ShelfWindow.sizes(for: pids) }.value
            guard !Task.isCancelled else { return }
            let small = ShelfWindow.thumbnails(before: before, after: after)
            let staged = apps.filter { small.contains($0.pid) && $0.position() == .visible }
            guard !staged.isEmpty else { return }
            self?.stagedApps = staged
            self?.warning = "App returned as a thumbnail."
            // A manually switched group can make this hint stale.
            do { try await Task.sleep(for: .seconds(30)) } catch { return }
            guard self?.stagedApps.isEmpty == false else { return }
            self?.stagedApps = []
            self?.warning = ""
        }
    }

    func overlaps(_ pids: Set<pid_t>) -> Bool {
        !pending.isDisjoint(with: pids) || parked.contains { pids.contains($0.pid) }
    }

    /// Serialize AX calls off the main thread. Poll observations, never retry
    /// the mutation. Bound the wait by elapsed time, including slow AX reads.
    nonisolated static func transition(_ items: [ShelfItem], parking: Bool,
                                       restoringOnQuit: Bool = false) -> (kept: [ShelfItem], failures: Int) {
        var kept: [ShelfItem] = []
        var failures = 0
        var seen = Set<UUID>()
        var restored = [ShelfItem]()
        let unique = items.filter { seen.insert($0.id).inserted }
        if parking {
            // Serial AX writes preserve ownership checks. Let the system
            // animate all submitted windows together. The Stage Manager strip
            // can take more than half a second under load.
            let sent = unique.filter { $0.position() == .visible && $0.move(true) }
            failures = unique.count - sent.count
            let deadline = ContinuousClock.now.advanced(by: .milliseconds(1200))
            for item in sent {
                let state = observe(item, until: deadline, target: { $0.isParked })
                // A submitted move can complete after the timeout. Retain
                // its original handle, but never claim a rejected preflight.
                if state != .gone { kept.append(item) }
                if !state.isParked { failures += 1 }
            }
            return (kept, failures)
        }

        // Restore one at a time because raising a staged window can
        // activate its application, unlike minimization.
        for item in unique {
            let before = item.position()
            if before == .gone || before == .visible { continue }
            if restoringOnQuit && before == .thumbnail { continue }
            guard before.isParked else {
                kept.append(item)
                failures += 1
                continue
            }
            _ = item.move(false)
            let deadline = ContinuousClock.now.advanced(by: .milliseconds(before == .thumbnail ? 1100 : 700))
            let after = observe(item, until: deadline, target: { $0 == .visible })
            if after == .gone { continue }
            if after != .visible {
                kept.append(item)
                failures += 1
            } else if before == .thumbnail { restored.append(item) }
        }
        // Restoring a later app can stage an earlier one again. Verify once
        // after the group settles. Never alternate focus by retrying moves.
        if restored.count > 1 {
            Thread.sleep(forTimeInterval: 0.35)
            for item in restored where item.position() == .thumbnail {
                kept.append(item)
                failures += 1
            }
        }
        return (kept, failures)
    }

    private nonisolated static func observe(_ item: ShelfItem, until deadline: ContinuousClock.Instant,
                                            target: (ShelfItem.Position) -> Bool) -> ShelfItem.Position {
        var state = item.position()
        while state != .gone && !target(state) && ContinuousClock.now < deadline {
            Thread.sleep(forTimeInterval: 0.04)
            state = item.position()
        }
        return state
    }

    func reconcile() {
        if awaitingPullOut { return }
        if busy { needsReconcile = true; return }
        let remaining = parked.filter { !$0.released() }
        guard parked.count != remaining.count else { return }
        if remaining.isEmpty && !mayResume() {
            // Keep the row actionable, but relinquish ownership. A later
            // manual hide belongs to the user and must never be undone.
            notifications = nil
            initialSizes = [:]
            awaitingPullOut = true
            warning = "Pull out to resume desktop control."
            return
        }
        parked = remaining
        if parked.isEmpty {
            notifications = nil
            initialSizes = [:]
            warning = ""
            availability(true)
        }
    }

    func change(_ selection: [ShelfItem]? = nil, restoringOnQuit: Bool = false) {
        guard !busy, selection == nil || parked.isEmpty else { return }
        if selection == nil && awaitingPullOut {
            awaitingPullOut = false
            parked = []
            warning = ""
            availability(true)
            return
        }
        let items = selection ?? parked
        guard !items.isEmpty else { return }
        stageCheck?.cancel()
        stagedApps = []
        let parking = selection != nil
        let pids = Set(items.map(\.pid))
        if parking && !canPark(pids) {
            warning = "Window group unavailable. Choose again."
            return
        }
        pending = pids
        busy = true
        warning = ""
        availability(false)
        if notifications == nil {
            notifications = ShelfNotifications { [weak self] in self?.reconcile() }
        }
        Task {
            let apps = items.filter { $0.wholeApp != nil }
            if parking {
                let owners = Set(apps.map(\.pid))
                initialSizes = owners.isEmpty ? [:] : await Task.detached { ShelfWindow.sizes(for: owners) }.value
            }
            let result = await Task.detached(priority: .userInitiated) {
                Self.transition(items, parking: parking, restoringOnQuit: restoringOnQuit)
            }.value
            parked = result.kept
            pending.removeAll()
            if result.failures > 0 {
                warning = parking ? "Some items couldn’t be minimized." : "Some items are still hidden. Retry Pull out."
            } else if !parking {
                checkRestoredApps(apps)
            }
            busy = false
            if parked.isEmpty { notifications = nil }
            availability(parked.isEmpty)
            if needsReconcile {
                needsReconcile = false
                reconcile()
            }
        }
    }
}
