import Foundation
import Security
import Testing
@testable import Infinite

@Test func settingsKeysUpdateWithoutDeletion() {
    var calls: [String] = []
    var updateStatus = errSecAuthFailed
    let ops = Keychain.Operations(
        update: { _, _ in calls.append("update"); return updateStatus },
        add: { _ in calls.append("add"); return errSecSuccess },
        delete: { _ in calls.append("delete"); return errSecUserCanceled }
    )
    #expect(!Keychain.set("example", "value", using: ops))
    #expect(calls == ["update"])
    calls.removeAll()
    updateStatus = errSecSuccess
    #expect(Keychain.set("example", "value", using: ops))
    #expect(calls == ["update"])
    calls.removeAll()
    updateStatus = errSecItemNotFound
    #expect(Keychain.set("example", "value", using: ops))
    #expect(calls == ["update", "add"])
    calls.removeAll()
    #expect(!Keychain.set("example", "  ", using: ops))
    #expect(calls.isEmpty)
    #expect(!Keychain.set("example", nil, using: ops))
    #expect(calls == ["delete"])
}

@MainActor @Test func settingsKeepLastBudgetOnInvalidEdits() throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    let drafts = Drafts()
    drafts.updateBudget(" 0.005 ", defaults: defaults)
    #expect(defaults.double(forKey: "maxCost") == 0.005)
    for invalid in ["NaN", "Infinity", "-1", "0", "$2", "1..2", ".", "3,15"] {
        drafts.updateBudget(invalid, defaults: defaults)
        #expect(defaults.double(forKey: "maxCost") == 0.005)
        #expect(drafts.maxCost == invalid)
    }
    drafts.updateBudget("", defaults: defaults)
    #expect(defaults.double(forKey: "maxCost") == 0)
}

@MainActor @Test func settingsClearUnsavedKeys() {
    let drafts = Drafts()
    #expect(drafts.page == .voice)
    drafts.keys["example"] = "text"
    drafts.keyErrors["example"] = "Try again"
    drafts.clearKeys()
    #expect(drafts.keys.isEmpty)
    #expect(drafts.keyErrors.isEmpty)
}

@MainActor private final class SettingsInput: VoiceInput {
    var segment: (String, Bool) -> Void = { _, _ in }
    var level: (Double) -> Void = { _ in }
    var ended: (Error?) -> Void = { _ in }
    func start(background: Bool, preferDictation: Bool) async throws {}
    func finish() {}
    func cancel() {}
}

@MainActor @Test func settingsRearmOnlyAfterGrantAndOptIn() throws {
    let suite = UUID().uuidString
    let defaults = try #require(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var inputs = 0
    let voice = Voice(defaults: defaults) {
        inputs += 1
        return SettingsInput()
    }
    defer { voice.shutdown() }
    Drafts.resumeAfterGrant(previous: false, granted: true, voice: voice)
    #expect(!voice.enabled && inputs == 0)
    defaults.set(true, forKey: "handsFree")
    Drafts.resumeAfterGrant(previous: true, granted: true, voice: voice)
    Drafts.resumeAfterGrant(previous: false, granted: false, voice: voice)
    #expect(!voice.enabled && inputs == 0)
    Drafts.resumeAfterGrant(previous: false, granted: true, voice: voice)
    Drafts.resumeAfterGrant(previous: false, granted: true, voice: voice)
    #expect(voice.enabled && inputs == 1)
}
