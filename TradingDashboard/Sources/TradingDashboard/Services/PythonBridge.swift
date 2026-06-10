import Foundation

enum PythonBridgeError: Error, LocalizedError {
    case rootNotFound
    case pythonNotFound
    case nonZeroExit(String)
    case emptyOutput

    var errorDescription: String? {
        switch self {
        case .rootNotFound:
            return "Could not locate the tradebot project root."
        case .pythonNotFound:
            return "Could not find a Python 3.11+ interpreter for the tradebot engine."
        case .nonZeroExit(let message):
            return message
        case .emptyOutput:
            return "Python command produced no output."
        }
    }
}

/// Shells into the Python CLI (`tradebot.cli`), which in turn drives the
/// headless Claude Code session that talks to the Robinhood MCP.
struct PythonBridge {
    var root: URL
    var pythonExecutable: URL

    init(root: URL? = nil) throws {
        if let root {
            self.root = root
        } else if let discovered = Self.discoverRoot() {
            self.root = discovered
        } else {
            throw PythonBridgeError.rootNotFound
        }
        guard let pythonExecutable = Self.discoverPythonExecutable() else {
            throw PythonBridgeError.pythonNotFound
        }
        self.pythonExecutable = pythonExecutable
    }

    func status() async throws -> AgentStatus {
        try await decode(AgentStatus.self, args: baseArgs() + ["status", "--json"])
    }

    func runCycle(mode: String?) async throws -> AgentDecision {
        var args = baseArgs() + ["run", "--json"]
        if let mode { args.append(contentsOf: ["--mode", mode]) }
        return try await decode(AgentDecision.self, args: args)
    }

    func history(limit: Int = 30) async throws -> AgentHistoryResponse {
        try await decode(
            AgentHistoryResponse.self,
            args: baseArgs() + ["history", "--json", "--limit", "\(limit)"]
        )
    }

    func equity() async throws -> AgentEquityResponse {
        try await decode(AgentEquityResponse.self, args: baseArgs() + ["equity", "--json"])
    }

    func daemonEvents(
        mode: String?,
        intervalMinutes: Int,
        onEvent: @escaping @Sendable (AgentDaemonEvent) async -> Void
    ) async throws {
        var args = baseArgs() + [
            "daemon",
            "--json-events",
            "--interval-minutes",
            "\(intervalMinutes)",
        ]
        if let mode { args.append(contentsOf: ["--mode", mode]) }
        let process = makeProcess(args: args)
        let pipe = Pipe()
        process.standardOutput = pipe
        // Share the stdout pipe: an unread stderr pipe can fill and deadlock
        // the daemon; the JSON decoder below simply skips non-JSON lines.
        process.standardError = pipe
        try process.run()
        defer {
            if process.isRunning { process.terminate() }
        }
        for try await line in pipe.fileHandleForReading.bytes.lines {
            guard let data = line.data(using: .utf8) else { continue }
            if let event = try? JSONDecoder().decode(AgentDaemonEvent.self, from: data) {
                await onEvent(event)
            }
            if Task.isCancelled {
                process.terminate()
                return
            }
        }
    }

    func decode<T: Decodable>(_ type: T.Type, args: [String]) async throws -> T {
        let data = try await run(args: args)
        return try JSONDecoder().decode(T.self, from: data)
    }

