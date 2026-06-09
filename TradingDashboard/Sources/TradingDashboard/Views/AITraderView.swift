import Charts
import SwiftUI

struct AITraderView: View {
    @EnvironmentObject private var store: DashboardStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "AI Trader",
                    subtitle: readiness,
                    systemImage: "brain.head.profile"
                )

                readinessRow
                actionsRow

                if let report = store.latestAIReport ?? store.status?.latestAICycle {
                    summaryRow(report)
                    if !report.proposed.isEmpty {
                        allocationCard(orders: report.proposed)
                    }
                    thesisCard(report)
                    ProposedOrdersTable(title: "AI Proposed Orders", orders: report.proposed)
                    RejectedOrdersView(rejections: report.rejected)
                } else {
                    DashboardCard {
                        ContentUnavailableView(
                            "No AI cycle yet",
                            systemImage: "brain",
                            description: Text("Run a dry cycle or AI paper cycle to populate this view.")
                        )
                        .frame(minHeight: 220)
                    }
                }
            }
            .padding(18)
        }
        .background(.background)
    }

    // MARK: - Readiness row

    private var readinessRow: some View {
        let status = store.status
        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 3),
            spacing: 14
        ) {
            ReadinessTile(
                title: "Broker",
                value: status?.broker.capitalized ?? "—",
                ready: status?.brokerReady == true,
                detail: status?.brokerErrors.first ?? "Connected and accepting orders",
                icon: "server.rack"
            )
            ReadinessTile(
                title: "OpenCode",
                value: status?.opencodeModel ?? "—",
                ready: status?.opencodeReady == true,
                detail: status?.opencodeErrors.first ?? "Reasoning: \(status?.opencodeVariant ?? "default")",
                icon: "cpu"
            )
            ReadinessTile(
                title: "Allowed Universe",
                value: "\(status?.allowedSymbols.count ?? 0) symbols",
                ready: !(status?.allowedSymbols.isEmpty ?? true),
                detail: status?.allowedSymbols.prefix(6).joined(separator: " · ") ?? "—",
                icon: "tag"
            )
        }
    }

    private var actionsRow: some View {
        DashboardCard(padding: 14) {
            HStack(spacing: 12) {
                Button {
                    Task { await store.runAIDryCycle() }
                } label: {
                    Label("AI Dry Run", systemImage: "play")
                }
                .buttonStyle(.borderedProminent)
                .tint(Palette.portfolio)
                .disabled(!canRunAIDryRun)

                Button {
                    Task { await store.runAICycle() }
                } label: {
                    Label("Submit Paper Orders", systemImage: "paperplane.fill")
                }
                .buttonStyle(.borderedProminent)
                .tint(Palette.positive)
                .disabled(!canRunAI)

                Button {
                    Task { await store.refreshAll() }
                } label: {
                    Label("Check Readiness", systemImage: "checkmark.shield")
                }

                Spacer()

                Button {
                    store.daemonRunning ? store.stopDaemon() : store.startAutonomousMode()
                } label: {
                    Label(
                        store.daemonRunning ? "Stop Autonomous" : "Start Autonomous",
                        systemImage: store.daemonRunning ? "stop.fill" : "bolt.circle"
                    )
                }
                .buttonStyle(.bordered)
                .tint(store.daemonRunning ? Palette.negative : Palette.qqq)
                .disabled(!canRunAI && !store.daemonRunning)
            }
        }
    }

    private var canRunAI: Bool {
        store.status?.brokerReady == true &&
        store.status?.opencodeReady == true &&
        !store.executionLocked &&
        !store.isBusy
    }

    private var canRunAIDryRun: Bool {
        store.status?.brokerReady == true &&
        store.status?.opencodeReady == true &&
        !store.isBusy
    }

    private var readiness: String {
        guard let status = store.status else { return "Readiness unknown" }
        if status.brokerReady && status.opencodeReady { return "Paper autonomy ready" }
        let errors = status.brokerErrors + status.opencodeErrors
        return errors.first ?? "Blocked"
    }

    // MARK: - Summary row

    private func summaryRow(_ report: CycleReport) -> some View {
        LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "AI Proposed",
                value: "\(report.proposed.count)",
                subtitle: report.proposed.isEmpty ? nil : "\(Formatters.compactDollars(totalNotional(report.proposed))) notional",
                delta: nil, deltaText: nil,
                icon: "tray.full",
                accent: Palette.portfolio
            )
            KPITile(
                title: "AI Submitted",
                value: "\(report.orders.filter(\.accepted).count) / \(report.orders.count)",
                subtitle: nil,
                delta: nil, deltaText: nil,
                icon: "paperplane.fill",
                accent: Palette.positive
            )
            KPITile(
                title: "Rejected",
                value: "\(report.rejected.count)",
                subtitle: report.rejected.first?.reason,
                delta: nil, deltaText: nil,
                icon: "shield.lefthalf.filled",
                accent: Palette.negative
            )
            KPITile(
                title: "Strategy",
                value: report.strategy.replacingOccurrences(of: "_", with: " ").capitalized,
                subtitle: "Mode: \(report.mode)",
                delta: nil, deltaText: nil,
                icon: "point.3.connected.trianglepath.dotted",
                accent: Palette.qqq
            )
        }
    }

    private func totalNotional(_ orders: [OrderIntent]) -> Double {
        orders.reduce(0) { $0 + $1.notional }
    }

    // MARK: - Allocation card

    private func allocationCard(orders: [OrderIntent]) -> some View {
        let bySymbol = AllocationBuilder.bySymbol(orders)
        let bySide = AllocationBuilder.bySide(orders)
        let totalNotional = bySymbol.reduce(0) { $0 + $1.notional }
        return DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Proposed Allocation",
                    systemImage: "chart.pie",
                    subtitle: "\(orders.count) orders · \(Formatters.compactDollars(totalNotional)) total notional"
                )
                HStack(alignment: .top, spacing: 20) {
                    Chart(bySymbol) { slice in
                        SectorMark(
                            angle: .value("Notional", slice.notional),
                            innerRadius: .ratio(0.62),
                            angularInset: 1.5
                        )
                        .foregroundStyle(by: .value("Symbol", slice.label))
                        .cornerRadius(3)
                    }
                    .chartLegend(position: .trailing, alignment: .top, spacing: 6)
                    .frame(width: 260, height: 200)

                    VStack(alignment: .leading, spacing: 8) {
                        Text("By Side").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        ForEach(bySide) { slice in
                            AllocationRow(
                                label: slice.label,
                                notional: slice.notional,
                                total: totalNotional,
                                color: slice.label.lowercased().hasPrefix("buy") ? Palette.positive : Palette.negative
                            )
                        }
                        Divider().padding(.vertical, 4)
                        Text("By Symbol").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        ForEach(bySymbol.prefix(6)) { slice in
                            AllocationRow(
                                label: slice.label,
                                notional: slice.notional,
                                total: totalNotional,
                                color: Palette.portfolio
                            )
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    // MARK: - Thesis card

    private func thesisCard(_ report: CycleReport) -> some View {
        let proposedCount = report.proposed.count
        let acceptedCount = report.orders.filter(\.accepted).count
        let rejectedCount = report.rejected.count + report.orders.filter { !$0.accepted }.count
        let modeColor: Color = report.mode.lowercased() == "execute" ? Palette.positive : Palette.qqq

        return DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Latest Decision",
                    systemImage: "quote.bubble",
                    subtitle: "Generated \(Formatters.relative(report.generatedAt)) · cycle mode: \(report.mode)"
                ) {
                    Pill(
                        text: "Mode: \(report.mode)",
                        color: modeColor,
                        systemImage: report.mode.lowercased() == "execute" ? "bolt.fill" : "eye"
                    )
                }
                outcomeBanner(
                    proposed: proposedCount,
                    accepted: acceptedCount,
                    rejected: rejectedCount,
                    critique: report.aiCritique
                )
                HStack(alignment: .top, spacing: 18) {
                    if let confidence = report.aiConfidence {
                        VStack(spacing: 4) {
                            ConfidenceGauge(value: confidence, label: "Confidence")
                            Text(confidenceLabel(confidence))
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.secondary)
                        }
                    }
                    VStack(alignment: .leading, spacing: 10) {
                        Text(report.aiThesis ?? "No AI thesis recorded for this cycle.")
                            .font(.body)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                        if !report.notes.isEmpty {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Notes").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                                ForEach(Array(report.notes.enumerated()), id: \.offset) { _, note in
                                    Label(note, systemImage: "bubble.left")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                        Text("Allowed universe: \(store.status?.allowedSymbols.joined(separator: " · ") ?? "n/a")")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                }
                if let critique = report.aiCritique, criticIsInteresting(critique) {
                    criticPanel(critique)
                }
            }
        }
    }

    private func outcomeBanner(proposed: Int, accepted: Int, rejected: Int, critique: AICritique?) -> some View {
        let criticBlocked = critique?.standDown == true || critique?.approved == false
        let removedAdjustments = (critique?.tradeAdjustments ?? [])
            .filter { ($0.action ?? "").lowercased() == "remove" }

        let (color, icon, headline, detail): (Color, String, String, String) = {
            if accepted > 0 {
                return (
                    Palette.positive,
                    "checkmark.seal.fill",
                    "\(accepted) order\(accepted == 1 ? "" : "s") executed",
                    "Holdings now reflect these fills."
                )
            }
            if rejected > 0 {
                return (
                    Palette.negative,
                    "shield.lefthalf.filled",
                    "\(rejected) order\(rejected == 1 ? "" : "s") rejected by risk gates",
                    "See Orders & Audit for the rejection reasons."
                )
            }
            if criticBlocked {
                let removedSymbols = removedAdjustments
                    .compactMap(\.symbol)
                    .prefix(3)
                    .joined(separator: ", ")
                let detail = removedSymbols.isEmpty
                    ? "The critic vetoed every trade in the thesis. No orders were submitted."
                    : "The critic removed \(removedSymbols) from the thesis. No orders were submitted."
                return (
                    Palette.qqq,
                    "person.crop.circle.badge.xmark",
                    "Critic stood down — thesis only",
                    detail
                )
            }
            if proposed > 0 {
                return (
                    Palette.qqq,
                    "tray",
                    "\(proposed) order\(proposed == 1 ? "" : "s") proposed but not submitted",
                    "Thesis only — run an execute cycle to act on it."
                )
            }
            return (
                Palette.spy,
                "info.circle",
                "Thesis only — no trades this cycle",
                "The AI wrote analysis but proposed no actionable orders, so holdings are unchanged."
            )
        }()

        return HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon)
                .foregroundStyle(color)
                .font(.title3)
            VStack(alignment: .leading, spacing: 2) {
                Text(headline)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(color)
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer()
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(color.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(color.opacity(0.25), lineWidth: 1))
    }

    private func criticIsInteresting(_ critique: AICritique) -> Bool {
        if critique.standDown == true { return true }
        if critique.approved == false { return true }
        if let adj = critique.tradeAdjustments, !adj.isEmpty { return true }
        if let flags = critique.riskFlags, !flags.isEmpty { return true }
        if let summary = critique.summary, !summary.isEmpty { return true }
        return false
    }

    private func criticPanel(_ critique: AICritique) -> some View {
        let isStandDown = critique.standDown == true
        let color = isStandDown ? Palette.negative : Palette.qqq
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: isStandDown ? "hand.raised.fill" : "checkmark.shield")
                    .foregroundStyle(color)
                Text("Critic review")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .tracking(0.5)
                Spacer()
                if let approved = critique.approved {
                    Pill(
                        text: isStandDown ? "Stand down" : (approved ? "Approved" : "Blocked"),
                        color: color,
                        systemImage: isStandDown ? "hand.raised" : (approved ? "checkmark" : "xmark")
                    )
                }
            }
            if let summary = critique.summary, !summary.isEmpty {
                Text(summary)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let adjustments = critique.tradeAdjustments, !adjustments.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(adjustments) { adj in
                        HStack(alignment: .top, spacing: 6) {
                            Image(systemName: actionIcon(adj.action))
                                .foregroundStyle(actionColor(adj.action))
                                .font(.caption2)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(adj.action?.uppercased() ?? "ADJUST") \(adj.symbol ?? "—")")
                                    .font(.caption.monospaced().weight(.semibold))
                                if let reason = adj.reason, !reason.isEmpty {
                                    Text(reason)
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                        }
                    }
                }
            }
            if let flags = critique.riskFlags, !flags.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Risk flags")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.secondary)
                    ForEach(Array(flags.enumerated()), id: \.offset) { _, flag in
                        Label(flag, systemImage: "exclamationmark.triangle")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(color.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(color.opacity(0.2), lineWidth: 1))
    }

    private func actionIcon(_ action: String?) -> String {
        switch (action ?? "").lowercased() {
        case "remove": return "xmark.circle.fill"
        case "reduce": return "arrow.down.circle"
        case "increase": return "arrow.up.circle"
        default: return "arrow.triangle.2.circlepath"
        }
    }

    private func actionColor(_ action: String?) -> Color {
        switch (action ?? "").lowercased() {
        case "remove": return Palette.negative
        case "reduce": return Palette.spy
        case "increase": return Palette.positive
        default: return Palette.qqq
        }
    }

    private func confidenceLabel(_ value: Double) -> String {
        switch value {
        case 0.75...: return "High conviction"
        case 0.5..<0.75: return "Moderate"
        case 0.25..<0.5: return "Tentative"
        default: return "Low"
        }
    }
}

