import SwiftUI

struct HoldingsView: View {
    @EnvironmentObject private var store: DashboardStore

    private var positions: [PositionSnapshot] {
        store.status?.positions ?? []
    }

    private var account: Account? {
        store.status?.account
    }

    private var totalMarketValue: Double {
        positions.reduce(0) { $0 + $1.marketValue }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Holdings",
                    subtitle: store.status.map { "\($0.broker) account positions" } ?? "Broker positions",
                    systemImage: "briefcase"
                )

                accountKPIs

                riskStateCard
                optionsAnalyticsCard

                if positions.isEmpty {
                    DashboardCard {
                        ContentUnavailableView(
                            "No open positions",
                            systemImage: "tray",
                            description: Text("Once the bot executes orders, your live broker positions will appear here.")
                        )
                        .frame(minHeight: 240)
                    }
                } else {
                    allocationCard
                    sectorMixCard
                    positionsTable
                }
            }
            .padding(18)
        }
        .background(.background)
    }

    private var accountKPIs: some View {
        let equity = account?.equity
        let cash = account?.cash
        let buyingPower = account?.buyingPower
        let invested = (equity ?? 0) - (cash ?? 0)
        let investedPct: Double? = (equity ?? 0) > 0 ? invested / (equity ?? 1) : nil

        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "Equity",
                value: Formatters.dollars(equity),
                subtitle: "broker reported",
                delta: nil, deltaText: nil,
                icon: "chart.line.uptrend.xyaxis",
                accent: Palette.portfolio
            )
            KPITile(
                title: "Cash",
                value: Formatters.dollars(cash),
                subtitle: cash.map { _ in "\(positions.count) positions" },
                delta: nil, deltaText: nil,
                icon: "banknote",
                accent: Palette.positive
            )
            KPITile(
                title: "Invested",
                value: Formatters.dollars(invested),
                subtitle: investedPct.map { Formatters.signedPercent($0) + " of equity" },
                delta: investedPct, deltaText: nil,
                icon: "square.stack.3d.up",
                accent: Palette.qqq
            )
            KPITile(
                title: "Buying Power",
                value: Formatters.dollars(buyingPower),
                subtitle: nil,
                delta: nil, deltaText: nil,
                icon: "dollarsign.circle",
                accent: Palette.spy
            )
        }
    }

    private var allocationCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Allocation",
                    systemImage: "chart.pie",
                    subtitle: "\(positions.count) positions · \(Formatters.dollars(totalMarketValue)) market value"
                )
                allocationBar
                allocationLegend
            }
        }
    }

    private var allocationBar: some View {
        let total = max(totalMarketValue + (account?.cash ?? 0), 1)
        return GeometryReader { geo in
            HStack(spacing: 2) {
                ForEach(Array(positions.enumerated()), id: \.element.id) { index, position in
                    let width = max(geo.size.width * CGFloat(position.marketValue / total), 4)
                    Rectangle()
                        .fill(allocationColor(for: index))
                        .frame(width: width)
                }
                if let cash = account?.cash, cash > 0 {
                    let width = max(geo.size.width * CGFloat(cash / total), 4)
                    Rectangle()
                        .fill(Color.secondary.opacity(0.35))
                        .frame(width: width)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 4))
        }
        .frame(height: 14)
    }

    private var allocationLegend: some View {
        let totalEquity = max((account?.equity ?? 0), 1)
        return FlowingHStack(spacing: 12) {
            ForEach(Array(positions.enumerated()), id: \.element.id) { index, position in
                legendChip(
                    color: allocationColor(for: index),
                    symbol: position.symbol,
                    pct: position.marketValue / totalEquity
                )
            }
            if let cash = account?.cash, cash > 0 {
                legendChip(color: Color.secondary.opacity(0.35), symbol: "CASH", pct: cash / totalEquity)
            }
        }
    }

    private func legendChip(color: Color, symbol: String, pct: Double) -> some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(symbol).font(.caption2.weight(.semibold))
            Text(Formatters.signedPercent(pct))
                .font(.caption2.monospacedDigit())
                .foregroundStyle(.secondary)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(color.opacity(0.12), in: Capsule())
        .overlay(Capsule().strokeBorder(color.opacity(0.3), lineWidth: 1))
    }

    private func allocationColor(for index: Int) -> Color {
        let palette: [Color] = [Palette.portfolio, Palette.qqq, Palette.spy, Palette.positive, Palette.negative, Palette.drawdown]
        return palette[index % palette.count]
    }

    @ViewBuilder
    private var riskStateCard: some View {
        if let risk = store.status?.riskState {
            let pauseActive = risk.pauseNewBuys == true
            let color: Color = pauseActive ? Palette.negative : Palette.positive
            DashboardCard {
                VStack(alignment: .leading, spacing: 10) {
                    SectionHeader(
                        title: "Risk State",
                        systemImage: "shield.checkerboard",
                        subtitle: pauseActive ? "New buys paused" : "All gates green"
                    ) {
                        Pill(
                            text: pauseActive ? "BUYS PAUSED" : "BUYS OPEN",
                            color: color,
                            systemImage: pauseActive ? "hand.raised.fill" : "checkmark"
                        )
                    }
                    HStack(spacing: 16) {
                        riskStat(label: "Drawdown",
                                 value: Formatters.signedPercent(risk.drawdownFromPeakPct),
                                 color: (risk.drawdownFromPeakPct ?? 0) < -0.02 ? Palette.negative : Palette.positive)
                        Divider().frame(height: 24)
                        riskStat(label: "Loss streak",
                                 value: "\(risk.lossStreak ?? 0)",
                                 color: (risk.lossStreak ?? 0) >= (risk.lossStreakCooldown ?? 3) ? Palette.negative : .secondary)
                        Divider().frame(height: 24)
                        riskStat(label: "Pause threshold",
                                 value: Formatters.signedPercent(risk.dailyDrawdownPausePct.map { -$0 }),
                                 color: .secondary)
                        Divider().frame(height: 24)
                        riskStat(label: "Flat threshold",
                                 value: Formatters.signedPercent(risk.drawdownFlatPct.map { -$0 }),
                                 color: .secondary)
                        Spacer()
                    }
                    if pauseActive, let reason = risk.pauseReason, !reason.isEmpty {
                        Text(reason)
                            .font(.caption)
                            .foregroundStyle(color)
                            .padding(8)
                            .background(color.opacity(0.10), in: RoundedRectangle(cornerRadius: 6))
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
        }
    }

    private func riskStat(label: String, value: String, color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value).font(.headline.monospacedDigit()).foregroundStyle(color)
            Text(label).font(.caption2).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder
    private var optionsAnalyticsCard: some View {
        let exposure = store.status?.portfolioOptionExposure
        let analytics = store.status?.optionAnalytics ?? [:]
        if exposure?.positions?.isEmpty == false || !analytics.isEmpty {
            DashboardCard {
                VStack(alignment: .leading, spacing: 12) {
                    SectionHeader(
                        title: "Options Analytics",
                        systemImage: "function",
                        subtitle: "\(analytics.count) underlyings · \(exposure?.netConvexity?.replacingOccurrences(of: "_", with: " ") ?? "no open option exposure")"
                    )

                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 4), spacing: 12) {
                        optionMetric(
                            label: "Delta $",
                            value: Formatters.dollars(exposure?.totalDeltaDollars),
                            color: Palette.portfolio
                        )
                        optionMetric(
                            label: "Gamma / 1%",
                            value: Formatters.dollars(exposure?.totalGammaDollars1Pct),
                            color: Palette.qqq
                        )
                        optionMetric(
                            label: "Theta / day",
                            value: Formatters.dollars(exposure?.totalThetaPerDay),
                            color: (exposure?.totalThetaPerDay ?? 0) < 0 ? Palette.negative : Palette.positive
                        )
                        optionMetric(
                            label: "Vega / vol pt",
                            value: Formatters.dollars(exposure?.totalVegaPerVolPoint),
                            color: Palette.spy
                        )
                    }

                    if !analytics.isEmpty {
                        Divider().opacity(0.4)
                        VStack(spacing: 8) {
                            ForEach(Array(analytics.keys.sorted().prefix(5)), id: \.self) { symbol in
                                if let summary = analytics[symbol] {
                                    optionUnderlyingRow(symbol: symbol, summary: summary)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private func optionMetric(label: String, value: String, color: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(value)
                .font(.headline.monospacedDigit())
                .foregroundStyle(color)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
            Text(label)
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(color.opacity(0.08), in: RoundedRectangle(cornerRadius: 6))
    }

    private func optionUnderlyingRow(symbol: String, summary: OptionAnalyticsSummary) -> some View {
        let calibration = summary.calibration
        let stochastic = summary.stochasticVolatility
        let top = summary.contracts?.prefix(2).compactMap { contract -> String? in
            guard let name = contract.symbol else { return nil }
            let prob = contract.scenario?.probProfit.map { "pWin \(Formatters.signedPercent($0))" }
            let liq = contract.liquidityScore.map { "liq \(Formatters.number($0, digits: 2))" }
            return ([name, prob, liq].compactMap { $0 }).joined(separator: " · ")
        }.joined(separator: " | ")
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text(symbol)
                    .font(.subheadline.weight(.semibold))
                Text(calibration?.regime?.replacingOccurrences(of: "_", with: " ") ?? "vol unknown")
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(optionRegimeColor(calibration?.regime))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(optionRegimeColor(calibration?.regime).opacity(0.10), in: Capsule())
                Spacer()
                Text("IV \(Formatters.signedPercent(calibration?.medianIV))")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                Text("Heston vol \(Formatters.signedPercent(stochastic?.hestonStyleVolForecast))")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            if let interpretation = stochastic?.interpretation, !interpretation.isEmpty {
                Text(interpretation)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
            if let top, !top.isEmpty {
                Text(top)
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
        }
        .padding(.vertical, 4)
    }

    private func optionRegimeColor(_ regime: String?) -> Color {
        switch regime {
        case "implied_cheap": return Palette.positive
        case "implied_rich": return Palette.negative
        case "balanced": return Palette.qqq
        default: return .secondary
        }
    }

    @ViewBuilder
    private var sectorMixCard: some View {
        if let exposure = store.status?.sectorExposurePct, !exposure.isEmpty {
            DashboardCard {
                VStack(alignment: .leading, spacing: 12) {
                    SectionHeader(
                        title: "Sector Mix",
                        systemImage: "chart.bar.fill",
                        subtitle: "\(exposure.count) sector\(exposure.count == 1 ? "" : "s") · cap: \(Formatters.signedPercent(store.status?.riskCaps?.maxSectorPct))"
                    )
                    let sortedExposure = exposure.sorted { $0.value > $1.value }
                    let maxSectorPct = store.status?.riskCaps?.maxSectorPct ?? 0.35
                    VStack(spacing: 6) {
                        ForEach(Array(sortedExposure.enumerated()), id: \.offset) { index, entry in
                            sectorBar(
                                sector: entry.key,
                                pct: entry.value,
                                cap: maxSectorPct,
                                color: allocationColor(for: index)
                            )
                        }
                    }
                }
            }
        }
    }

    private func sectorBar(sector: String, pct: Double, cap: Double, color: Color) -> some View {
        let overCap = pct > cap && cap > 0
        return VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 6) {
                Circle().fill(color).frame(width: 6, height: 6)
                Text(sector).font(.caption.weight(.semibold))
                Spacer()
                Text(Formatters.signedPercent(pct))
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(overCap ? Palette.negative : .secondary)
                if overCap {
                    Text("over cap")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(Palette.negative)
                }
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(color.opacity(0.15)).frame(height: 6)
                    Capsule()
                        .fill(overCap ? Palette.negative : color)
                        .frame(width: max(3, geo.size.width * min(1, pct / max(cap, 0.0001))), height: 6)
                    if cap > 0 {
                        Capsule()
                            .stroke(Color.secondary.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [2, 2]))
                            .frame(width: max(3, geo.size.width), height: 6)
                    }
                }
            }
            .frame(height: 6)
        }
    }

    private var positionsTable: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Positions",
                    systemImage: "list.bullet.rectangle",
                    subtitle: positions.isEmpty ? "None" : "\(positions.count) symbols"
                )
                headerRow
                Divider()
                ForEach(positions) { position in
                    positionRow(position)
                    Divider().opacity(0.4)
                }
            }
        }
    }

    private var headerRow: some View {
        HStack(spacing: 12) {
            Text("Symbol").columnHeader().frame(maxWidth: .infinity, alignment: .leading)
            Text("Qty").columnHeader().frame(width: 80, alignment: .trailing)
            Text("Avg Price").columnHeader().frame(width: 100, alignment: .trailing)
            Text("Last").columnHeader().frame(width: 100, alignment: .trailing)
            Text("Market Value").columnHeader().frame(width: 130, alignment: .trailing)
            Text("Unrealized").columnHeader().frame(width: 110, alignment: .trailing)
        }
    }

    private func positionRow(_ position: PositionSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text(position.symbol).font(.headline.weight(.semibold))
                        if let sector = position.sector, !sector.isEmpty {
                            Text(sector)
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 6).padding(.vertical, 2)
                                .background(Color.secondary.opacity(0.10), in: Capsule())
                        }
                    }
                    Text(position.qty < 0 ? "Short" : "Long")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                Text(Formatters.number(position.qty, digits: 2))
                    .monospacedDigit()
                    .frame(width: 80, alignment: .trailing)

                Text(Formatters.dollars(position.avgEntryPrice))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .frame(width: 100, alignment: .trailing)

                Text(Formatters.dollars(position.lastPrice))
                    .monospacedDigit()
                    .frame(width: 100, alignment: .trailing)

                Text(Formatters.dollars(position.marketValue))
                    .monospacedDigit()
                    .frame(width: 130, alignment: .trailing)

                unrealizedCell(position.unrealizedPct)
                    .frame(width: 110, alignment: .trailing)
            }
            if let plan = position.exitPlan {
                exitPlanRow(plan)
            }
        }
        .padding(.vertical, 6)
    }

    private func exitPlanRow(_ plan: ExitPlan) -> some View {
        let rec = plan.recommendation ?? "hold"
        let isHold = rec.lowercased().hasPrefix("hold")
        let isWarning = ["stop_hit", "down 1r", "down 7", "time_stop"].contains { rec.lowercased().contains($0) }
        let isProfitTake = ["target_hit", "up 2r", "up 20"].contains { rec.lowercased().contains($0) }
        let color: Color = isWarning ? Palette.negative
            : (isProfitTake ? Palette.positive
            : (isHold ? .secondary : Palette.qqq))
        return HStack(spacing: 8) {
            Image(systemName: isHold ? "pause.circle"
                : (isProfitTake ? "arrow.up.right.circle"
                : "exclamationmark.circle.fill"))
                .foregroundStyle(color)
                .font(.caption)
            Text(rec)
                .font(.caption.weight(.medium))
                .foregroundStyle(color)
            if let r = plan.currentRMultiple {
                Text("R: \(Formatters.number(r, digits: 2))")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            if let stop = plan.stopPrice {
                Text("stop \(Formatters.dollars(stop))")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            if let target = plan.targetPrice {
                Text("tgt \(Formatters.dollars(target))")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            if let days = plan.holdingDays, days > 0 {
                Text("\(Formatters.number(days, digits: 0))d held")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
    }

    private func unrealizedCell(_ pct: Double?) -> some View {
        let color: Color = {
            guard let pct else { return .secondary }
            if pct > 0 { return Palette.positive }
            if pct < 0 { return Palette.negative }
            return .secondary
        }()
        return Text(Formatters.signedPercent(pct))
            .font(.subheadline.monospacedDigit().weight(.medium))
            .foregroundStyle(color)
    }
}

private extension Text {
    func columnHeader() -> some View {
        self.font(.caption.weight(.semibold))
            .foregroundStyle(.secondary)
            .tracking(0.5)
    }
}

/// Simple wrapping HStack for legend chips. Stacks horizontally and wraps to next line when the width is exceeded.
struct FlowingHStack<Content: View>: View {
    var spacing: CGFloat = 8
    @ViewBuilder var content: Content

    var body: some View {
        FlowLayout(spacing: spacing) {
            content
        }
    }
}

private struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        return arrange(subviews: subviews, in: width).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let arrangement = arrange(subviews: subviews, in: bounds.width)
        for (index, frame) in arrangement.frames.enumerated() {
            let origin = CGPoint(x: bounds.minX + frame.origin.x, y: bounds.minY + frame.origin.y)
            subviews[index].place(at: origin, proposal: ProposedViewSize(frame.size))
        }
    }

    private func arrange(subviews: Subviews, in width: CGFloat) -> (frames: [CGRect], size: CGSize) {
        var frames: [CGRect] = []
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0
        var maxX: CGFloat = 0
        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x > 0 && x + size.width > width {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            frames.append(CGRect(origin: CGPoint(x: x, y: y), size: size))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
            maxX = max(maxX, x - spacing)
        }
        return (frames, CGSize(width: maxX, height: y + rowHeight))
    }
}
