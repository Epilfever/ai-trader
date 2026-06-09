import Charts
import SwiftUI

/// Style switch for the equity chart: rebased to 100 or absolute dollars.
enum EquityChartMode {
    case normalized
    case absolute
}

/// A reusable equity-vs-benchmarks chart with a smooth hover cursor
/// that snaps the callout to the nearest data point but draws the
/// rule line at the data point's actual X (so cursor and indicator
/// stay visually aligned).
///
/// Hover state is local to this view, so two of these stacked never
/// ghost-hover each other (which was the bug before).
struct InteractiveEquityChart: View {
    var points: [EquityPoint]
    var showSPY: Bool
    var showQQQ: Bool
    var mode: EquityChartMode
    var height: CGFloat = 320

    @State private var hoveredID: String?

    private var hoveredPoint: EquityPoint? {
        guard let hoveredID else { return nil }
        return points.first(where: { $0.id == hoveredID })
    }

    private var baseEquity: Double {
        points.first?.equity ?? 0
    }

    private func yValue(for point: EquityPoint) -> Double {
        switch mode {
        case .normalized: return point.portfolioNormalized
        case .absolute:   return point.equity
        }
    }

    private func benchmarkAbsolute(_ normalized: Double?) -> Double? {
        guard let normalized, baseEquity > 0 else { return nil }
        return (normalized / 100.0) * baseEquity
    }

    private func benchmarkYValue(spy: Double?, qqq: Double?) -> (Double?, Double?) {
        switch mode {
        case .normalized: return (spy, qqq)
        case .absolute:   return (benchmarkAbsolute(spy), benchmarkAbsolute(qqq))
        }
    }

    /// Compute a padded Y domain so a near-flat curve doesn't visually
    /// collapse to a single line at the top or bottom of the chart.
    private var yDomain: ClosedRange<Double> {
        var ys: [Double] = []
        for p in points {
            ys.append(yValue(for: p))
            let (s, q) = benchmarkYValue(spy: p.spyNormalized, qqq: p.qqqNormalized)
            if showSPY, let s { ys.append(s) }
            if showQQQ, let q { ys.append(q) }
        }
        guard let lo = ys.min(), let hi = ys.max(), !ys.isEmpty else {
            switch mode {
            case .normalized: return 95...105
            case .absolute:   return 0...1
            }
        }
        let span = hi - lo
        let minPad: Double = {
            switch mode {
            case .normalized: return 0.5
            case .absolute:   return max(hi * 0.005, 1.0)
            }
        }()
        let pad = max(span * 0.10, minPad)
        return (lo - pad)...(hi + pad)
    }

    var body: some View {
        chart
            .frame(height: height)
    }

