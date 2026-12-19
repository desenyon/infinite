import AppKit
import Carbon
import Security

// MARK: - Global hotkey (Carbon: no Accessibility permission needed, reports press and release)

final class Hotkey {
    var onDown: () -> Void = {}
    var onUp: () -> Void = {}
    private var ref: EventHotKeyRef?
    private var handler: EventHandlerRef?

    init?(keyCode: UInt32 = UInt32(kVK_Space), modifiers: UInt32 = UInt32(optionKey)) {
        var types = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, event, user in
            guard let event, let user else { return noErr }
            let hk = Unmanaged<Hotkey>.fromOpaque(user).takeUnretainedValue()
            if GetEventKind(event) == UInt32(kEventHotKeyPressed) { hk.onDown() } else { hk.onUp() }
            return noErr
        }, 2, &types, me, &handler)
        let id = EventHotKeyID(signature: OSType(0x494E_4654), id: 1)  // 'INFT'
        guard RegisterEventHotKey(keyCode, modifiers, id, GetApplicationEventTarget(), 0, &ref) == noErr else { return nil }
    }

    deinit {
        if let ref { UnregisterEventHotKey(ref) }
        if let handler { RemoveEventHandler(handler) }
    }
}

// MARK: - Keychain

enum Keychain {
    static let service = "dev.infinite.provider-keys"
    static let providers = ["anthropic", "openai", "openrouter", "vllm"]

    static func get(_ account: String) -> String? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account, kSecReturnData as String: true,
                                kSecMatchLimit as String: kSecMatchLimitOne]
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        let s = String(decoding: d, as: UTF8.self)
        return s.isEmpty ? nil : s
    }

    struct Operations {
        let update: (CFDictionary, CFDictionary) -> OSStatus
        let add: (CFDictionary) -> OSStatus
        let delete: (CFDictionary) -> OSStatus

        static let live = Operations(update: { SecItemUpdate($0, $1) },
                                     add: { SecItemAdd($0, nil) },
                                     delete: { SecItemDelete($0) })
    }

    @discardableResult
    static func set(_ account: String, _ value: String?, using operations: Operations = .live) -> Bool {
        let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                   kSecAttrAccount as String: account]
        guard let value else {
            let result = operations.delete(base as CFDictionary)
            return result == errSecSuccess || result == errSecItemNotFound
        }
        guard !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
        let data = Data(value.utf8)
        let update = operations.update(base as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        guard update == errSecItemNotFound else { return update == errSecSuccess }

        var add = base
        add[kSecValueData as String] = data
        add[kSecAttrLabel as String] = "Infinite — \(account) API key"
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return operations.add(add as CFDictionary) == errSecSuccess
    }

    /// Which providers have a stored key, without reading the secrets.
    static func providersWithKeys() -> Set<String> {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecReturnAttributes as String: true, kSecMatchLimit as String: kSecMatchLimitAll]
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let items = out as? [[String: Any]] else { return [] }
        return Set(items.compactMap { $0[kSecAttrAccount as String] as? String })
    }
}

// MARK: - Permissions

enum Permissions {
    static func requestAccessibility() {
        let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        if !AXIsProcessTrustedWithOptions(opts) {
            open("Privacy_Accessibility")
        }
    }

    static func requestScreen() {
        if !CGRequestScreenCaptureAccess() { open("Privacy_ScreenCapture") }
    }

    static func open(_ pane: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)") {
            NSWorkspace.shared.open(url)
        }
    }
}
