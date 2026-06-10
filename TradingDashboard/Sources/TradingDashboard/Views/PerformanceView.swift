import Charts
import SwiftUI

/// Account value across agent cycles — the agentic account's growth curve,
/// built from what the agent itself reported each cycle.
struct PerformanceView: View {
    @EnvironmentObject private var store: DashboardStore

    private var points: [(date: Date, value: Double)] {
        store.equityPoints.compactMap { point in
            guard let date = point.date, let value = point.accountValue else { return nil }
            return (date, value)
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Performance",
                    subtitle: "Agentic account value, one point per agent cycle",
                    systemImage: "chart.xyaxis.line"
                )

                kpiRow
                chartCard
            }
            .padding(18)
        }
        .background(.background)
    }

    private var kpiRow: some View {
        let first = points.first?.value
        let last = points.last?.value
        let change: Double? = {
            guard let first, let last, first > 0 else { return nil }
            return (last - first) / first
        }()
        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 3),
            spacing: 14
        ) {
            KPITile(
                title: "Current Value",
                value: Formatters.dollars(last),
                subtitle: "latest cycle",
                icon: "dollarsign.circle",
                accent: .blue
            )
            KPITile(
                title: "Since First Cycle",
                value: change.map { String(format: "%+.2f%%", $0 * 100) } ?? "—",
                subtitle: "from \(Formatters.dollars(first))",
                icon: "percent",
                accent: (change ?? 0) >= 0 ? .green : .red
            )
            KPITile(
                title: "Cycles Tracked",
                value: "\(points.count)",
                subtitle: "with account snapshots",
                icon: "clock.arrow.circlepath",
                accent: .cyan
            )
        }
    }

    private var chartCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(title: "Account Value", systemImage: "chart.line.uptrend.xyaxis")
                if points.count < 2 {
                    ContentUnavailableView(
                        "Not enough cycles yet",
                        systemImage: "chart.xyaxis.line",
                        description: Text("Each agent cycle records the account value. The curve appears after a couple of cycles.")
                    )
                    .frame(minHeight: 220)
                } else {
                    Chart(Array(points.enumerated()), id: \.offset) { _, point in
                        LineMark(
                            x: .value("Date", point.date),
                            y: .value("Value", point.value)
                        )
                        .interpolationMethod(.monotone)
                        AreaMark(
                            x: .value("Date", point.date),
                            y: .value("Value", point.value)
                        )
                        .foregroundStyle(.linearGradient(
                            colors: [Palette.portfolio.opacity(0.25), .clear],
                            startPoint: .top, endPoint: .bottom
                        ))
                        .interpolationMethod(.monotone)
                    }
                    .chartYScale(domain: .automatic(includesZero: false))
                    .frame(minHeight: 260)
                }
            }
        }
    }
}
