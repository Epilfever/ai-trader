import Foundation
import SwiftUI

@MainActor
final class DashboardStore: ObservableObject {
    @AppStorage("tradebot.broker") var broker: String = "simulated"
    @AppStorage("tradebot.executionLocked") var executionLocked: Bool = false
    @AppStorage("tradebot.aiStrategy") var aiStrategy: String = "ai"
    @AppStorage("tradebot.autonomousIntervalSeconds") var autonomousIntervalSeconds: Int = 300
    @AppStorage("tradebot.autonomousMode") var autonomousMode: String = "smart"
    @AppStorage("tradebot.openDelayMinutes") var openDelayMinutes: Int = 10
    @AppStorage("tradebot.minCycleMinutes") var minCycleMinutes: Int = 5
    @AppStorage("tradebot.maxCycleMinutes") var maxCycleMinutes: Int = 45
    @AppStorage("tradebot.middayMinCycleMinutes") var middayMinCycleMinutes: Int = 20
    @AppStorage("tradebot.closingNewRiskCutoff") var closingNewRiskCutoff: String = "15:45"
    @AppStorage("tradebot.errorCooldownMinutes") var errorCooldownMinutes: Int = 10
    @AppStorage("tradebot.rejectionCooldownMinutes") var rejectionCooldownMinutes: Int = 15
    @AppStorage("tradebot.triggerSensitivity") var triggerSensitivity: String = "balanced"
    @AppStorage("tradebot.autoStartAutonomous") var autoStartAutonomous: Bool = false

    @AppStorage("tradebot.backtestRange") var backtestRange: String = "2y"
    @AppStorage("tradebot.backtestRebalanceDays") var backtestRebalanceDays: Int = 5

    @Published var status: BotStatus?
    @Published var history: HistoryResponse?
    @Published var latestReport: CycleReport?
    @Published var latestAIReport: CycleReport?
    @Published var backtest: BacktestResult?
    @Published var backtestRunning = false
    @Published var aiBehavior: AIBehaviorSettings = .yoloDefault
    @Published var manualTicketPath: String?
    @Published var activityLog: [String] = []
    @Published var errorMessage: String?
    @Published var isBusy = false
    @Published var daemonRunning = false
    @Published var schedulerDecision: String?
    @Published var schedulerReason: String?
    @Published var schedulerNextCheckAt: String?
    @Published var schedulerWindow: String?
    @Published var schedulerTriggerScore: Double?

    private var daemonTask: Task<Void, Never>?
    private var didBootstrap = false

    var bridge: PythonBridge? {
        try? PythonBridge()
    }

    /// The execution mode the app is currently operating in. This drives the
    /// always-visible safety banner so the user is never unsure whether an
    /// action can touch real money.
    var tradingMode: TradingMode {
        if broker == "simulated" { return .simulated }
        // broker == "alpaca": paper unless the status explicitly reports a
        // live (non-paper-only) account. The dashboard never sends live acks,
        // so this is paper in practice, but we surface live if the engine says so.
        if let status, status.paperOnly == false { return .live }
        return .paper
    }

    var statusLine: String {
        if executionLocked { return "Locked" }
        if daemonRunning { return autonomousMode == "smart" ? "Smart Auto running" : "Autonomous running every \(intervalLabel)" }
        if let status {
            return status.brokerReady ? "\(status.broker) ready" : "\(status.broker) blocked"
        }
        return "Not checked"
    }

    var intervalLabel: String {
        if autonomousMode == "smart" {
            return "\(minCycleMinutes)-\(maxCycleMinutes)m"
        }
        if autonomousIntervalSeconds < 60 {
            return "\(autonomousIntervalSeconds)s"
        }
        if autonomousIntervalSeconds % 60 == 0 {
            return "\(autonomousIntervalSeconds / 60)m"
        }
        return "\(autonomousIntervalSeconds)s"
    }

    var menuBarSystemImage: String {
        if executionLocked { return "lock.fill" }
        if daemonRunning { return "bolt.circle.fill" }
        if status?.brokerReady == true { return "chart.line.uptrend.xyaxis.circle" }
        return "exclamationmark.triangle"
    }

