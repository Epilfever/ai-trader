import Foundation

/// A single normalized point on the equity timeline.
struct EquityPoint: Identifiable, Equatable {
    let id: String
    let date: Date
    let equity: Double
    let cash: Double
    let buyingPower: Double
    let spy: Double?
    let qqq: Double?
    /// Equity rebased to 100 at the start of the visible window.
    var portfolioNormalized: Double = 100
    var spyNormalized: Double?
    var qqqNormalized: Double?
    /// Drawdown from rolling peak, in fractional terms (e.g. -0.043 = -4.3%).
    var drawdown: Double = 0
    /// Period-over-period return.
    var periodReturn: Double = 0
}

struct AnalyticsResult {
    var points: [EquityPoint]
    /// Cumulative return over the window (fractional).
    var totalReturn: Double?
    var spyReturn: Double?
    var qqqReturn: Double?
    /// Alpha vs SPY/QQQ — strategy return minus benchmark return.
    var alphaVsSpy: Double?
    var alphaVsQqq: Double?
    /// Maximum peak-to-trough drawdown (fractional, negative number).
    var maxDrawdown: Double?
    /// Annualized volatility based on per-snapshot returns.
    var volatility: Double?
    /// Annualized Sharpe assuming 0% risk-free.
    var sharpe: Double?
    /// Best / worst single-period return.
    var bestPeriod: Double?
    var worstPeriod: Double?
    /// Fraction of positive return periods.
    var winRate: Double?
    /// Number of observation periods used.
    var periodCount: Int

    static let empty = AnalyticsResult(
        points: [],
        totalReturn: nil, spyReturn: nil, qqqReturn: nil,
        alphaVsSpy: nil, alphaVsQqq: nil,
        maxDrawdown: nil, volatility: nil, sharpe: nil,
        bestPeriod: nil, worstPeriod: nil, winRate: nil,
        periodCount: 0
    )
}

enum AnalyticsEngine {
    /// Build full analytics from raw PerformancePoints, restricted to the requested window.
    static func analyze(rawPoints: [PerformancePoint], cutoff: Date?) -> AnalyticsResult {
        let parsed: [EquityPoint] = rawPoints.compactMap { p in
            guard let date = Formatters.parseISO(p.generatedAt) else { return nil }
            return EquityPoint(
                id: p.id,
                date: date,
                equity: p.equity,
                cash: p.cash,
                buyingPower: p.buyingPower,
                spy: p.spy,
                qqq: p.qqq
            )
        }.sorted { $0.date < $1.date }

        // Collapse near-duplicate snapshots (within 60s): keep only the last
        // sample of any tight cluster so the equity curve doesn't show
        // visual spikes when multiple snapshots land in the same minute
        // (e.g. auto-snapshot after a cycle + an explicit user snapshot).
        let deduped = deduplicate(parsed, withinSeconds: 60)

        guard !deduped.isEmpty else { return .empty }

        let windowed: [EquityPoint]
        if let cutoff {
            let filtered = deduped.filter { $0.date >= cutoff }
            windowed = filtered.isEmpty ? [deduped.last!] : filtered
        } else {
            windowed = deduped
        }

        guard let base = windowed.first else { return .empty }
        let baseEquity = base.equity
        let baseSpy = base.spy
        let baseQqq = base.qqq

        var enriched: [EquityPoint] = []
        var rollingPeak = baseEquity
        var prevEquity = baseEquity
        var periodReturns: [Double] = []

        for (idx, point) in windowed.enumerated() {
            var p = point
            p.portfolioNormalized = baseEquity != 0 ? (point.equity / baseEquity) * 100 : 100
            if let s = point.spy, let bs = baseSpy, bs != 0 { p.spyNormalized = (s / bs) * 100 }
            if let q = point.qqq, let bq = baseQqq, bq != 0 { p.qqqNormalized = (q / bq) * 100 }
            rollingPeak = max(rollingPeak, point.equity)
            p.drawdown = rollingPeak == 0 ? 0 : (point.equity - rollingPeak) / rollingPeak
            if idx > 0, prevEquity != 0 {
                let r = (point.equity - prevEquity) / prevEquity
                p.periodReturn = r
                periodReturns.append(r)
            }
            prevEquity = point.equity
            enriched.append(p)
        }

        let last = enriched.last!
        let totalReturn = baseEquity != 0 ? (last.equity - baseEquity) / baseEquity : nil
        let spyReturn: Double? = {
            guard let s = last.spy, let bs = baseSpy, bs != 0 else { return nil }
            return (s - bs) / bs
        }()
        let qqqReturn: Double? = {
            guard let q = last.qqq, let bq = baseQqq, bq != 0 else { return nil }
            return (q - bq) / bq
        }()

        let maxDD = enriched.map(\.drawdown).min() ?? 0
        let best = periodReturns.max()
        let worst = periodReturns.min()
        let wins = periodReturns.filter { $0 > 0 }.count
        let winRate = periodReturns.isEmpty ? nil : Double(wins) / Double(periodReturns.count)

        let mean = periodReturns.isEmpty ? 0 : periodReturns.reduce(0, +) / Double(periodReturns.count)
        let variance: Double
        if periodReturns.count > 1 {
            variance = periodReturns.map { pow($0 - mean, 2) }.reduce(0, +) / Double(periodReturns.count - 1)
        } else {
            variance = 0
        }
        let stdev = sqrt(variance)

        // Approximate annualization factor based on median time-between-snapshots.
        let annualization = annualizationFactor(for: enriched)
        let annVol = stdev * sqrt(annualization)
        let annReturn = mean * annualization
        let sharpe = annVol > 0 ? annReturn / annVol : nil

        return AnalyticsResult(
            points: enriched,
            totalReturn: totalReturn,
            spyReturn: spyReturn,
            qqqReturn: qqqReturn,
            alphaVsSpy: totalReturn.flatMap { tr in spyReturn.map { tr - $0 } },
            alphaVsQqq: totalReturn.flatMap { tr in qqqReturn.map { tr - $0 } },
            maxDrawdown: maxDD,
            volatility: annVol > 0 ? annVol : nil,
            sharpe: sharpe,
            bestPeriod: best,
            worstPeriod: worst,
            winRate: winRate,
            periodCount: periodReturns.count
        )
    }

