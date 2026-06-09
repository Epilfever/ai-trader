import SwiftUI

struct OptionsAnalyticsView: View {
    @EnvironmentObject private var store: DashboardStore
    @State private var selectedUnderlying: String = "All"

    private var analytics: [String: OptionAnalyticsSummary] {
        store.status?.optionAnalytics ?? [:]
    }

    private var exposure: PortfolioOptionExposure? {
        store.status?.portfolioOptionExposure
    }

    private var underlyingSymbols: [String] {
        analytics.keys.sorted()
    }

    private var filteredContracts: [OptionContractAnalytics] {
        let rows = analytics.flatMap { symbol, summary in
            (summary.contracts ?? []).map { row in
                var copy = row
                if copy.underlying == nil { copy.underlying = symbol }
                return copy
            }
        }
        let scoped = selectedUnderlying == "All"
            ? rows
            : rows.filter { ($0.underlying ?? "") == selectedUnderlying }
        return scoped.sorted { lhs, rhs in
            let leftLiquidity = lhs.liquidityScore ?? -1
            let rightLiquidity = rhs.liquidityScore ?? -1
            if leftLiquidity != rightLiquidity { return leftLiquidity > rightLiquidity }
            let leftEdge = lhs.modelEdgePct ?? -999
            let rightEdge = rhs.modelEdgePct ?? -999
            if leftEdge != rightEdge { return leftEdge > rightEdge }
            return (lhs.symbol ?? "") < (rhs.symbol ?? "")
        }
    }

    private var surfaceSlices: [(symbol: String, slice: VolatilitySurfaceSlice)] {
        analytics.flatMap { symbol, summary in
            (summary.surface?.slices ?? []).map { (symbol, $0) }
        }
        .sorted {
            if $0.symbol != $1.symbol { return $0.symbol < $1.symbol }
            return ($0.slice.dte ?? 0) < ($1.slice.dte ?? 0)
        }
    }

    private var openOptionPositions: [OptionExposurePosition] {
        exposure?.positions ?? []
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Options Analytics",
                    subtitle: "\(underlyingSymbols.count) underlyings tracked · \(filteredContracts.count) contracts in scope",
                    systemImage: "function"
                )