    func bootstrap() async {
        guard !didBootstrap else { return }
        didBootstrap = true
        await refreshAll()
        if autoStartAutonomous && !executionLocked {
            startAutonomousMode()
        }
    }

    func refreshAll() async {
        await perform("Refresh") {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            status = try await bridge.status(broker: broker)
            if let behavior = status?.aiBehavior {
                aiBehavior = behavior
            }
            history = try? await bridge.history(broker: broker)
            latestReport = status?.lastCycle
            latestAIReport = status?.latestAICycle
        }
    }

    func saveAIBehavior(_ behavior: AIBehaviorSettings) async {
        await perform("Save AI behavior") {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            let response = try await bridge.updateBehavior(behavior, broker: broker)
            aiBehavior = response.behavior
            status = try? await bridge.status(broker: broker)
            append("AI behavior saved to \(response.path).")
        }
    }

    func runDryCycle() async {
        await runCycle(execute: false, strategy: "rebalance", label: "Dry run")
    }

    func runPaperCycle() async {
        guard !executionLocked else {
            append("Paper execution blocked by kill switch.")
            return
        }
        await runCycle(execute: true, strategy: "rebalance", label: "Paper execute")
    }

    func runAICycle() async {
        guard !executionLocked else {
            append("AI execution blocked by kill switch.")
            return
        }
        await runCycle(execute: true, strategy: aiStrategy, label: "AI paper execute")
    }

    func runAIDryCycle() async {
        await runCycle(execute: false, strategy: aiStrategy, label: "AI dry run")
    }

    func generateManualTicket() async {
        await perform("Manual ticket") {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            let response = try await bridge.manualTicket(broker: broker)
            manualTicketPath = response.path
            latestReport = response.report
            append("Manual ticket written to \(response.path)")
        }
    }

    func runBacktest() async {
        guard !backtestRunning else { return }
        backtestRunning = true
        errorMessage = nil
        append("Backtest started: \(backtestRange) range, rebalance every \(backtestRebalanceDays)d.")
        defer { backtestRunning = false }
        do {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            let result = try await bridge.backtest(
                broker: broker,
                dataRange: backtestRange,
                rebalanceEveryDays: backtestRebalanceDays
            )
            backtest = result
            let totalReturn = result.metrics.totalReturn.map { String(format: "%+.2f%%", $0 * 100) } ?? "n/a"
            append("Backtest complete: \(result.symbols.joined(separator: ",")) \(totalReturn) over \(result.metrics.tradingDays ?? 0) days.")
        } catch {
            errorMessage = error.localizedDescription
            append("Backtest failed: \(error.localizedDescription)")
        }
    }

    func recordSnapshot() async {
        await perform("Snapshot") {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            try await bridge.snapshot(broker: broker)
            history = try await bridge.history(broker: broker)
            append("Snapshot recorded.")
        }
    }

    func startAutonomousMode() {
        startDaemon(strategy: aiStrategy, intervalSeconds: autonomousIntervalSeconds, autoMode: autonomousMode)
    }