    /// Collapse snapshots that arrive within `seconds` of each other into a
    /// single sample (the most recent one). Input must already be sorted
    /// ascending by date.
    static func deduplicate(_ points: [EquityPoint], withinSeconds seconds: TimeInterval) -> [EquityPoint] {
        guard seconds > 0, points.count > 1 else { return points }
        var out: [EquityPoint] = []
        out.reserveCapacity(points.count)
        for point in points {
            if let last = out.last, point.date.timeIntervalSince(last.date) <= seconds {
                // Replace the last entry with this newer one so we keep the
                // most up-to-date equity/benchmark values in the cluster.
                out.removeLast()
            }
            out.append(point)
        }
        return out
    }

    /// Approximate number of snapshot periods per year using the median spacing.
    private static func annualizationFactor(for points: [EquityPoint]) -> Double {
        guard points.count >= 2 else { return 252 }
        var gaps: [TimeInterval] = []
        for i in 1..<points.count {
            gaps.append(points[i].date.timeIntervalSince(points[i - 1].date))
        }
        let sorted = gaps.sorted()
        let median = sorted[sorted.count / 2]
        guard median > 0 else { return 252 }
        let secondsPerYear: Double = 365.25 * 24 * 3600
        return secondsPerYear / median
    }
}

/// Aggregated allocation of proposed orders by side / asset class.
struct AllocationSlice: Identifiable, Equatable {
    let id: String
    let label: String
    let notional: Double
    let count: Int
}

enum AllocationBuilder {
    static func bySymbol(_ orders: [OrderIntent]) -> [AllocationSlice] {
        let grouped = Dictionary(grouping: orders, by: { $0.symbol })
        return grouped.map { (symbol, group) in
            AllocationSlice(
                id: symbol,
                label: symbol,
                notional: group.reduce(0) { $0 + $1.notional },
                count: group.count
            )
        }
        .sorted { $0.notional > $1.notional }
    }

    static func bySide(_ orders: [OrderIntent]) -> [AllocationSlice] {
        let grouped = Dictionary(grouping: orders, by: { $0.side.lowercased() })
        return grouped.map { (side, group) in
            AllocationSlice(
                id: side,
                label: side.capitalized,
                notional: group.reduce(0) { $0 + $1.notional },
                count: group.count
            )
        }
        .sorted { $0.notional > $1.notional }
    }
}
