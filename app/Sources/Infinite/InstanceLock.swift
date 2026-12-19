import AppKit
import Darwin

/// One UI owner per user, including direct launches and renamed development
/// copies. Keep the inode even on quit. Unlinking a locked file lets another
/// process lock a different inode. The kernel unlocks on crash or exit.
final class InstanceLock {
    private let descriptor: Int32

    init?(directory: URL) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        let fd = open(directory.appendingPathComponent("app.lock").path,
                      O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard fd >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        while flock(fd, LOCK_EX | LOCK_NB) != 0 {
            let error = errno
            if error == EINTR { continue }
            close(fd)
            if error == EWOULDBLOCK { return nil }
            throw POSIXError(POSIXErrorCode(rawValue: error) ?? .EIO)
        }
        descriptor = fd
    }

    deinit { close(descriptor) }

    static func acquire() throws -> InstanceLock? {
        let support = try FileManager.default.url(for: .applicationSupportDirectory,
            in: .userDomainMask, appropriateFor: nil, create: true)
        guard let lock = try InstanceLock(directory: support.appendingPathComponent("Infinite")) else { return nil }
        // Older copies don't hold a lock. Leave a running session untouched.
        let legacy = NSRunningApplication.runningApplications(withBundleIdentifier: "dev.infinite.app")
            .contains { $0.processIdentifier != getpid() && $0.isFinishedLaunching && !$0.isTerminated }
        return legacy ? nil : lock
    }
}