    private var chart: some View {
        Chart {
            ForEach(points) { point in
                let portfolioY = yValue(for: point)
                AreaMark(
                    x: .value("Time", point.date),
                    yStart: .value("Base", yDomain.lowerBound),
                    yEnd: .value("Portfolio", portfolioY)
                )
                .foregroundStyle(
                    LinearGradient(
                        colors: [Palette.portfolio.opacity(0.35), Palette.portfolio.opacity(0.02)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
                .interpolationMethod(.monotone)

                LineMark(
                    x: .value("Time", point.date),
                    y: .value("Portfolio", portfolioY)
                )
                .foregroundStyle(Palette.portfolio)
                .lineStyle(StrokeStyle(lineWidth: 2.2))
                .interpolationMethod(.monotone)

                let (spyY, qqqY) = benchmarkYValue(spy: point.spyNormalized, qqq: point.qqqNormalized)
                if showSPY, let spyY {
                    LineMark(
                        x: .value("Time", point.date),
                        y: .value("SPY", spyY),
                        series: .value("Series", "SPY")
                    )
                    .foregroundStyle(Palette.spy)
                    .lineStyle(StrokeStyle(lineWidth: 1.4, dash: [4, 3]))
                    .interpolationMethod(.monotone)
                }
                if showQQQ, let qqqY {
                    LineMark(
                        x: .value("Time", point.date),
                        y: .value("QQQ", qqqY),
                        series: .value("Series", "QQQ")
                    )
                    .foregroundStyle(Palette.qqq)
                    .lineStyle(StrokeStyle(lineWidth: 1.4, dash: [4, 3]))
                    .interpolationMethod(.monotone)
                }
            }

            if mode == .normalized {
                RuleMark(y: .value("Baseline", 100))
                    .foregroundStyle(.secondary.opacity(0.35))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 4]))
            }

            if let last = points.last {
                PointMark(
                    x: .value("Time", last.date),
                    y: .value("Portfolio", yValue(for: last))
                )
                .foregroundStyle(Palette.portfolio)
                .symbolSize(80)
                .annotation(position: .top, alignment: .leading) {
                    Text(lastLabel(for: last))
                        .font(.caption.monospacedDigit().weight(.semibold))
                        .padding(.horizontal, 6).padding(.vertical, 2)
                        .background(Palette.portfolio.opacity(0.15), in: Capsule())
                        .foregroundStyle(Palette.portfolio)
                }
            }

            if let hovered = hoveredPoint {
                RuleMark(x: .value("Hovered", hovered.date))
                    .foregroundStyle(.secondary.opacity(0.55))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    .annotation(
                        position: .top,
                        alignment: .center,
                        spacing: 6,
                        overflowResolution: .init(
                            x: .fit(to: .chart),
                            y: .disabled
                        )
                    ) {
                        hoverCallout(for: hovered)
                    }
                PointMark(
                    x: .value("Hovered", hovered.date),
                    y: .value("Portfolio", yValue(for: hovered))
                )
                .foregroundStyle(Palette.portfolio)
                .symbolSize(110)
            }
        }
        .chartYScale(domain: yDomain)
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: 6)) { value in
                AxisGridLine().foregroundStyle(.separator.opacity(0.5))
                AxisTick().foregroundStyle(.separator)
                AxisValueLabel(format: .dateTime.month(.abbreviated).day().hour())
                    .foregroundStyle(.secondary)
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading, values: .automatic(desiredCount: 6)) { value in
                AxisGridLine().foregroundStyle(.separator.opacity(0.4))
                AxisValueLabel {
                    if let v = value.as(Double.self) {
                        Text(yAxisLabel(v))
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
        .chartOverlay { proxy in
            GeometryReader { geo in
                Rectangle().fill(.clear).contentShape(Rectangle())
                    .onContinuousHover { phase in
                        switch phase {
                        case .active(let location):
                            updateHover(at: location, in: geo, proxy: proxy)
                        case .ended:
                            hoveredID = nil
                        }
                    }
            }
        }
    }

    private func updateHover(at location: CGPoint, in geo: GeometryProxy, proxy: ChartProxy) {
        guard let plotAnchor = proxy.plotFrame else { return }
        let plotRect = geo[plotAnchor]
        // Reject hover outside the plot rect entirely.
        guard plotRect.contains(location) else {
            hoveredID = nil
            return
        }
        let xInPlot = location.x - plotRect.minX
        guard let date: Date = proxy.value(atX: xInPlot, as: Date.self) else {
            hoveredID = nil
            return
        }
        let nearest = nearest(to: date, in: points)
        hoveredID = nearest?.id
    }

    private func nearest(to date: Date, in points: [EquityPoint]) -> EquityPoint? {
        points.min(by: { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) })
    }

    private func yAxisLabel(_ value: Double) -> String {
        switch mode {
        case .normalized: return Formatters.number(value, digits: 1)
        case .absolute:   return Formatters.compactDollars(value)
        }
    }

    private func lastLabel(for point: EquityPoint) -> String {
        switch mode {
        case .normalized: return Formatters.number(point.portfolioNormalized)
        case .absolute:   return Formatters.compactDollars(point.equity)
        }
    }

    private func hoverCallout(for point: EquityPoint) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(point.date.formatted(date: .abbreviated, time: .shortened))
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.secondary)
            HStack(spacing: 10) {
                calloutCell(
                    color: Palette.portfolio,
                    label: "AI",
                    primary: portfolioPrimary(point),
                    secondary: portfolioSecondary(point)
                )
                if showSPY, let s = point.spyNormalized {
                    calloutCell(
                        color: Palette.spy,
                        label: "SPY",
                        primary: benchmarkPrimary(normalized: s),
                        secondary: benchmarkSecondary(normalized: s)
                    )
                }
                if showQQQ, let q = point.qqqNormalized {
                    calloutCell(
                        color: Palette.qqq,
                        label: "QQQ",
                        primary: benchmarkPrimary(normalized: q),
                        secondary: benchmarkSecondary(normalized: q)
                    )
                }
            }
        }
        .padding(8)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(.separator, lineWidth: 1))
        .fixedSize()
    }

    private func portfolioPrimary(_ point: EquityPoint) -> String {
        switch mode {
        case .normalized: return Formatters.number(point.portfolioNormalized)
        case .absolute:   return Formatters.dollars(point.equity)
        }
    }

    private func portfolioSecondary(_ point: EquityPoint) -> String? {
        switch mode {
        case .normalized: return Formatters.compactDollars(point.equity)
        case .absolute:
            // Show the % vs baseline as secondary in the absolute view.
            if baseEquity > 0 {
                let pct = (point.equity - baseEquity) / baseEquity
                return Formatters.signedPercent(pct)
            }
            return nil
        }
    }

    private func benchmarkPrimary(normalized: Double) -> String {
        switch mode {
        case .normalized: return Formatters.number(normalized)
        case .absolute:
            if let abs = benchmarkAbsolute(normalized) {
                return Formatters.dollars(abs)
            }
            return Formatters.number(normalized)
        }
    }

    private func benchmarkSecondary(normalized: Double) -> String? {
        let pct = (normalized - 100) / 100
        return Formatters.signedPercent(pct)
    }

    private func calloutCell(color: Color, label: String, primary: String, secondary: String?) -> some View {
        HStack(spacing: 4) {
            Circle().fill(color).frame(width: 6, height: 6)
            VStack(alignment: .leading, spacing: 0) {
                Text(label).font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                Text(primary).font(.caption.monospacedDigit())
                if let secondary {
                    Text(secondary)
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
        }
    }
}
