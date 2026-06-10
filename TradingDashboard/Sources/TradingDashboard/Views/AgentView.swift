import SwiftUI

/// The Robinhood Agentic Trading surface: Claude Code runs the
/// research→decide→trade loop against the dedicated Robinhood agentic
/// account; this view shows its status, guardrails, and every decision it
/// has made, with full rationale.
struct AgentView: View {
    @EnvironmentObject private var store: DashboardStore
    @State private var expandedDecisionID: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Robinhood Agent",
                    subtitle: subtitle,
                    systemImage: "sparkles"
                )

                if let error = store.errorMessage {
                    ErrorBanner(message: error)
                }

                statusRow
                controlsCard

                if let latest = store.latestDecision {
                    latestDecisionCard(latest)
                }

                decisionHistoryCard
                activityCard
            }
            .padding(18)
        }
        .background(.background)
    }

    private var activityCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 6) {
                SectionHeader(title: "Activity", systemImage: "text.alignleft")
                if store.activityLog.isEmpty {
                    Text("No activity yet this session.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(store.activityLog.prefix(12), id: \.self) { line in
                        Text(line)
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                    }
                }
            }
        }
    }

    private var subtitle: String {
        guard let status = store.agentStatus else { return "Claude Code × Robinhood MCP" }
        let market = status.marketOpen ? "market open" : "market closed"
        return "Account \(status.accountNumberMasked ?? "not configured") · \(market) · $\(String(format: "%.2f", status.spentTodayUsd)) of $\(String(format: "%.0f", status.maxDailyUsd)) daily budget used"
    }

    // MARK: - Status row

    private var statusRow: some View {
        let status = store.agentStatus
        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "Engine",
                value: status?.claudeReady == true ? "Claude Code" : "Missing",
                subtitle: status.map { "model \($0.model)" } ?? "—",
                icon: "cpu",
                accent: status?.claudeReady == true ? .green : .red
            )
            KPITile(
                title: "Account Value",
                value: portfolioValue ?? "—",
                subtitle: status?.accountNumberMasked ?? "set agent.account_number",
                icon: "dollarsign.circle",
                accent: .blue
            )
            KPITile(
                title: "Per-Trade Cap",
                value: status.map { String(format: "$%.0f", $0.maxTradeUsd) } ?? "—",
                subtitle: status.map { String(format: "$%.0f/day · guard-enforced", $0.maxDailyUsd) } ?? "guard-enforced",
                icon: "shield.checkered",
                accent: .orange
            )
            KPITile(
                title: "Mode",
                value: store.agentMode.capitalized,
                subtitle: status?.marketOpen == true ? "market open" : "market closed",
                icon: "switch.2",
                accent: store.agentMode == "trade" ? .red : .cyan
            )
        }
    }

    private var portfolioValue: String? {
        let decision = store.agentDecisions.first ?? store.agentStatus?.latestDecision
        guard let value = decision?.portfolio?.totalValue else { return nil }
        return String(format: "$%.2f", value)
    }

    // MARK: - Controls

    private var controlsCard: some View {
        DashboardCard(padding: 14) {
            HStack(spacing: 12) {
                Picker("Mode", selection: $store.agentMode) {
                    Text("Research only").tag("research")
                    Text("Trade").tag("trade")
                }
                .pickerStyle(.segmented)
                .frame(width: 240)

                Button {
                    Task { await store.runAgentCycle() }
                } label: {
                    if store.agentRunning {
                        Label("Agent running…", systemImage: "hourglass")
                    } else {
                        Label("Run Cycle Now", systemImage: "play.fill")
                    }
                }
                .buttonStyle(.borderedProminent)
                // Also blocked while Autopilot runs: two concurrent sessions
                // could race the shared daily-spend ledger.
                .disabled(store.agentRunning || store.agentDaemonRunning || store.executionLocked)

                if store.agentDaemonRunning {
                    Button {
                        store.stopAgentDaemon()
                    } label: {
                        Label("Stop Autopilot", systemImage: "stop.fill")
                    }
                    .tint(.red)
                } else {
                    Button {
                        store.startAgentDaemon()
                    } label: {
                        Label("Start Autopilot", systemImage: "bolt.fill")
                    }
                    .disabled(store.executionLocked)
                }

                Stepper(
                    "every \(store.agentIntervalMinutes)m",
                    value: $store.agentIntervalMinutes,
                    in: 15...240,
                    step: 15
                )
                .fixedSize()
                .disabled(store.agentDaemonRunning)

                Spacer()

                if store.agentRunning || store.agentDaemonRunning {
                    ProgressView()
                        .controlSize(.small)
                }
            }
        }
    }

    // MARK: - Latest decision

    private func latestDecisionCard(_ decision: AgentDecision) -> some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(title: "Latest Decision", systemImage: "lightbulb.max") {
                    HStack(spacing: 8) {
                        Pill(
                            text: decision.mode.uppercased(),
                            color: decision.mode == "trade" ? .red : .cyan
                        )
                        if let status = decision.status, status != "ok" {
                            Pill(text: status, color: .orange)
                        }
                        Text(Formatters.relative(decision.generatedAt))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                if let thesis = decision.thesis, !thesis.isEmpty {
                    Text(thesis)
                        .font(.callout)
                        .fixedSize(horizontal: false, vertical: true)
                }

                if let confidence = decision.confidence {
                    HStack(spacing: 8) {
                        Text("Confidence")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        ProgressView(value: max(0, min(1, confidence)))
                            .frame(width: 160)
                        Text(String(format: "%.0f%%", confidence * 100))
                            .font(.caption.monospacedDigit())
                    }
                }

                if let actions = decision.actions, !actions.isEmpty {
                    AgentActionsTable(actions: actions)
                }

                if let notes = decision.researchNotes, !notes.isEmpty {
                    DisclosureGroup("Research notes (\(notes.count))") {
                        VStack(alignment: .leading, spacing: 4) {
                            ForEach(Array(notes.enumerated()), id: \.offset) { _, note in
                                Label {
                                    Text(note).font(.caption)
                                } icon: {
                                    Image(systemName: "doc.text.magnifyingglass")
                                        .font(.caption)
                                }
                            }
                        }
                        .padding(.top, 4)
                    }
                    .font(.caption)
                }

                if let warnings = decision.warnings, !warnings.isEmpty {
                    ForEach(Array(warnings.enumerated()), id: \.offset) { _, warning in
                        Label(warning, systemImage: "exclamationmark.triangle")
                            .font(.caption)
                            .foregroundStyle(.orange)
                    }
                }

                if let error = decision.error, !error.isEmpty {
                    Label(error, systemImage: "xmark.octagon")
                        .font(.caption)
                        .foregroundStyle(.red)
                }

                telemetryFooter(decision)
            }
        }
    }

    private func telemetryFooter(_ decision: AgentDecision) -> some View {
        HStack(spacing: 12) {
            if let next = decision.nextCheckSuggestion, !next.isEmpty {
                Label(next, systemImage: "clock")
            }
            Spacer()
            if let turns = decision.telemetry?.numTurns {
                Text("\(turns) turns")
            }
            if let ms = decision.telemetry?.durationMs {
                Text(String(format: "%.0fs", ms / 1000))
            }
            if let session = decision.sessionId {
                Text(String(session.prefix(8)))
                    .monospaced()
            }
        }
        .font(.caption2)
        .foregroundStyle(.secondary)
    }

    // MARK: - History

    private var decisionHistoryCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(title: "Decision History", systemImage: "clock.arrow.circlepath") {
                    Text("\(store.agentDecisions.count) cycles")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if store.agentDecisions.isEmpty {
                    ContentUnavailableView(
                        "No agent cycles yet",
                        systemImage: "sparkles",
                        description: Text("Run a cycle: Claude Code will research the market, decide, and report here.")
                    )
                    .frame(minHeight: 160)
                } else {
                    ForEach(store.agentDecisions) { decision in
                        decisionRow(decision)
                        Divider()
                    }
                }
            }
        }
    }

    private func decisionRow(_ decision: AgentDecision) -> some View {
        let actions = decision.actions ?? []
        let executed = actions.filter { $0.executed == true }.count
        return VStack(alignment: .leading, spacing: 6) {
            Button {
                withAnimation {
                    expandedDecisionID = expandedDecisionID == decision.id ? nil : decision.id
                }
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: expandedDecisionID == decision.id ? "chevron.down" : "chevron.right")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    Text(Formatters.relative(decision.generatedAt))
                        .font(.caption.monospacedDigit())
                        .frame(width: 110, alignment: .leading)
                    Pill(
                        text: decision.mode.uppercased(),
                        color: decision.mode == "trade" ? .red : .cyan
                    )
                    Text(actionSummary(actions, executed: executed))
                        .font(.caption)
                        .lineLimit(1)
                    Spacer()
                    if let value = decision.portfolio?.totalValue {
                        Text(String(format: "$%.2f", value))
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            if expandedDecisionID == decision.id {
                VStack(alignment: .leading, spacing: 8) {
                    if let thesis = decision.thesis {
                        Text(thesis)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !actions.isEmpty {
                        AgentActionsTable(actions: actions)
                    }
                }
                .padding(.leading, 24)
                .padding(.bottom, 4)
            }
        }
    }

    private func actionSummary(_ actions: [AgentAction], executed: Int) -> String {
        if actions.isEmpty { return "no actions" }
        let parts = actions.prefix(4).map { action in
            "\(action.action.uppercased()) \(action.symbol ?? "?")"
        }
        let suffix = executed > 0 ? " · \(executed) executed" : ""
        return parts.joined(separator: ", ") + suffix
    }
}

// MARK: - Actions table

private struct AgentActionsTable: View {
    var actions: [AgentAction]

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(actions) { action in
                HStack(spacing: 10) {
                    Pill(text: action.action.uppercased(), color: color(for: action.action))
                    Text(action.symbol ?? "—")
                        .font(.callout.weight(.semibold))
                        .frame(width: 64, alignment: .leading)
                    Text(amountLabel(action))
                        .font(.caption.monospacedDigit())
                        .frame(width: 110, alignment: .leading)
                    if let rationale = action.rationale {
                        Text(rationale)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                    }
                    Spacer()
                    if action.executed == true {
                        Pill(text: action.orderStatus ?? "placed", color: .green)
                    } else if action.action == "buy" || action.action == "sell" {
                        Pill(text: "not executed", color: .gray)
                    }
                }
            }
        }
    }

    private func amountLabel(_ action: AgentAction) -> String {
        if let dollars = action.dollarAmount {
            return String(format: "$%.2f %@", dollars, action.orderType ?? "market")
        }
        if let qty = action.quantity {
            if let limit = action.limitPrice {
                return String(format: "%g @ $%.2f", qty, limit)
            }
            return String(format: "%g sh", qty)
        }
        return ""
    }

    private func color(for action: String) -> Color {
        switch action {
        case "buy": .green
        case "sell": .red
        case "watch": .blue
        default: .gray
        }
    }
}
