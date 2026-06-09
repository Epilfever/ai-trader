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

    func status(broker: String) async throws -> BotStatus {
        try await decode(BotStatus.self, args: baseArgs(broker: broker) + ["status", "--json"])
    }

    func runCycle(broker: String, execute: Bool, strategy: String) async throws -> CycleReport {
        var args = baseArgs(broker: broker) + ["run-cycle", "--json", "--strategy", strategy]
        if execute { args.append("--execute") }
        return try await decode(CycleReport.self, args: args)
    }

    func manualTicket(broker: String) async throws -> ManualTicketResponse {
        try await decode(ManualTicketResponse.self, args: baseArgs(broker: broker) + ["manual-ticket", "--json"])
    }

    func snapshot(broker: String) async throws {
        _ = try await run(args: baseArgs(broker: broker) + ["snapshot", "--json"])
    }

    func history(broker: String) async throws -> HistoryResponse {
        try await decode(HistoryResponse.self, args: baseArgs(broker: broker) + ["history", "--json"])
    }

    func backtest(
        broker: String,
        dataRange: String,
        rebalanceEveryDays: Int
    ) async throws -> BacktestResult {
        let args = baseArgs(broker: broker) + [
            "backtest", "--json",
            "--data-range", dataRange,
            "--rebalance-every-days", "\(rebalanceEveryDays)",
        ]
        return try await decode(BacktestResult.self, args: args)
    }

    func behavior(broker: String) async throws -> AIBehaviorResponse {
        try await decode(AIBehaviorResponse.self, args: baseArgs(broker: broker) + ["behavior", "--json"])
    }

    func updateBehavior(_ behavior: AIBehaviorSettings, broker: String) async throws -> AIBehaviorResponse {
        let encoder = JSONEncoder()
        let data = try encoder.encode(behavior)
        guard let payload = String(data: data, encoding: .utf8) else {
            throw PythonBridgeError.emptyOutput
        }
        return try await decode(
            AIBehaviorResponse.self,
            args: baseArgs(broker: broker) + ["behavior", "--json", "--set-json", payload]
        )
    }

    func daemonEvents(
        broker: String,
        execute: Bool,
        strategy: String,
        intervalSeconds: Int,
        autoMode: String,
        settings: SmartAutoLaunchSettings? = nil,
        dryRunScheduler: Bool = false,
        onEvent: @escaping @Sendable (DaemonEvent) async -> Void
    ) async throws {
        var args = baseArgs(broker: broker) + [
            "daemon",
            "--json-events",
            "--strategy",
            strategy,
            "--interval-seconds",
            "\(intervalSeconds)",
            "--auto-mode",
            autoMode,
        ]
        if execute { args.append("--execute") }
        if dryRunScheduler { args.append("--dry-run-scheduler") }
        if let settings {
            args.append(contentsOf: settings.cliArgs)
        }
        let process = makeProcess(args: args)
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        try process.run()
        for try await line in pipe.fileHandleForReading.bytes.lines {
            guard let data = line.data(using: .utf8) else { continue }
            if let event = try? JSONDecoder().decode(DaemonEvent.self, from: data) {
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

    func baseArgs(broker: String) -> [String] {
        [
            "-m",
            "tradebot.cli",
            "--config",
            "configs/example.toml",
            "--broker",
            broker,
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
        if args.contains("run-cycle") { return 180 }
        // Backtests fetch multiple symbols' multi-year history over the network.
        if args.contains("backtest") { return 120 }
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
            "OPENCODE_BIN",
            "OPENCODE_ATTACH_URL",
            "OPENAI_API_KEY",
            "ALPACA_API_KEY",
            "ALPACA_SECRET_KEY",
        ] {
            if let value = existing[key], !value.isEmpty {
                environment[key] = value
            }
        }
        let searchPaths = executableSearchPaths(existing: existing)
        environment["PATH"] = mergePath(existing["PATH"], with: searchPaths)
        if environment["OPENCODE_BIN"] == nil,
           let opencodeURL = findExecutable(named: "opencode", searchPaths: searchPaths) {
            environment["OPENCODE_BIN"] = opencodeURL.path
        }
        environment["TRADEBOT_SKIP_OPENCODE_MODEL_CHECK"] = "1"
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
        let fileManager = FileManager.default
        let home = fileManager.homeDirectoryForCurrentUser
        return [
            home.appendingPathComponent("Documents/Projects/AI/ai trader", isDirectory: true),
            home.appendingPathComponent("Documents/ai trader", isDirectory: true),
            home.appendingPathComponent("ai trader", isDirectory: true),
        ]
    }

    private static func executableSearchPaths(existing: [String: String]) -> [String] {
        let fileManager = FileManager.default
        let home = fileManager.homeDirectoryForCurrentUser
        var paths = splitPath(existing["PATH"])
        paths.append(contentsOf: [
            home.appendingPathComponent(".local/bin").path,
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

struct SmartAutoLaunchSettings {
    var openDelayMinutes: Int
    var minCycleMinutes: Int
    var maxCycleMinutes: Int
    var middayMinCycleMinutes: Int
    var closingNewRiskCutoff: String
    var errorCooldownMinutes: Int
    var rejectionCooldownMinutes: Int
    var triggerSensitivity: String

    var cliArgs: [String] {
        [
            "--open-delay-minutes", "\(openDelayMinutes)",
            "--min-cycle-minutes", "\(minCycleMinutes)",
            "--max-cycle-minutes", "\(maxCycleMinutes)",
            "--midday-min-cycle-minutes", "\(middayMinCycleMinutes)",
            "--closing-new-risk-cutoff", closingNewRiskCutoff,
            "--error-cooldown-minutes", "\(errorCooldownMinutes)",
            "--rejection-cooldown-minutes", "\(rejectionCooldownMinutes)",
            "--trigger-sensitivity", triggerSensitivity,
        ]
    }
}