    func run(args: [String]) async throws -> Data {
        try await Task.detached(priority: .userInitiated) {
            let process = makeProcess(args: args)
            let timeoutSeconds = Self.commandTimeoutSeconds(for: args)
            let stdoutURL = FileManager.default.temporaryDirectory
                .appendingPathComponent("tradebot-stdout-\(UUID().uuidString).json")
            let stderrURL = FileManager.default.temporaryDirectory
                .appendingPathComponent("tradebot-stderr-\(UUID().uuidString).log")
            FileManager.default.createFile(atPath: stdoutURL.path, contents: nil)
            FileManager.default.createFile(atPath: stderrURL.path, contents: nil)
            defer {
                try? FileManager.default.removeItem(at: stdoutURL)
                try? FileManager.default.removeItem(at: stderrURL)
            }
            let stdoutHandle = try FileHandle(forWritingTo: stdoutURL)
            let stderrHandle = try FileHandle(forWritingTo: stderrURL)
            process.standardOutput = stdoutHandle
            process.standardError = stderrHandle
            let finished = DispatchSemaphore(value: 0)
            process.terminationHandler = { _ in
                finished.signal()
            }
            try process.run()
            if !Self.waitForTermination(finished, timeoutSeconds: timeoutSeconds) {
                process.terminate()
                _ = Self.waitForTermination(finished, timeoutSeconds: 2)
                try? stdoutHandle.close()
                try? stderrHandle.close()
                throw PythonBridgeError.nonZeroExit(
                    "Python command timed out after \(timeoutSeconds)s: \(Self.commandSummary(args))"
                )
            }
            try? stdoutHandle.close()
            try? stderrHandle.close()
            let stdout = try Data(contentsOf: stdoutURL)
            let stderr = try Data(contentsOf: stderrURL)
            if process.terminationStatus != 0 {
                let message = Self.failureMessage(stdout: stdout, stderr: stderr)
                throw PythonBridgeError.nonZeroExit(message)
            }
            guard !stdout.isEmpty else {
                throw PythonBridgeError.emptyOutput
            }
            return stdout
        }.value
    }

    func baseArgs() -> [String] {
        [
            "-m",
            "tradebot.cli",
            "--config",
            "configs/example.toml",
        ]
    }

    private func makeProcess(args: [String]) -> Process {
        let process = Process()
        process.currentDirectoryURL = root
        process.executableURL = pythonExecutable
        process.arguments = args
        process.environment = Self.tradebotEnvironment()
        return process
    }

    private static func failureMessage(stdout: Data, stderr: Data) -> String {
        if let error = jsonErrorMessage(from: stdout) {
            return compactMessage(error)
        }
        if let error = jsonErrorMessage(from: stderr) {
            return compactMessage(error)
        }
        let raw = String(data: stderr + stdout, encoding: .utf8) ?? "Command failed"
        return compactMessage(raw)
    }

