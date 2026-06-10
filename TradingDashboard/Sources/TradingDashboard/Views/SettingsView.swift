import SwiftUI

/// The agent's mandate at a glance. Caps and the account number live in
/// configs/example.toml + .env and are enforced Python-side; this view reads
/// them back so what you see is what the guard actually enforces.
struct SettingsView: View {
    @EnvironmentObject private var store: DashboardStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Settings",
                    subtitle: "Agent mandate and safety controls",
                    systemImage: "gearshape"
                )

                sessionCard
                guardrailsCard
                connectionCard
                killSwitchCard
            }
            .padding(18)
        }
        .background(.background)
    }

    private var sessionCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(title: "This Session", systemImage: "switch.2")
                SettingsRow(label: "Mode", systemImage: "sparkles") {
                    Picker("", selection: $store.agentMode) {
                        Text("Research only").tag("research")
                        Text("Trade").tag("trade")
                    }
                    .pickerStyle(.segmented)
                    .frame(width: 220)
                    .disabled(store.agentDaemonRunning)
                }
                SettingsRow(label: "Autopilot interval", systemImage: "clock") {
                    Stepper(
                        "\(store.agentIntervalMinutes) minutes",
                        value: $store.agentIntervalMinutes,
                        in: 15...240,
                        step: 15
                    )
                    .fixedSize()
                    .disabled(store.agentDaemonRunning)
                }
                if store.agentMode == "trade" {
                    Label(
                        "Trade mode places real orders in the agentic account. Outside market hours it automatically downgrades to research.",
                        systemImage: "exclamationmark.triangle"
                    )
                    .font(.caption)
                    .foregroundStyle(.orange)
                }
            }
        }
    }

    private var guardrailsCard: some View {
        let status = store.agentStatus
        return DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(
                    title: "Guardrails",
                    systemImage: "shield.checkered",
                    subtitle: "Hard-enforced by the order guard hook; edit in configs/example.toml"
                )
                SettingsRow(
                    label: "Per-trade buy cap",
                    systemImage: "dollarsign.square",
                    value: Formatters.dollars(status?.maxTradeUsd)
                )
                SettingsRow(
                    label: "Daily buy cap",
                    systemImage: "calendar.badge.clock",
                    value: Formatters.dollars(status?.maxDailyUsd)
                )
                SettingsRow(
                    label: "Spent today",
                    systemImage: "creditcard",
                    value: Formatters.dollars(status?.spentTodayUsd)
                )
                SettingsRow(
                    label: "Max open positions",
                    systemImage: "square.stack.3d.up",
                    value: status.map { "\($0.maxOpenPositions)" } ?? "—"
                )
                SettingsRow(
                    label: "Market hours only",
                    systemImage: "clock.badge.checkmark",
                    value: status?.marketHoursOnly == true ? "Yes" : "No"
                )
                SettingsRow(
                    label: "Asset classes",
                    systemImage: "chart.bar",
                    value: "Long equities only (options blocked)"
                )
            }
        }
    }

    private var connectionCard: some View {
        let status = store.agentStatus
        return DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(title: "Connections", systemImage: "link")
                SettingsRow(label: "Robinhood agentic account", systemImage: "person.badge.shield.checkmark") {
                    HStack(spacing: 6) {
                        Text(status?.accountNumberMasked ?? "not configured")
                            .font(.subheadline.monospacedDigit())
                        Pill(
                            text: status?.accountNumberConfigured == true ? "linked" : "missing",
                            color: status?.accountNumberConfigured == true ? .green : .red
                        )
                    }
                }
                SettingsRow(label: "Claude Code", systemImage: "cpu") {
                    HStack(spacing: 6) {
                        Text(status?.model ?? "—")
                            .font(.subheadline)
                        Pill(
                            text: status?.claudeReady == true ? "ready" : "not found",
                            color: status?.claudeReady == true ? .green : .red
                        )
                    }
                }
                Text("The agent trades through Robinhood's official MCP (agent.robinhood.com) using your Claude subscription — no API keys, no per-token cost. Research data comes from the FMP and MetricDuck connectors plus web search.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private var killSwitchCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(title: "Kill Switch", systemImage: "lock.shield")
                HStack(spacing: 12) {
                    if store.executionLocked {
                        Button {
                            store.unlockExecution()
                        } label: {
                            Label("Unlock Execution", systemImage: "lock.open")
                        }
                        .buttonStyle(.borderedProminent)
                    } else {
                        Button {
                            store.killSwitch()
                        } label: {
                            Label("Engage Kill Switch", systemImage: "lock.fill")
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.red)
                    }
                    Text(store.executionLocked
                         ? "Locked: the app will not start agent cycles."
                         : "Stops autopilot and blocks new agent cycles from this app.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
    }
}