    func startDaemon(strategy: String? = nil, intervalSeconds: Int? = nil, autoMode: String? = nil) {
        guard !daemonRunning else { return }
        guard !executionLocked else {
            append("Autonomous mode blocked by kill switch.")
            return
        }
        guard let bridge else {
            errorMessage = PythonBridgeError.rootNotFound.localizedDescription
            return
        }
        let daemonStrategy = strategy ?? aiStrategy
        let daemonInterval = max(15, intervalSeconds ?? autonomousIntervalSeconds)
        let daemonAutoMode = autoMode ?? autonomousMode
        let launchSettings = smartAutoLaunchSettings
        daemonRunning = true
        let cadence = daemonAutoMode == "smart" ? "Smart Auto hybrid schedule" : "every \(formatInterval(daemonInterval))"
        append("Autonomous mode started: \(daemonStrategy) paper execution \(cadence).")
        daemonTask = Task { [broker, daemonStrategy, daemonInterval, daemonAutoMode, launchSettings] in
            do {
                try await bridge.daemonEvents(
                    broker: broker,
                    execute: true,
                    strategy: daemonStrategy,
                    intervalSeconds: daemonInterval,
                    autoMode: daemonAutoMode,
                    settings: launchSettings
                ) { event in
                    await MainActor.run {
                        if event.event == "scheduler" {
                            self.schedulerDecision = event.decision
                            self.schedulerReason = event.reason
                            self.schedulerNextCheckAt = event.nextCheckAt
                            self.schedulerWindow = event.window
                            self.schedulerTriggerScore = event.triggerScore
                            self.append("Scheduler \(event.decision ?? "update"): \(event.reason ?? "no reason").")
                        }
                        if let report = event.report {
                            self.latestReport = report
                            if report.strategy == "ai" {
                                self.latestAIReport = report
                            }
                            if let model = report.aiTelemetry?.model {
                                self.append("AI model used: \(model)\(report.aiTelemetry?.fallbackUsed == true ? " fallback" : "").")
                            }
                            Task {
                                await self.refreshAll()
                            }
                            self.append("Autonomous cycle \(event.cycle ?? 0): \(report.proposed.count) proposed, \(report.orders.count) submitted, \(report.rejected.count) rejected.")
                        }
                        if let error = event.error {
                            self.errorMessage = error
                            self.append("Autonomous error: \(error)")
                        }
                    }
                }
            } catch {
                await MainActor.run {
                    self.errorMessage = error.localizedDescription
                    self.daemonRunning = false
                }
            }
        }
    }

    func stopDaemon() {
        daemonTask?.cancel()
        daemonTask = nil
        daemonRunning = false
        schedulerDecision = nil
        append("Autonomous mode stopped.")
    }

    func killSwitch() {
        executionLocked = true
        stopDaemon()
        append("Kill switch engaged. Paper execution is locked in the app.")
    }

    func unlockExecution() {
        executionLocked = false
        append("Execution lock cleared.")
    }

    private func runCycle(execute: Bool, strategy: String, label: String) async {
        await perform(label) {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            let report = try await bridge.runCycle(broker: broker, execute: execute, strategy: strategy)
            latestReport = report
            if strategy == "ai" {
                latestAIReport = report
            }
            status = try? await bridge.status(broker: broker)
            latestAIReport = status?.latestAICycle ?? latestAIReport
            history = try? await bridge.history(broker: broker)
            append("\(label): \(report.proposed.count) proposed, \(report.orders.count) submitted, \(report.rejected.count) rejected.")
        }
    }

    private func perform(_ label: String, operation: () async throws -> Void) async {
        isBusy = true
        errorMessage = nil
        do {
            try await operation()
        } catch {
            errorMessage = error.localizedDescription
            append("\(label) failed: \(error.localizedDescription)")
        }
        isBusy = false
    }

    private func append(_ message: String) {
        activityLog.insert("[\(Date().formatted(date: .omitted, time: .standard))] \(message)", at: 0)
        activityLog = Array(activityLog.prefix(80))
    }

    private var smartAutoLaunchSettings: SmartAutoLaunchSettings {
        SmartAutoLaunchSettings(
            openDelayMinutes: openDelayMinutes,
            minCycleMinutes: minCycleMinutes,
            maxCycleMinutes: maxCycleMinutes,
            middayMinCycleMinutes: middayMinCycleMinutes,
            closingNewRiskCutoff: closingNewRiskCutoff,
            errorCooldownMinutes: errorCooldownMinutes,
            rejectionCooldownMinutes: rejectionCooldownMinutes,
            triggerSensitivity: triggerSensitivity
        )
    }

    private func formatInterval(_ seconds: Int) -> String {
        if seconds < 60 {
            return "\(seconds)s"
        }
        if seconds % 60 == 0 {
            return "\(seconds / 60)m"
        }
        return "\(seconds)s"
    }
}
