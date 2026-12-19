import Foundation
import Testing
@testable import Infinite

@Test func oneOwnerAndCrashSafeReacquisition() throws {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: folder) }
    var owner = try InstanceLock(directory: folder)
    #expect(owner != nil)
    for _ in 0..<10 {
        #expect(try InstanceLock(directory: folder) == nil)
    }
    owner = nil
    #expect(try InstanceLock(directory: folder) != nil)
}

@Test func refuseRedirectedLock() throws {
    let manager = FileManager.default
    let folder = manager.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try manager.createDirectory(at: folder, withIntermediateDirectories: true)
    defer { try? manager.removeItem(at: folder) }
    try manager.createSymbolicLink(at: folder.appendingPathComponent("app.lock"),
                                   withDestinationURL: folder.appendingPathComponent("elsewhere"))
    #expect(throws: POSIXError.self) { try InstanceLock(directory: folder) }
}
