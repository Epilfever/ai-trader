import Charts
import SwiftUI

struct PerformanceView: View {
    @EnvironmentObject private var store: DashboardStore
    @State private var selectedRange: PerformanceRange = .month
    @State private var showSPY: Bool = true
    @State private var showQQQ: Bool = true
    @State private var cachedAnalytics: AnalyticsResult?
    @State private var cachedFullAnalytics: AnalyticsResult?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Performance",
                    subtitle: subtitleText,
                    systemImage: "chart.xyaxis.line"
                )

                kpiGrid
                returnsRow
                equityChartCard
                absoluteEquityChartCard
                LazyVGrid(
                    columns: [GridItem(.flexible(), spacing: 14), GridItem(.flexible(), spacing: 14)],
                    spacing: 14
                ) {
                    drawdownChartCard
                    returnsHistogramCard
                }
                activityFooter
            }
            .padding(18)
        }
        .background(.background)
        .task {
            updateCachedAnalytics()
        }
        .onChange(of: selectedRange) { _, _ in
            updateCachedAnalytics()
        }
        .onChange(of: store.history) { _, _ in
            updateCachedAnalytics()
        }
    }

    // MARK: - Derived analytics

    private var analytics: AnalyticsResult {
        if let cachedAnalytics {
            return cachedAnalytics
        }
        let cutoff = selectedRange.cutoffDate(endingAt: latestDate)
        return AnalyticsEngine.analyze(rawPoints: store.history?.points ?? [], cutoff: cutoff)
    }

    private var fullAnalytics: AnalyticsResult {
        if let cachedFullAnalytics {
            return cachedFullAnalytics
        }
        return AnalyticsEngine.analyze(rawPoints: store.history?.points ?? [], cutoff: nil)
    }

    private func updateCachedAnalytics() {
        let rawPoints = store.history?.points ?? []
        let latestDate = (rawPoints.compactMap { Formatters.parseISO($0.generatedAt) }).max() ?? Date()
        let cutoff = selectedRange.cutoffDate(endingAt: latestDate)
        cachedAnalytics = AnalyticsEngine.analyze(rawPoints: rawPoints, cutoff: cutoff)
        cachedFullAnalytics = AnalyticsEngine.analyze(rawPoints: rawPoints, cutoff: nil)
    }

    private var latestDate: Date {
        let dates = (store.history?.points ?? []).compactMap { Formatters.parseISO($0.generatedAt) }
        return dates.max() ?? Date()
    }

    private var subtitleText: String {
        let summary = store.history?.summary
        let cycles = summary?.cycles ?? 0
        let snapshots = fullAnalytics.points.count
        return "\(cycles.formatted(.number)) cycles • \(snapshots.formatted(.number)) snapshots • benchmarked vs SPY & QQQ"
    }

    // MARK: - KPI grid

    private var kpiGrid: some View {
        let a = analytics
        let r = selectedRange.shortTitle
        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "\(r) Return",
                value: Formatters.signedPercent(a.totalReturn),
                subtitle: deltaSubtitle(latest: a.points.last?.equity, base: a.points.first?.equity),
                delta: a.totalReturn,
                deltaText: a.totalReturn.map(Formatters.bps),
                icon: "chart.line.uptrend.xyaxis",
                accent: Palette.portfolio
            )
            KPITile(
                title: "Alpha vs SPY",
                value: Formatters.signedPercent(a.alphaVsSpy),
                subtitle: a.spyReturn.map { "SPY \(Formatters.signedPercent($0))" },
                delta: a.alphaVsSpy,
                deltaText: a.alphaVsSpy.map(Formatters.bps),
                icon: "s.circle",
                accent: Palette.spy
            )
            KPITile(
                title: "Alpha vs QQQ",
                value: Formatters.signedPercent(a.alphaVsQqq),
                subtitle: a.qqqReturn.map { "QQQ \(Formatters.signedPercent($0))" },
                delta: a.alphaVsQqq,
                deltaText: a.alphaVsQqq.map(Formatters.bps),
                icon: "q.circle",
                accent: Palette.qqq
            )
            KPITile(
                title: "Max Drawdown",
                value: Formatters.signedPercent(a.maxDrawdown),
                subtitle: a.maxDrawdown.map { _ in "peak-to-trough" },
                delta: a.maxDrawdown,
                deltaText: nil,
                icon: "arrow.down.right",
                accent: Palette.drawdown
            )
            KPITile(
                title: "Sharpe (ann.)",
                value: Formatters.number(a.sharpe),
                subtitle: a.volatility.map { "Vol \(Formatters.signedPercent($0))" },
                delta: a.sharpe,
                deltaText: nil,
                icon: "waveform.path.ecg",
                accent: Palette.positive
            )
            KPITile(
                title: "Win Rate",
                value: a.winRate.map { Formatters.signedPercent($0) } ?? "—",
                subtitle: "\(a.periodCount) periods",
                delta: a.winRate.map { $0 - 0.5 },
                deltaText: nil,
                icon: "target",
                accent: Palette.portfolio
            )
            KPITile(
                title: "Best Period",
                value: Formatters.signedPercent(a.bestPeriod),
                subtitle: nil,
                delta: a.bestPeriod,
                deltaText: nil,
                icon: "arrow.up.forward",
                accent: Palette.positive
            )
            KPITile(
                title: "Worst Period",
                value: Formatters.signedPercent(a.worstPeriod),
                subtitle: nil,
                delta: a.worstPeriod,
                deltaText: nil,
                icon: "arrow.down.forward",
                accent: Palette.negative
            )
        }
    }

    private func deltaSubtitle(latest: Double?, base: Double?) -> String? {
        guard let latest, let base else { return nil }
        return "\(Formatters.compactDollars(base)) → \(Formatters.compactDollars(latest))"
    }

    // MARK: - Range / benchmark toggles row

    private var returnsRow: some View {
        DashboardCard(padding: 14) {
            HStack(spacing: 16) {
                Picker("Range", selection: $selectedRange) {
                    ForEach(PerformanceRange.allCases) { range in
                        Text(range.shortTitle).tag(range)
                    }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 420)

                Spacer()

                Toggle(isOn: $showSPY) {
                    Label("SPY", systemImage: "s.circle")
                }
                .toggleStyle(.button)
                .tint(Palette.spy)

                Toggle(isOn: $showQQQ) {
                    Label("QQQ", systemImage: "q.circle")
                }
                .toggleStyle(.button)
                .tint(Palette.qqq)

                Button {
                    Task { await store.recordSnapshot() }
                } label: {
                    HStack(spacing: 6) {
                        if store.isBusy {
                            ProgressView().controlSize(.small)
                        } else {
                            Image(systemName: "camera")
                        }
                        Text(store.isBusy ? "Working…" : "Snapshot")
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(store.isBusy)
            }
        }
    }

    // MARK: - Equity charts

    private var equityChartCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Normalized Equity Curve",
                    systemImage: "waveform.path.ecg",
                    subtitle: chartSubtitle("Rebased to 100 at start of window")
                )

                if analytics.points.isEmpty {
                    ContentUnavailableView(
                        "No snapshots yet",
                        systemImage: "chart.line.uptrend.xyaxis",
                        description: Text("Record a snapshot to begin comparing portfolio performance with SPY and QQQ.")
                    )
                    .frame(height: 320)
                } else {
                    InteractiveEquityChart(
                        points: analytics.points,
                        showSPY: showSPY,
                        showQQQ: showQQQ,
                        mode: .normalized
                    )
                    legend
                }
            }
        }
    }

    private var absoluteEquityChartCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Absolute Portfolio Value",
                    systemImage: "dollarsign.circle",
                    subtitle: chartSubtitle("Equity in dollars; benchmarks scaled to portfolio start")
                )

                if analytics.points.isEmpty {
                    ContentUnavailableView(
                        "No snapshots yet",
                        systemImage: "chart.line.uptrend.xyaxis",
                        description: Text("Record a snapshot to begin comparing portfolio performance with SPY and QQQ.")
                    )
                    .frame(height: 320)
                } else {
                    InteractiveEquityChart(
                        points: analytics.points,
                        showSPY: showSPY,
                        showQQQ: showQQQ,
                        mode: .absolute
                    )
                    absoluteLegend
                }
            }
        }
    }

    private func chartSubtitle(_ base: String) -> String {
        let count = analytics.points.count
        guard count > 0 else { return base }
        return "\(base) · \(count) snapshot\(count == 1 ? "" : "s")"
    }

    private var absoluteLegend: some View {
        let baseEquityText = analytics.points.first.map { Formatters.compactDollars($0.equity) } ?? "—"
        return HStack(spacing: 16) {
            legendItem(color: Palette.portfolio, label: "AI Trader")
            if showSPY { legendItem(color: Palette.spy, label: "SPY (scaled)", dashed: true) }
            if showQQQ { legendItem(color: Palette.qqq, label: "QQQ (scaled)", dashed: true) }
            Spacer()
            Text("Baseline = \(baseEquityText)")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var legend: some View {
        HStack(spacing: 16) {
            legendItem(color: Palette.portfolio, label: "AI Trader")
            if showSPY { legendItem(color: Palette.spy, label: "SPY", dashed: true) }
            if showQQQ { legendItem(color: Palette.qqq, label: "QQQ", dashed: true) }
            Spacer()
            Text("Baseline = 100")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private func legendItem(color: Color, label: String, dashed: Bool = false) -> some View {
        HStack(spacing: 6) {
            if dashed {
                Capsule().stroke(color, style: StrokeStyle(lineWidth: 2, dash: [3, 2]))
                    .frame(width: 18, height: 2)
            } else {
                Capsule().fill(color).frame(width: 18, height: 3)
            }
            Text(label).font(.caption.weight(.medium)).foregroundStyle(.secondary)
        }
    }

    // MARK: - Drawdown chart

    private var drawdownChartCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Underwater Curve",
                    systemImage: "water.waves",
                    subtitle: "Drawdown from rolling peak"
                )
                if analytics.points.isEmpty {
                    Text("No data").foregroundStyle(.secondary).frame(height: 200, alignment: .center).frame(maxWidth: .infinity)
                } else {
                    // Clamp Y so a flat (zero-drawdown) curve still looks like
                    // a chart and isn't squashed to a 0…0 axis.
                    let worstDD = analytics.points.map(\.drawdown).min() ?? 0
                    let yLower = min(worstDD, -0.005)
                    Chart(analytics.points) { point in
                        AreaMark(
                            x: .value("Time", point.date),
                            yStart: .value("Top", 0),
                            yEnd: .value("DD", point.drawdown)
                        )
                        .foregroundStyle(
                            LinearGradient(
                                colors: [Palette.drawdown.opacity(0.06), Palette.drawdown.opacity(0.55)],
                                startPoint: .top, endPoint: .bottom
                            )
                        )
                        .interpolationMethod(.monotone)

                        LineMark(
                            x: .value("Time", point.date),
                            y: .value("DD", point.drawdown)
                        )
                        .foregroundStyle(Palette.drawdown)
                        .lineStyle(StrokeStyle(lineWidth: 1.5))
                        .interpolationMethod(.monotone)
                    }
                    .chartYScale(domain: yLower...0)
                    .chartYAxis {
                        AxisMarks(position: .leading) { v in
                            AxisGridLine().foregroundStyle(.separator.opacity(0.4))
                            AxisValueLabel {
                                if let d = v.as(Double.self) {
                                    Text(Formatters.signedPercent(d))
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                    .chartXAxis {
                        AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                            AxisGridLine().foregroundStyle(.separator.opacity(0.4))
                            AxisValueLabel(format: .dateTime.month(.abbreviated).day())
                                .foregroundStyle(.secondary)
                        }
                    }
                    .frame(height: 200)
                }
            }
        }
    }

    // MARK: - Returns histogram

    private var returnsHistogramCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Period Return Distribution",
                    systemImage: "chart.bar.xaxis",
                    subtitle: "Snapshot-to-snapshot returns"
                )
                let bins = histogramBins
                if bins.isEmpty {
                    Text("Need at least two snapshots")
                        .foregroundStyle(.secondary)
                        .frame(height: 200, alignment: .center)
                        .frame(maxWidth: .infinity)
                } else {
                    Chart(bins) { bin in
                        BarMark(
                            x: .value("Return", bin.midpoint),
                            y: .value("Count", bin.count),
                            width: .ratio(0.85)
                        )
                        .foregroundStyle(bin.midpoint >= 0 ? Palette.positive.opacity(0.8) : Palette.negative.opacity(0.8))
                        .cornerRadius(3)
                    }
                    .chartXAxis {
                        AxisMarks { v in
                            AxisGridLine().foregroundStyle(.separator.opacity(0.3))
                            AxisValueLabel {
                                if let d = v.as(Double.self) {
                                    Text(Formatters.signedPercent(d))
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                    .chartYAxis {
                        AxisMarks(position: .leading) { _ in
                            AxisGridLine().foregroundStyle(.separator.opacity(0.3))
                            AxisValueLabel().foregroundStyle(.secondary)
                        }
                    }
                    .frame(height: 200)
                }
            }
        }
    }

    private var histogramBins: [HistogramBin] {
        let returns = analytics.points.dropFirst().map { $0.periodReturn }.filter { $0 != 0 || analytics.points.count <= 2 }
        guard returns.count >= 2 else { return [] }
        let minR = returns.min() ?? 0
        let maxR = returns.max() ?? 0
        let spread = max(maxR - minR, 0.0001)
        let binCount = min(12, max(5, returns.count / 2))
        let width = spread / Double(binCount)
        var bins: [HistogramBin] = (0..<binCount).map { i in
            let start = minR + Double(i) * width
            return HistogramBin(id: i, start: start, end: start + width, count: 0)
        }
        for r in returns {
            var idx = Int(((r - minR) / width).rounded(.down))
            if idx >= binCount { idx = binCount - 1 }
            if idx < 0 { idx = 0 }
            bins[idx].count += 1
        }
        return bins
    }

    private var activityFooter: some View {
        let summary = store.history?.summary
        return DashboardCard {
            HStack(spacing: 24) {
                ActivityStat(label: "Cycles",   value: Formatters.integer(summary?.cycles),          icon: "repeat")
                Divider().frame(height: 24)
                ActivityStat(label: "Submitted", value: Formatters.integer(summary?.submittedOrders), icon: "paperplane.fill", color: Palette.positive)
                Divider().frame(height: 24)
                ActivityStat(label: "Rejected",  value: Formatters.integer(summary?.rejectedOrders),  icon: "shield.lefthalf.filled", color: Palette.negative)
                Divider().frame(height: 24)
                ActivityStat(label: "Snapshots", value: Formatters.integer(fullAnalytics.points.count), icon: "camera.aperture")
                Spacer()
            }
        }
    }
}

private struct ActivityStat: View {
    var label: String
    var value: String
    var icon: String
    var color: Color = Palette.portfolio

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: icon)
                .foregroundStyle(color)
                .frame(width: 22, height: 22)
                .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 6))
            VStack(alignment: .leading, spacing: 0) {
                Text(value).font(.headline.monospacedDigit())
                Text(label).font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

private struct HistogramBin: Identifiable, Equatable {
    var id: Int
    var start: Double
    var end: Double
    var count: Int
    var midpoint: Double { (start + end) / 2 }
}

private enum PerformanceRange: String, CaseIterable, Identifiable {
    case day
    case fiveDays
    case month
    case threeMonths
    case yearToDate
    case year
    case all

    var id: String { rawValue }

    var shortTitle: String {
        switch self {
        case .day: "1D"
        case .fiveDays: "5D"
        case .month: "1M"
        case .threeMonths: "3M"
        case .yearToDate: "YTD"
        case .year: "1Y"
        case .all: "ALL"
        }
    }

    func cutoffDate(endingAt endDate: Date) -> Date? {
        let calendar = Calendar.current
        switch self {
        case .day:
            return calendar.date(byAdding: .day, value: -1, to: endDate)
        case .fiveDays:
            return calendar.date(byAdding: .day, value: -5, to: endDate)
        case .month:
            return calendar.date(byAdding: .month, value: -1, to: endDate)
        case .threeMonths:
            return calendar.date(byAdding: .month, value: -3, to: endDate)
        case .yearToDate:
            return calendar.date(from: calendar.dateComponents([.year], from: endDate))
        case .year:
            return calendar.date(byAdding: .year, value: -1, to: endDate)
        case .all:
            return nil
        }
    }
}
