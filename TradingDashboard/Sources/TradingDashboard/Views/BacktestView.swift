import Charts
import SwiftUI

/// The research stage: replay the configured strategy over historical data
/// before risking paper or real capital. Backtests never touch an account.
struct BacktestView: View {
    @EnvironmentObject private var store: DashboardStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Backtest",
                    subtitle: "Historical replay of the rebalance strategy — research before paper or live",
                    systemImage: "clock.arrow.circlepath"
                )

                if let error = store.errorMessage {
                    ErrorBanner(message: error)
                }

                controlsCard
                workflowNote

                if let result = store.backtest {
                    metricsGrid(result)
                    equityCurveCard(result)
                    detailCard(result)
                    if !result.warnings.isEmpty {
                        warningsCard(result.warnings)
                    }
                } else {
                    DashboardCard {
                        ContentUnavailableView(
                            "No backtest yet",
                            systemImage: "clock.arrow.circlepath",
                            description: Text("Run a backtest to replay the configured target allocation over real historical bars and compare it to SPY and QQQ.")
                        )
                        .frame(minHeight: 240)
                    }
                }
            }
            .padding(18)
        }
        .background(.background)
    }

    // MARK: - Controls

    private var controlsCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Run a Backtest",
                    systemImage: "play.rectangle",
                    subtitle: "Replays the strategy through the same risk gates used live"
                )
                HStack(spacing: 16) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("HISTORY").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                        Picker("History", selection: $store.backtestRange) {
                            Text("1Y").tag("1y")
                            Text("2Y").tag("2y")
                            Text("5Y").tag("5y")
                            Text("Max").tag("max")
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .frame(width: 220)
                    }
                    VStack(alignment: .leading, spacing: 4) {
                        Text("REBALANCE CADENCE").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                        Stepper("Every \(store.backtestRebalanceDays) trading day\(store.backtestRebalanceDays == 1 ? "" : "s")",
                                value: $store.backtestRebalanceDays, in: 1...60)
                            .frame(width: 240)
                    }
                    Spacer()
                    Button {
                        Task { await store.runBacktest() }
                    } label: {
                        HStack(spacing: 6) {
                            if store.backtestRunning {
                                ProgressView().controlSize(.small)
                            } else {
                                Image(systemName: "play.fill")
                            }
                            Text(store.backtestRunning ? "Running…" : "Run Backtest")
                        }
                        .frame(minWidth: 130)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(Palette.portfolio)
                    .disabled(store.backtestRunning)
                }
            }
        }
    }

    private var workflowNote: some View {
        DashboardCard(padding: 12) {
            HStack(spacing: 10) {
                Image(systemName: "arrow.right.circle")
                    .foregroundStyle(.secondary)
                Text("Workflow: **Backtest** (here) → **Simulated** → **Paper** → **Live**. A strategy that fails to beat SPY/QQQ on a risk-adjusted basis here is unlikely to do better with real money.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
            }
        }
    }

    // MARK: - Metrics

    private func metricsGrid(_ result: BacktestResult) -> some View {
        let m = result.metrics
        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "Total Return",
                value: Formatters.signedPercent(m.totalReturn),
                subtitle: "\(Formatters.compactDollars(result.initialEquity)) → \(Formatters.compactDollars(result.finalEquity))",
                delta: m.totalReturn, deltaText: nil,
                icon: "chart.line.uptrend.xyaxis", accent: Palette.portfolio
            )
            KPITile(
                title: "CAGR",
                value: Formatters.signedPercent(m.cagr),
                subtitle: "\(m.tradingDays ?? 0) trading days",
                delta: m.cagr, deltaText: nil,
                icon: "calendar", accent: Palette.portfolio
            )
            KPITile(
                title: "Sharpe",
                value: Formatters.number(m.sharpe),
                subtitle: m.volatilityAnnual.map { "Vol \(Formatters.signedPercent($0))" },
                delta: m.sharpe, deltaText: nil,
                icon: "waveform.path.ecg", accent: Palette.positive
            )
            KPITile(
                title: "Sortino",
                value: Formatters.number(m.sortino),
                subtitle: "downside-adjusted",
                delta: m.sortino, deltaText: nil,
                icon: "arrow.down.right.circle", accent: Palette.positive
            )
            KPITile(
                title: "Max Drawdown",
                value: Formatters.signedPercent(m.maxDrawdown),
                subtitle: "peak-to-trough",
                delta: m.maxDrawdown, deltaText: nil,
                icon: "arrow.down.right", accent: Palette.drawdown
            )
            KPITile(
                title: "Alpha vs SPY",
                value: Formatters.signedPercent(m.alphaVsSpy),
                subtitle: m.spyReturn.map { "SPY \(Formatters.signedPercent($0))" },
                delta: m.alphaVsSpy, deltaText: nil,
                icon: "s.circle", accent: Palette.spy
            )
            KPITile(
                title: "Alpha vs QQQ",
                value: Formatters.signedPercent(m.alphaVsQqq),
                subtitle: m.qqqReturn.map { "QQQ \(Formatters.signedPercent($0))" },
                delta: m.alphaVsQqq, deltaText: nil,
                icon: "q.circle", accent: Palette.qqq
            )
            KPITile(
                title: "Win Rate",
                value: m.winRate.map { Formatters.signedPercent($0) } ?? "—",
                subtitle: "\(result.trades) trades · \(result.rejected) gated",
                delta: m.winRate.map { $0 - 0.5 }, deltaText: nil,
                icon: "target", accent: Palette.portfolio
            )
        }
    }

    // MARK: - Equity curve

    private func equityCurveCard(_ result: BacktestResult) -> some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Equity Curve vs Benchmarks",
                    systemImage: "chart.xyaxis.line",
                    subtitle: "\(result.startDate ?? "?") → \(result.endDate ?? "?") · benchmarks scaled to portfolio start"
                )
                let series = curveSeries(result)
                if series.isEmpty {
                    Text("No points to chart.").foregroundStyle(.secondary).frame(height: 260)
                } else {
                    Chart(series) { row in
                        LineMark(
                            x: .value("Date", row.date),
                            y: .value("Value", row.value),
                            series: .value("Series", row.label)
                        )
                        .foregroundStyle(by: .value("Series", row.label))
                        .lineStyle(StrokeStyle(lineWidth: row.label == "Portfolio" ? 2.4 : 1.4,
                                               dash: row.label == "Portfolio" ? [] : [4, 3]))
                        .interpolationMethod(.monotone)
                    }
                    .chartForegroundStyleScale([
                        "Portfolio": Palette.portfolio,
                        "SPY": Palette.spy,
                        "QQQ": Palette.qqq,
                    ])
                    .chartYAxis {
                        AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { v in
                            AxisGridLine().foregroundStyle(.separator.opacity(0.3))
                            AxisValueLabel {
                                if let d = v.as(Double.self) {
                                    Text(Formatters.compactDollars(d))
                                        .font(.caption2.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                    .chartXAxis {
                        AxisMarks(values: .automatic(desiredCount: 5)) { _ in
                            AxisGridLine().foregroundStyle(.separator.opacity(0.3))
                            AxisValueLabel(format: .dateTime.month(.abbreviated).year(.twoDigits))
                                .foregroundStyle(.secondary)
                        }
                    }
                    .chartLegend(position: .top, alignment: .leading)
                    .frame(height: 300)
                }
            }
        }
    }

    private struct CurvePoint: Identifiable {
        let id = UUID()
        let date: Date
        let value: Double
        let label: String
    }

    private func curveSeries(_ result: BacktestResult) -> [CurvePoint] {
        var rows: [CurvePoint] = []
        for point in result.points {
            guard let date = Formatters.parseISO(point.date) ?? parseDay(point.date) else { continue }
            rows.append(CurvePoint(date: date, value: point.equity, label: "Portfolio"))
            if let spy = point.spy {
                rows.append(CurvePoint(date: date, value: spy, label: "SPY"))
            }
            if let qqq = point.qqq {
                rows.append(CurvePoint(date: date, value: qqq, label: "QQQ"))
            }
        }
        return rows
    }

    private func parseDay(_ value: String) -> Date? {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd"
        formatter.timeZone = TimeZone(identifier: "UTC")
        return formatter.date(from: value)
    }

    // MARK: - Detail

    private func detailCard(_ result: BacktestResult) -> some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(
                    title: "Run Detail",
                    systemImage: "info.circle",
                    subtitle: "Strategy: \(result.strategy)"
                )
                HStack(spacing: 24) {
                    detailStat("Universe", result.symbols.joined(separator: ", "))
                    detailStat("Trades filled", "\(result.trades)")
                    detailStat("Orders gated by risk", "\(result.rejected)")
                    Spacer()
                }
            }
        }
    }

    private func detailStat(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value).font(.subheadline.weight(.semibold)).lineLimit(1)
            Text(label).font(.caption2).foregroundStyle(.secondary)
        }
    }

    private func warningsCard(_ warnings: [String]) -> some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(
                    title: "Data Notes",
                    systemImage: "exclamationmark.triangle",
                    subtitle: "\(warnings.count) note\(warnings.count == 1 ? "" : "s")",
                    accent: Palette.spy
                )
                ForEach(Array(warnings.enumerated()), id: \.offset) { _, warning in
                    Label(warning, systemImage: "info.circle")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}
