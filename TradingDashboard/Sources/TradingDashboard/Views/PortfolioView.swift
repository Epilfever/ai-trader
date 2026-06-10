import SwiftUI

/// The Robinhood agentic account as the agent last saw it: value, settled
/// buying power, positions, and how much of today's guard budget is spent.
struct PortfolioView: View {
    @EnvironmentObject private var store: DashboardStore

    private var portfolio: AgentPortfolio? {
        store.latestDecision?.portfolio
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Portfolio",
                    subtitle: subtitle,
                    systemImage: "briefcase"
                )

                kpiRow

                if portfolio?.hasUnsettledFunds == true {
                    settlementNotice
                }

                budgetCard
                positionsCard
            }
            .padding(18)
        }
        .background(.background)
    }

    private var subtitle: String {
        if let at = store.latestDecision?.generatedAt {
            return "Agentic account \(store.agentStatus?.accountNumberMasked ?? "—") · as of \(Formatters.relative(at))"
        }
        return "Run an agent cycle to populate the account snapshot."
    }

    private var kpiRow: some View {
        LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 3),
            spacing: 14
        ) {
            KPITile(
                title: "Account Value",
                value: Formatters.dollars(portfolio?.totalValue),
                subtitle: store.agentStatus?.accountNumberMasked ?? "—",
                icon: "dollarsign.circle",
                accent: .blue
            )
            KPITile(
                title: "Cash",
                value: Formatters.dollars(portfolio?.cash),
                subtitle: "in the agentic account",
                icon: "banknote",
                accent: .green
            )
            KPITile(
                title: "Buying Power",
                value: Formatters.dollars(portfolio?.buyingPower),
                subtitle: portfolio?.hasUnsettledFunds == true ? "funds settling (T+1)" : "settled, spendable",
                icon: "bolt.circle",
                accent: portfolio?.hasUnsettledFunds == true ? .orange : .cyan
            )
        }
    }

    /// Cash-account settlement is the most confusing part of the agentic
    /// account: the agent can see cash it is not yet allowed to spend.
    private var settlementNotice: some View {
        DashboardCard(padding: 12) {
            Label {
                Text("Cash is present but buying power is $0 — sale proceeds settle T+1 in this cash account. The agent will hold until funds settle rather than risk a good-faith violation.")
                    .font(.caption)
            } icon: {
                Image(systemName: "hourglass")
                    .foregroundStyle(.orange)
            }
        }
    }

    private var budgetCard: some View {
        let spent = store.agentStatus?.spentTodayUsd ?? 0
        let cap = store.agentStatus?.maxDailyUsd ?? 0
        return DashboardCard {
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(title: "Today's Buy Budget", systemImage: "shield.checkered") {
                    Text("\(Formatters.dollars(spent)) of \(Formatters.dollars(cap))")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                ProgressView(value: cap > 0 ? min(1, spent / cap) : 0)
                    .tint(spent >= cap ? .red : .orange)
                Text("Enforced by the guard hook before every order the agent places — not just suggested in the prompt. Per-trade cap \(Formatters.dollars(store.agentStatus?.maxTradeUsd)).")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private var positionsCard: some View {
        let positions = portfolio?.positions ?? []
        return DashboardCard {
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(title: "Positions", systemImage: "chart.pie") {
                    Text("\(positions.count) of \(store.agentStatus?.maxOpenPositions ?? 0) max")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if positions.isEmpty {
                    ContentUnavailableView(
                        "All cash",
                        systemImage: "banknote",
                        description: Text("The agent holds no positions right now. Its reasoning is on the Agent tab.")
                    )
                    .frame(minHeight: 140)
                } else {
                    ForEach(positions) { position in
                        HStack(spacing: 12) {
                            Text(position.symbol)
                                .font(.callout.weight(.semibold))
                                .frame(width: 70, alignment: .leading)
                            Text(position.qty.map { String(format: "%g sh", $0) } ?? "—")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                            Spacer()
                            Text(Formatters.dollars(position.marketValue))
                                .font(.callout.monospacedDigit())
                        }
                        Divider()
                    }
                }
            }
        }
    }
}
