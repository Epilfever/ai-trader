import Foundation
import SwiftUI

@MainActor
final class DashboardStore: ObservableObject {
    @AppStorage("tradebot.executionLocked") var executionLocked: Bool = false
    @AppStorage("tradebot.agentMode") var agentMode: String = "research"
    @AppStorage("tradebot.agentIntervalMinutes") var agentIntervalMinutes: Int = 90

    @Published var agentStatus: AgentStatus?
    @Published var agentDecisions: [AgentDecision] = []
    @Published var equityPoints: [AgentEquityPoint] = []
    @Published var agentRunning = false
    @Published var agentDaemonRunning = false
    @Published var activityLog: [String] = []
    @Published var errorMessage: String?
    @Published var isBusy = false

    private var agentDaemonTask: Task<Void, Never>?
    private var didBootstrap = false

    var bridge: PythonBridge? {
        try? PythonBridge()
    }

    /// What the agent is allowed to do, for the always-on safety banner.
    var tradingMode: TradingMode {
        agentMode == "trade" ? .trade : .research
    }

    var latestDecision: AgentDecision? {
        agentDecisions.first ?? agentStatus?.latestDecision
    }

    var statusLine: String {
        if executionLocked { return "Locked" }
        if agentRunning { return "Agent cycle running" }
        if agentDaemonRunning { return "Autopilot every \(agentIntervalMinutes)m" }
        if let status = agentStatus {
            return status.claudeReady ? "Ready (\(status.mode))" : "Claude Code not found"
        }
        return "Not checked"
    }

    var menuBarSystemImage: String {
        if executionLocked { return "lock.fill" }
        if agentRunning || agentDaemonRunning { return "bolt.circle.fill" }
        if agentStatus?.claudeReady == true { return "chart.line.uptrend.xyaxis.circle" }
        return "exclamationmark.triangle"
    }

    func bootstrap() async {
        guard !didBootstrap else { return }
        didBootstrap = true
        await refreshAll()
    }

    func refreshAll() async {
        isBusy = true
        errorMessage = nil
        guard let bridge else {
            errorMessage = PythonBridgeError.rootNotFound.localizedDescription
            isBusy = false
            return
        }
        do {
            agentStatus = try await bridge.status()
        } catch {
            errorMessage = error.localizedDescription
        }
        if let response = try? await bridge.history() {
            agentDecisions = response.decisions
        }
        if let response = try? await bridge.equity() {
            equityPoints = response.points
        }
        isBusy = false
    }

    func runAgentCycle() async {
        guard !agentRunning, !agentDaemonRunning else { return }
        guard !executionLocked else {
            append("Agent cycle blocked by kill switch.")
            return
        }
        agentRunning = true
        errorMessage = nil
        let mode = agentMode
        append("Agent cycle started (\(mode)) — Claude Code is researching…")
        defer { agentRunning = false }
        do {
            guard let bridge else { throw PythonBridgeError.rootNotFound }
            let decision = try await bridge.runCycle(mode: mode)
            let executed = (decision.actions ?? []).filter { $0.executed == true }.count
            append("Decision: \(decision.actions?.count ?? 0) action(s), \(executed) executed. \(decision.thesis ?? "")")
            await refreshAll()
        } catch {
            errorMessage = error.localizedDescription
            append("Agent cycle failed: \(error.localizedDescription)")
        }
    }

    func startAgentDaemon() {
        guard !agentDaemonRunning else { return }
        guard !executionLocked else {
            append("Autopilot blocked by kill switch.")
            return
        }
        guard let bridge else {
            errorMessage = PythonBridgeError.rootNotFound.localizedDescription
            return
        }
        agentDaemonRunning = true
        append("Autopilot started: \(agentMode) cycle every \(agentIntervalMinutes)m during market hours.")
        agentDaemonTask = Task { [agentMode, agentIntervalMinutes] in
            do {
                try await bridge.daemonEvents(
                    mode: agentMode,
                    intervalMinutes: agentIntervalMinutes
                ) { event in
                    await MainActor.run {
                        switch event.event {
                        case "agent_cycle":
                            if let decision = event.decision {
                                let executed = (decision.actions ?? []).filter { $0.executed == true }.count
                                self.append("Autopilot cycle \(event.cycle ?? 0): \(decision.actions?.count ?? 0) action(s), \(executed) executed.")
                            }
                            Task { await self.refreshAll() }
                        case "agent_idle":
                            self.append("Autopilot idle: \(event.reason ?? "market closed").")
                        case "agent_error":
                            self.errorMessage = event.error
                            self.append("Autopilot error: \(event.error ?? "unknown").")
                        default:
                            break
                        }
                    }
                }
                await MainActor.run { self.agentDaemonRunning = false }
            } catch {
                await MainActor.run {
                    self.errorMessage = error.localizedDescription
                    self.agentDaemonRunning = false
                }
            }
        }
    }

    func stopAgentDaemon() {
        agentDaemonTask?.cancel()
        agentDaemonTask = nil
        agentDaemonRunning = false
        append("Autopilot stopped.")
    }

    func killSwitch() {
        executionLocked = true
        stopAgentDaemon()
        append("Kill switch engaged. Agent cycles are locked in the app.")
    }

    func unlockExecution() {
        executionLocked = false
        append("Execution lock cleared.")
    }

    private func append(_ message: String) {
        activityLog.insert("[\(Date().formatted(date: .omitted, time: .standard))] \(message)", at: 0)
        activityLog = Array(activityLog.prefix(80))
    }
}