    private static func jsonErrorMessage(from data: Data) -> String? {
        guard !data.isEmpty,
              let object = try? JSONSerialization.jsonObject(with: data),
              let payload = object as? [String: Any],
              let error = payload["error"] as? String,
              !error.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return nil
        }
        return error
    }

    private static func compactMessage(_ message: String, limit: Int = 420) -> String {
        let lines = message
            .replacingOccurrences(of: "\u{0}", with: "")
            .components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        let compacted = lines.prefix(4).joined(separator: "\n")
        guard compacted.count > limit else { return compacted.isEmpty ? "Command failed" : compacted }
        let end = compacted.index(compacted.startIndex, offsetBy: limit)
        return compacted[..<end].trimmingCharacters(in: .whitespacesAndNewlines) + "..."
    }

    private static func commandTimeoutSeconds(for args: [String]) -> Int {
        // A full agent cycle is a headless Claude Code session doing real
        // research; give it the same ceiling as the Python-side timeout.
        if args.contains("run") { return 1800 }
        return 30
    }

    private static func waitForTermination(_ semaphore: DispatchSemaphore, timeoutSeconds: Int) -> Bool {
        semaphore.wait(timeout: .now() + .seconds(timeoutSeconds)) == .success
    }

    private static func commandSummary(_ args: [String], limit: Int = 180) -> String {
        let summary = args.joined(separator: " ")
        guard summary.count > limit else { return summary }
        let end = summary.index(summary.startIndex, offsetBy: limit)
        return summary[..<end].trimmingCharacters(in: .whitespacesAndNewlines) + "..."
    }

    static func tradebotEnvironment(existing: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        var environment: [String: String] = [:]
        for key in [
            "HOME",
            "USER",
            "LOGNAME",
            "TMPDIR",
            "SHELL",
            "LANG",
            "LC_CTYPE",
            "TRADEBOT_ROOT",
            "TRADEBOT_PYTHON",
            "CLAUDE_BIN",
            "ROBINHOOD_AGENT_ACCOUNT",
        ] {
            if let value = existing[key], !value.isEmpty {
                environment[key] = value
            }
        }
        let searchPaths = executableSearchPaths(existing: existing)
        environment["PATH"] = mergePath(existing["PATH"], with: searchPaths)
        // The agent shells out to the Claude Code CLI; resolve it explicitly
        // because a Finder-launched app starts with a bare PATH.
        if environment["CLAUDE_BIN"] == nil,
           let claudeURL = findExecutable(named: "claude", searchPaths: searchPaths) {
            environment["CLAUDE_BIN"] = claudeURL.path
        }
        return environment
    }

    static func discoverPythonExecutable() -> URL? {
        let environment = ProcessInfo.processInfo.environment
        let candidates = [
            environment["TRADEBOT_PYTHON"],
            "/opt/anaconda3/bin/python",
            "/opt/anaconda3/bin/python3.12",
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ]
        for candidate in candidates.compactMap({ $0 }) {
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return URL(fileURLWithPath: candidate)
            }
        }
        return nil
    }

    static func discoverRoot() -> URL? {
        let environment = ProcessInfo.processInfo.environment
        if let envRoot = environment["TRADEBOT_ROOT"] {
            let url = URL(fileURLWithPath: envRoot)
            if FileManager.default.fileExists(atPath: url.appendingPathComponent("tradebot/cli.py").path) {
                return url
            }
        }

        var candidates: [URL] = [
            URL(fileURLWithPath: FileManager.default.currentDirectoryPath),
            URL(fileURLWithPath: #filePath),
            Bundle.main.bundleURL,
        ]
        if let executableURL = Bundle.main.executableURL {
            candidates.append(executableURL)
        }
        if let resourceURL = Bundle.main.resourceURL {
            candidates.append(resourceURL)
        }
        candidates.append(contentsOf: likelyDevelopmentRoots())

        for candidate in candidates {
            var url = candidate.hasDirectoryPath ? candidate : candidate.deletingLastPathComponent()
            for _ in 0..<12 {
                if FileManager.default.fileExists(atPath: url.appendingPathComponent("tradebot/cli.py").path) {
                    return url
                }
                if url.path == "/" { break }
                url.deleteLastPathComponent()
            }
        }
        return nil
    }

    static func likelyDevelopmentRoots() -> [URL] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        return [
            home.appendingPathComponent("Documents/Projects/AI/ai-trader-claude", isDirectory: true),
        ]
    }

    private static func executableSearchPaths(existing: [String: String]) -> [String] {
        let fileManager = FileManager.default
        let home = fileManager.homeDirectoryForCurrentUser
        var paths = splitPath(existing["PATH"])
        paths.append(contentsOf: [
            home.appendingPathComponent(".local/bin").path,
            home.appendingPathComponent(".claude/local").path,
            home.appendingPathComponent(".bun/bin").path,
            "/opt/homebrew/bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ])
        paths.append(contentsOf: nvmNodeBinPaths(home: home))
        return uniqueExistingDirectories(paths, fileManager: fileManager)
    }

    private static func nvmNodeBinPaths(home: URL) -> [String] {
        let versionsURL = home.appendingPathComponent(".nvm/versions/node", isDirectory: true)
        guard let versions = try? FileManager.default.contentsOfDirectory(
            at: versionsURL,
            includingPropertiesForKeys: [.isDirectoryKey],
            options: [.skipsHiddenFiles]
        ) else {
            return []
        }
        return versions
            .filter { url in
                (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
            }
            .sorted { lhs, rhs in
                lhs.lastPathComponent.localizedStandardCompare(rhs.lastPathComponent) == .orderedDescending
            }
            .map { $0.appendingPathComponent("bin", isDirectory: true).path }
    }

    private static func splitPath(_ path: String?) -> [String] {
        path?.split(separator: ":").map(String.init) ?? []
    }

    private static func mergePath(_ existing: String?, with additions: [String]) -> String {
        uniqueExistingDirectories(splitPath(existing) + additions, fileManager: FileManager.default)
            .joined(separator: ":")
    }

    private static func uniqueExistingDirectories(
        _ paths: [String],
        fileManager: FileManager
    ) -> [String] {
        var seen = Set<String>()
        return paths.filter { path in
            var isDirectory: ObjCBool = false
            guard !path.isEmpty,
                  fileManager.fileExists(atPath: path, isDirectory: &isDirectory),
                  isDirectory.boolValue,
                  seen.insert(path).inserted else {
                return false
            }
            return true
        }
    }

    private static func findExecutable(named name: String, searchPaths: [String]) -> URL? {
        let fileManager = FileManager.default
        for path in searchPaths {
            let url = URL(fileURLWithPath: path).appendingPathComponent(name)
            if fileManager.isExecutableFile(atPath: url.path) {
                return url
            }
        }
        return nil
    }
}