private struct ReadinessTile: View {
    var title: String
    var value: String
    var ready: Bool
    var detail: String
    var icon: String

    var body: some View {
        DashboardCard(padding: 14) {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Label(title.uppercased(), systemImage: icon)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                    Spacer()
                    Pill(
                        text: ready ? "Ready" : "Blocked",
                        color: ready ? Palette.positive : Palette.negative,
                        systemImage: ready ? "checkmark" : "exclamationmark.triangle.fill"
                    )
                }
                Text(value)
                    .font(.title3.weight(.semibold))
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
        }
    }
}

private struct AllocationRow: View {
    var label: String
    var notional: Double
    var total: Double
    var color: Color

    private var fraction: Double {
        total > 0 ? notional / total : 0
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack {
                Text(label).font(.caption.weight(.medium))
                Spacer()
                Text(Formatters.compactDollars(notional))
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                Text(Formatters.signedPercent(fraction))
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(color)
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(color.opacity(0.15)).frame(height: 6)
                    Capsule().fill(color).frame(width: max(2, geo.size.width * fraction), height: 6)
                }
            }
            .frame(height: 6)
        }
    }
}

struct ProposedOrdersTable: View {
    var title: String = "Proposed Orders"
    var orders: [OrderIntent]

    var body: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: title,
                    systemImage: "tray.full",
                    subtitle: orders.isEmpty ? "Nothing this cycle" : "\(orders.count) intents"
                ) {
                    if !orders.isEmpty {
                        Pill(
                            text: Formatters.compactDollars(orders.reduce(0) { $0 + $1.notional }),
                            color: Palette.portfolio
                        )
                    }
                }
                if orders.isEmpty {
                    Text("No orders proposed in this cycle.")
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    Table(orders) {
                        TableColumn("Type") { order in
                            Pill(text: order.assetClass ?? "equity", color: .secondary)
                        }
                        .width(80)
                        TableColumn("Symbol") { order in
                            Text(order.symbol).font(.body.weight(.semibold))
                        }
                        .width(80)
                        TableColumn("Side") { order in
                            Pill.side(order.side)
                        }
                        .width(80)
                        TableColumn("Qty") { order in
                            Text(Formatters.number(order.qty)).monospacedDigit().foregroundStyle(.secondary)
                        }
                        .width(70)
                        TableColumn("Limit") { order in
                            Text(Formatters.dollars(order.limitPrice)).monospacedDigit().foregroundStyle(.secondary)
                        }
                        .width(90)
                        TableColumn("Notional") { order in
                            Text(Formatters.compactDollars(order.notional)).monospacedDigit()
                        }
                        .width(100)
                        TableColumn("Strategy") { order in
                            Text(order.optionStrategy ?? "rebalance").foregroundStyle(.secondary)
                        }
                        TableColumn("Reason") { order in
                            Text(order.reason).foregroundStyle(.secondary).lineLimit(2)
                        }
                    }
                    .frame(minHeight: 220)
                }
            }
        }
    }
}

