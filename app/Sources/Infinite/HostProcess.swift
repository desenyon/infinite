import Foundation

/// Owns the `infinite host` child process and speaks its JSON-lines protocol.
/// No sockets: the agent lives and dies with the app.
final class HostProcess {
    var onMessage: (([String: Any]) -> Void)?
    var onExit: ((Int32, String) -> Void)?

    private var proc: Process?
    private var input: FileHandle?
    private var buffer = Data()
    private var stderrTail = ""
    private let io = DispatchQueue(label: "dev.infinite.host.io")

    enum LaunchError: LocalizedError {
        case notFound
        var errorDescription: String? {
            "Couldn't find the infinite backend. Install it (pip install -e .) or set its path in Settings."
        }
    }

    var isRunning: Bool { proc?.isRunning ?? false }

    /// Search order: $INFINITE_BIN, Settings override, path baked in at build time, common installs.
    static func locate() -> URL? {
        let env = ProcessInfo.processInfo.environment
        var c: [String] = []
        if let p = env["INFINITE_BIN"] { c.append(p) }
        if let p = UserDefaults.standard.string(forKey: "backendPath"), !p.isEmpty { c.append(p) }
        if let resources = Bundle.main.resourceURL {
            c.append(resources.appendingPathComponent("runtime/infinite").path)
        }
        if let p = Bundle.main.object(forInfoDictionaryKey: "InfiniteBackend") as? String, !p.isEmpty { c.append(p) }
        let home = NSHomeDirectory()
        c += ["\(home)/Developer/Infinite/.venv/bin/infinite", "\(home)/.local/bin/infinite",
              "/opt/homebrew/bin/infinite", "/usr/local/bin/infinite"]
        for raw in c {
            let p = (raw as NSString).expandingTildeInPath
            if FileManager.default.isExecutableFile(atPath: p) { return URL(fileURLWithPath: p) }
        }
        return nil
    }

    func start(environment: [String: String]) throws {
        guard let bin = Self.locate() else { throw LaunchError.notFound }
        let p = Process()
        p.executableURL = bin
        p.arguments = ["host"]
        var env = ProcessInfo.processInfo.environment.merging(environment) { _, new in new }
        env["PYTHONUNBUFFERED"] = "1"
        env["NO_COLOR"] = "1"
        p.environment = env
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())

        let inPipe = Pipe(), outPipe = Pipe(), errPipe = Pipe()
        p.standardInput = inPipe
        p.standardOutput = outPipe
        p.standardError = errPipe
        buffer.removeAll()
        stderrTail = ""

        outPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard let self else { return }
            if d.isEmpty { h.readabilityHandler = nil; return }
            self.io.async { self.consume(d) }
        }
        errPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard let self else { return }
            if d.isEmpty { h.readabilityHandler = nil; return }
            let s = String(decoding: d, as: UTF8.self)
            self.io.async { self.stderrTail = String((self.stderrTail + s).suffix(2000)) }
        }
        p.terminationHandler = { [weak self] proc in
            guard let self else { return }
            self.io.async {
                let tail = self.stderrTail
                DispatchQueue.main.async { self.onExit?(proc.terminationStatus, tail) }
            }
        }
        try p.run()
        proc = p
        input = inPipe.fileHandleForWriting
    }

    private func consume(_ d: Data) {
        buffer.append(d)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer.subdata(in: buffer.startIndex..<nl)
            buffer.removeSubrange(buffer.startIndex...nl)
            // A login shell or library may print noise: anything that isn't a JSON object is skipped.
            guard line.first == UInt8(ascii: "{"),
                  let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any] else { continue }
            DispatchQueue.main.async { self.onMessage?(obj) }
        }
    }

    func send(_ msg: [String: Any]) {
        guard var data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        data.append(0x0A)
        io.async { [weak self] in try? self?.input?.write(contentsOf: data) }
    }

    func stop() {
        send(["type": "quit"])
        let p = proc
        DispatchQueue.global().asyncAfter(deadline: .now() + 1.5) {
            if p?.isRunning == true { p?.terminate() }
        }
        proc = nil
    }
}

/// GUI apps don't see the user's shell environment. Read PATH and provider keys from a login shell once,
/// so tools like rg/brew resolve and keys exported in ~/.zshrc just work.
enum ShellEnvironment {
    static func load(timeout: TimeInterval = 3) -> [String: String] {
        let shell = ProcessInfo.processInfo.environment["SHELL"] ?? "/bin/zsh"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: shell)
        p.arguments = ["-ilc", "printf '\\n__INFINITE_ENV__\\n'; env"]
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        p.standardInput = FileHandle.nullDevice
        do { try p.run() } catch { return [:] }
        let deadline = Date().addingTimeInterval(timeout)
        DispatchQueue.global().async {
            while p.isRunning && Date() < deadline { usleep(20_000) }
            if p.isRunning { p.terminate() }
        }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        let text = String(decoding: data, as: UTF8.self)
        guard let r = text.range(of: "__INFINITE_ENV__\n") else { return [:] }
        var env: [String: String] = [:]
        for line in text[r.upperBound...].split(separator: "\n") {
            guard let eq = line.firstIndex(of: "=") else { continue }
            let k = String(line[..<eq]), v = String(line[line.index(after: eq)...])
            if k == "PATH" || k.hasSuffix("_API_KEY") || k.hasPrefix("INFINITE_") || k == "LANG" {
                env[k] = v
            }
        }
        return env
    }
}