                if analytics.isEmpty && openOptionPositions.isEmpty {
                    DashboardCard {
                        ContentUnavailableView(
                            "No options analytics yet",
                            systemImage: "function",
                            description: Text("Run or refresh the bot with options enabled to populate Greeks, volatility, scenarios, and contract diagnostics.")
                        )
                        .frame(minHeight: 260)
                    }
                } else {
                    portfolioGreeksHeaderAndGrid
                    underlyingFilter
                    volatilityRegimeMatrix
                    contractDetailTable
                    HStack(alignment: .top, spacing: 14) {
                        surfaceDiagnosticPanel
                        openOptionExposurePanel
                    }
                }
            }
            .padding(18)
        }
        .background(.background)
    }

    private var portfolioGreeksHeaderAndGrid: some View {
        let net = exposure?.netConvexity?.replacingOccurrences(of: "_", with: " ") ?? "flat"
        return VStack(alignment: .leading, spacing: 12) {
            SectionHeader(
                title: "Portfolio Greeks",
                systemImage: "sum",
                subtitle: "Current option-book exposure, aggregated from open option positions"
            ) {
                Pill(text: net, color: convexityColor(exposure?.netConvexity), systemImage: "waveform.path.ecg")
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 5), spacing: 14) {
                KPITile(
                    title: "Delta $",
                    value: Formatters.compactDollars(exposure?.totalDeltaDollars),
                    subtitle: "directional exposure",
                    icon: "arrow.left.and.right",
                    accent: Palette.portfolio
                )
                KPITile(
                    title: "Gamma / 1%",
                    value: Formatters.compactDollars(exposure?.totalGammaDollars1Pct),
                    subtitle: "vol convexity",
                    icon: "waveform.path.ecg",
                    accent: Palette.qqq
                )
                KPITile(
                    title: "Theta / day",
                    value: Formatters.compactDollars(exposure?.totalThetaPerDay),
                    subtitle: "time decay",
                    icon: "hourglass",
                    accent: tone(exposure?.totalThetaPerDay)
                )
                KPITile(
                    title: "Vega / vol pt",
                    value: Formatters.compactDollars(exposure?.totalVegaPerVolPoint),
                    subtitle: "vol sensitivity",
                    icon: "speedometer",
                    accent: Palette.spy
                )
                KPITile(
                    title: "Open Option Legs",
                    value: "\(openOptionPositions.count)",
                    subtitle: "active positions",
                    icon: "scope",
                    accent: .secondary
                )
            }
        }
    }

    private var underlyingFilter: some View {
        DashboardCard(padding: 10) {
            HStack(spacing: 12) {
                Label("Filter by Underlying", systemImage: "line.3.horizontal.decrease.circle")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.secondary)
                
                Picker("Underlying", selection: $selectedUnderlying) {
                    Text("All Underlyings").tag("All")
                    ForEach(underlyingSymbols, id: \.self) { symbol in
                        Text(symbol).tag(symbol)
                    }
                }
                .pickerStyle(.menu)
                .frame(width: 160)
                
                Spacer()
                
                Text("\(filteredContracts.count) contracts in scope")
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
        }
    }

    private var volatilityRegimeMatrix: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Volatility Regime Matrix",
                    systemImage: "chart.line.flattrend.xyaxis",
                    subtitle: "IV richness, stochastic-volatility forecast, and surface stability by underlying"
                )
                
                Grid(alignment: .leading, horizontalSpacing: 18, verticalSpacing: 8) {
                    GridRow {
                        Text("Symbol").gridHeaderStyle()
                        Text("Regime").gridHeaderStyle()
                        Text("Median IV").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Realized").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("IV-RV").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Heston Vol").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Vol-of-Vol").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Read").gridHeaderStyle()
                    }
                    
                    Divider().opacity(0.6)
                    
                    ForEach(underlyingSymbols, id: \.self) { symbol in
                        if let summary = analytics[symbol] {
                            let calibration = summary.calibration
                            let stochastic = summary.stochasticVolatility
                            GridRow {
                                Text(symbol)
                                    .font(.subheadline.weight(.semibold))
                                
                                Pill(text: calibration?.regime?.replacingOccurrences(of: "_", with: " ") ?? "unknown",
                                     color: regimeColor(calibration?.regime))
                                
                                metricText(percent(calibration?.medianIV))
                                    .gridCellAnchor(.trailing)
                                
                                metricText(percent(calibration?.realizedVol))
                                    .gridCellAnchor(.trailing)
                                
                                metricText(percent(calibration?.ivRealizedPremium))
                                    .foregroundStyle(tone(calibration?.ivRealizedPremium))
                                    .gridCellAnchor(.trailing)
                                
                                metricText(percent(stochastic?.hestonStyleVolForecast))
                                    .gridCellAnchor(.trailing)
                                
                                metricText(percent(stochastic?.volOfVolProxy))
                                    .gridCellAnchor(.trailing)
                                
                                Text(stochastic?.interpretation ?? stochastic?.reason ?? "No stochastic-volatility read.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                                    .truncationMode(.tail)
                            }
                            Divider().opacity(0.2)
                        }
                    }
                }
            }
        }
    }

    private var contractDetailTable: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Contract Drilldown",
                    systemImage: "list.bullet.rectangle.portrait",
                    subtitle: "Sorted by liquidity, then model edge; use this to decide if option convexity beats stock exposure"
                )
                
                Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
                    GridRow {
                        Text("Contract").gridHeaderStyle()
                        Text("Shape").gridHeaderStyle()
                        Text("IV / Edge").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Greeks").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Decay / Gamma").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Scenario").gridHeaderStyle().gridCellAnchor(.trailing)
                        Text("Liquidity").gridHeaderStyle().gridCellAnchor(.trailing)
                    }
                    
                    Divider().opacity(0.6)
                    
                    ForEach(Array(filteredContracts.prefix(32).enumerated()), id: \.offset) { _, contract in
                        GridRow(alignment: .top) {
                            // Column 1: Contract Details
                            VStack(alignment: .leading, spacing: 3) {
                                HStack(spacing: 6) {
                                    Text(contract.symbol ?? "Unknown")
                                        .font(.subheadline.monospaced().weight(.semibold))
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                    Pill(text: contract.type ?? "?", color: contract.type == "put" ? Palette.negative : Palette.positive)
                                }
                                Text("\(contract.underlying ?? "?") · breakeven \(Formatters.dollars(contract.breakevenPrice)) · 1SD move \(Formatters.dollars(contract.expectedMove1SD))")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                            
                            // Column 2: Shape
                            VStack(alignment: .leading, spacing: 3) {
                                Text("\(contract.dte ?? 0)d")
                                    .font(.caption.monospacedDigit().weight(.semibold))
                                Text("mny \(percent(contract.moneyness))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            
                            // Column 3: IV / Edge
                            VStack(alignment: .trailing, spacing: 3) {
                                metricText(percent(contract.iv))
                                Text("edge \(percent(contract.modelEdgePct))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(tone(contract.modelEdgePct))
                            }
                            .gridCellAnchor(.trailing)
                            
                            // Column 4: Greeks
                            VStack(alignment: .trailing, spacing: 3) {
                                Text("D \(num(contract.greeks?.delta))  G \(num(contract.greeks?.gamma))")
                                    .font(.caption.monospacedDigit())
                                Text("V \(num(contract.greeks?.vega))  T \(num(contract.greeks?.theta))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            .gridCellAnchor(.trailing)
                            
                            // Column 5: Decay / Gamma
                            VStack(alignment: .trailing, spacing: 3) {
                                Text("theta \(percent(contract.thetaPctOfPremiumPerDay))")
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(tone(contract.thetaPctOfPremiumPerDay))
                                Text("gamma risk \(percent(contract.gammaRiskScore))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(riskColor(contract.gammaRiskScore))
                            }
                            .gridCellAnchor(.trailing)
                            
                            // Column 6: Scenario
                            VStack(alignment: .trailing, spacing: 3) {
                                Text("pWin \(percent(contract.scenario?.probProfit))  exp \(percent(contract.scenario?.expectedReturnPct))")
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(tone(contract.scenario?.expectedReturnPct))
                                Text("p05 \(percent(contract.scenario?.p05ReturnPct))  p95 \(percent(contract.scenario?.p95ReturnPct))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            .gridCellAnchor(.trailing)
                            
                            // Column 7: Liquidity
                            VStack(alignment: .trailing, spacing: 5) {
                                Text(num(contract.liquidityScore))
                                    .font(.caption.monospacedDigit().weight(.semibold))
                                    .foregroundStyle(liquidityColor(contract.liquidityScore))
                                ProgressView(value: max(0, min(1, contract.liquidityScore ?? 0)))
                                    .tint(liquidityColor(contract.liquidityScore))
                                    .frame(width: 70)
                            }
                            .gridCellAnchor(.trailing)
                        }
                        
                        Divider().opacity(0.2)
                    }
                }
            }
        }
    }

    private var surfaceDiagnosticPanel: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Surface Diagnostics",
                    systemImage: "point.3.connected.trianglepath.dotted",
                    subtitle: "SABR-style skew and smile curvature by maturity"
                )
                if surfaceSlices.isEmpty {
                    Text("No surface slices available.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(Array(surfaceSlices.prefix(14).enumerated()), id: \.offset) { _, item in
                        surfaceSliceRow(symbol: item.symbol, slice: item.slice)
                    }
                }
            }
        }
    }

    private func surfaceSliceRow(symbol: String, slice: VolatilitySurfaceSlice) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(symbol).font(.caption.weight(.semibold))
                Text("\(slice.type ?? "?") · \(slice.dte ?? 0)d · \(slice.contracts ?? 0) contracts")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Spacer()
                Text("ATM \(percent(slice.atmIV))")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            HStack(spacing: 8) {
                surfaceBar(label: "skew", value: slice.sabrStyleSkew, color: tone(slice.sabrStyleSkew))
                surfaceBar(label: "curve", value: slice.sabrStyleCurvature, color: tone(slice.sabrStyleCurvature))
            }
        }
        .padding(.vertical, 4)
    }

    private var openOptionExposurePanel: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Open Option Legs",
                    systemImage: "scope",
                    subtitle: "Position-level Greek contribution"
                )
                if openOptionPositions.isEmpty {
                    Text("No open option positions. Contract analytics still help the AI compare option convexity against stock exposure.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(openOptionPositions) { position in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(position.symbol).font(.caption.monospaced().weight(.semibold))
                                Spacer()
                                Text("qty \(Formatters.number(position.qty, digits: 0))")
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            HStack {
                                exposureChip("Delta", Formatters.compactDollars(position.deltaDollars), Palette.portfolio)
                                exposureChip("Gamma", Formatters.compactDollars(position.gammaDollars1Pct), Palette.qqq)
                                exposureChip("Theta", Formatters.compactDollars(position.thetaPerDay), tone(position.thetaPerDay))
                                exposureChip("Vega", Formatters.compactDollars(position.vegaPerVolPoint), Palette.spy)
                            }
                        }
                        Divider().opacity(0.25)
                    }
                }
            }
        }
    }

    private func exposureChip(_ label: String, _ value: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value).font(.caption.monospacedDigit().weight(.semibold)).foregroundStyle(color)
            Text(label).font(.caption2).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(7)
        .background(color.opacity(0.08), in: RoundedRectangle(cornerRadius: 5))
    }

    private func surfaceBar(label: String, value: Double?, color: Color) -> some View {
        let magnitude = min(abs(value ?? 0) * 10, 1)
        return VStack(alignment: .leading, spacing: 3) {
            HStack {
                Text(label).font(.caption2).foregroundStyle(.secondary)
                Spacer()
                Text(num(value)).font(.caption2.monospacedDigit()).foregroundStyle(color)
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.secondary.opacity(0.12))
                    Capsule()
                        .fill(color)
                        .frame(width: max(3, geo.size.width * magnitude))
                }
            }
            .frame(height: 5)
        }
    }

    private func metricText(_ value: String) -> Text {
        Text(value).font(.caption.monospacedDigit())
    }

    private func percent(_ value: Double?) -> String {
        guard let value else { return "-" }
        return String(format: "%.1f%%", value * 100)
    }

    private func num(_ value: Double?) -> String {
        Formatters.number(value, digits: 2)
    }

    private func tone(_ value: Double?) -> Color {
        guard let value else { return .secondary }
        if value > 0 { return Palette.positive }
        if value < 0 { return Palette.negative }
        return .secondary
    }

    private func convexityColor(_ value: String?) -> Color {
        switch value {
        case "long_gamma": Palette.positive
        case "short_gamma": Palette.negative
        default: .secondary
        }
    }

    private func regimeColor(_ regime: String?) -> Color {
        switch regime {
        case "implied_cheap": Palette.positive
        case "implied_rich": Palette.negative
        case "balanced": Palette.qqq
        default: .secondary
        }
    }

    private func liquidityColor(_ value: Double?) -> Color {
        guard let value else { return .secondary }
        if value >= 0.65 { return Palette.positive }
        if value >= 0.35 { return Palette.spy }
        return Palette.negative
    }

    private func riskColor(_ value: Double?) -> Color {
        guard let value else { return .secondary }
        if value >= 0.75 { return Palette.negative }
        if value >= 0.35 { return Palette.spy }
        return Palette.positive
    }
}

private extension Text {
    func gridHeaderStyle() -> some View {
        self.font(.caption2.weight(.bold))
            .tracking(0.5)
            .foregroundStyle(.secondary)
    }
}