struct RejectedOrdersView: View {
    var rejections: [Rejection]

    var body: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Risk Rejections",
                    systemImage: "shield.lefthalf.filled",
                    subtitle: rejections.isEmpty ? "All clear" : "\(rejections.count) blocked"
                )
                if rejections.isEmpty {
                    Label("No risk rejections.", systemImage: "checkmark.seal")
                        .foregroundStyle(Palette.positive)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(rejections) { rejection in
                            HStack(alignment: .top, spacing: 10) {
                                Image(systemName: "xmark.octagon.fill")
                                    .foregroundStyle(Palette.negative)
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack(spacing: 6) {
                                        Text(rejection.intent.symbol).font(.subheadline.weight(.semibold))
                                        Pill.side(rejection.intent.side)
                                        Text(Formatters.compactDollars(rejection.intent.notional))
                                            .font(.caption.monospacedDigit())
                                            .foregroundStyle(.secondary)
                                    }
                                    Text(rejection.reason)
                                        .font(.caption)
                                        .foregroundStyle(Palette.negative)
                                        .textSelection(.enabled)
                                }
                                Spacer()
                            }
                            .padding(10)
                            .background(Palette.negative.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
                            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.negative.opacity(0.2), lineWidth: 1))
                        }
                    }
                }
            }
        }
    }
}
