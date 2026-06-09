import SwiftUI

struct OrdersAuditView: View {
    @EnvironmentObject private var store: DashboardStore
    @State private var filter: OrderFilter = .all
    @State private var search: String = ""

    private var recentOrders: [HistoricalOrder] {
        store.history?.recentOrders ?? []
    }

    private var filteredOrders: [HistoricalOrder] {
        recentOrders.filter { order in
            let kind = order.kind.lowercased()
            let status = (order.status ?? "").lowercased()
            let side = order.side.lowercased()
            let accepted = kind == "submitted" && status != "rejected"
            let matchesFilter: Bool
            switch filter {
            case .all: matchesFilter = true
            case .accepted: matchesFilter = accepted
            case .rejected: matchesFilter = kind == "rejected" || status == "rejected"
            case .proposed: matchesFilter = kind == "proposed"
            case .buys: matchesFilter = side == "buy"
            case .sells: matchesFilter = side == "sell"
            }
            let matchesSearch = search.isEmpty
                || order.symbol.localizedCaseInsensitiveContains(search)
            return matchesFilter && matchesSearch
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Orders & Audit",
                    subtitle: "Proposed, submitted, and rejected paper orders across all cycles",
                    systemImage: "list.bullet.rectangle"
                )

                summaryGrid
                filterBar
                ordersFeedCard

                if let latest = store.latestReport ?? store.status?.lastCycle {
                    DashboardCard {
                        VStack(alignment: .leading, spacing: 10) {
                            SectionHeader(
                                title: "Latest Cycle",
                                systemImage: "clock",
                                subtitle: "\(latest.mode) · \(latest.strategy) · \(Formatters.relative(latest.generatedAt))"
                            )
                            HStack(spacing: 16) {
                                cycleStat(label: "Proposed", value: latest.proposed.count, color: Palette.qqq)
                                cycleStat(label: "Submitted", value: latest.orders.count, color: Palette.positive)
                                cycleStat(label: "Rejected", value: latest.rejected.count, color: Palette.negative)
                                Spacer()
                            }
                            if let thesis = latest.aiThesis, !thesis.isEmpty {
                                Text(thesis)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .textSelection(.enabled)
                            }
                        }
                    }
                }
            }
            .padding(18)
        }
        .background(.background)
    }

    private var summaryGrid: some View {
        let summary = store.history?.summary
        let totalCycles = summary?.cycles ?? 0
        let submitted = summary?.submittedOrders ?? 0
        let rejected = summary?.rejectedOrders ?? 0
        let fillRate: Double? = (submitted + rejected) > 0
            ? Double(submitted) / Double(submitted + rejected)
            : nil
        let acceptedNotional = recentOrders
            .filter { $0.kind.lowercased() == "submitted" && ($0.status ?? "").lowercased() != "rejected" }
            .reduce(0) { $0 + $1.notional }

        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "Cycles",
                value: Formatters.integer(totalCycles),
                subtitle: "broker: \(store.broker)",
                delta: nil, deltaText: nil,
                icon: "repeat", accent: Palette.portfolio
            )
            KPITile(
                title: "Submitted Orders",
                value: Formatters.integer(submitted),
                subtitle: "across all cycles",
                delta: nil, deltaText: nil,
                icon: "paperplane.fill", accent: Palette.positive
            )
            KPITile(
                title: "Rejected Orders",
                value: Formatters.integer(rejected),
                subtitle: "risk + broker rejections",
                delta: nil, deltaText: nil,
                icon: "shield.lefthalf.filled", accent: Palette.negative
            )
            KPITile(
                title: "Fill Rate",
                value: fillRate.map { Formatters.signedPercent($0) } ?? "—",
                subtitle: "Recent notional: \(Formatters.compactDollars(acceptedNotional))",
                delta: fillRate.map { $0 - 0.5 }, deltaText: nil,
                icon: "checkmark.circle",
                accent: Palette.spy
            )
        }
    }

    private var filterBar: some View {
        DashboardCard(padding: 12) {
            HStack(spacing: 12) {
                Picker("Filter", selection: $filter) {
                    ForEach(OrderFilter.allCases) { f in
                        Text(f.title).tag(f)
                    }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 520)
                Spacer()
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                    TextField("Filter by symbol", text: $search)
                        .textFieldStyle(.plain)
                        .frame(width: 200)
                    if !search.isEmpty {
                        Button {
                            search = ""
                        } label: {
                            Image(systemName: "xmark.circle.fill")
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(.background.secondary, in: Capsule())
                .overlay(Capsule().strokeBorder(.separator, lineWidth: 1))
            }
        }
    }

    private var ordersFeedCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(
                    title: "Recent Orders",
                    systemImage: "paperplane",
                    subtitle: subtitleForFeed
                )
                if filteredOrders.isEmpty {
                    if recentOrders.isEmpty {
                        ContentUnavailableView(
                            "No orders yet",
                            systemImage: "tray",
                            description: Text("Run a cycle from the AI Trader tab to start populating the audit trail.")
                        )
                        .frame(minHeight: 220)
                    } else {
                        Text("No orders match the current filter.")
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.vertical, 24)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(filteredOrders) { order in
                            HistoricalOrderRow(order: order)
                        }
                    }
                }
            }
        }
    }

    private var subtitleForFeed: String {
        let total = recentOrders.count
        let shown = filteredOrders.count
        if total == 0 { return "Nothing recorded yet" }
        if shown == total { return "\(total) order\(total == 1 ? "" : "s")" }
        return "\(shown) of \(total) order\(total == 1 ? "" : "s")"
    }

    private func cycleStat(label: String, value: Int, color: Color) -> some View {
        HStack(spacing: 8) {
            Circle().fill(color).frame(width: 6, height: 6)
            Text("\(value)").font(.headline.monospacedDigit())
            Text(label).font(.caption).foregroundStyle(.secondary)
        }
    }
}

private enum OrderFilter: String, CaseIterable, Identifiable {
    case all, proposed, accepted, rejected, buys, sells

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: "All"
        case .proposed: "Proposed"
        case .accepted: "Filled"
        case .rejected: "Rejected"
        case .buys: "Buys"
        case .sells: "Sells"
        }
    }
}

private struct HistoricalOrderRow: View {
    var order: HistoricalOrder

    private var kind: String { order.kind.lowercased() }

    private var isRejected: Bool {
        kind == "rejected" || (order.status ?? "").lowercased() == "rejected"
    }

    private var isProposed: Bool { kind == "proposed" }

    private var accent: Color {
        if isRejected { return Palette.negative }
        if isProposed { return Palette.qqq }
        return Palette.positive
    }

    private var statusLabel: String {
        if isRejected { return "rejected" }
        if isProposed { return "proposed" }
        return order.status ?? "submitted"
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Rectangle()
                .fill(accent)
                .frame(width: 3)
                .clipShape(Capsule())
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .center, spacing: 8) {
                    Text(order.symbol)
                        .font(.headline.weight(.semibold))
                    Pill.side(order.side)
                    Text(Formatters.compactDollars(order.notional))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                    if let qty = order.qty {
                        Text("qty \(Formatters.number(qty, digits: 2))")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    if let limit = order.limitPrice {
                        Text("@ \(Formatters.compactDollars(limit))")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Pill.status(accepted: !isRejected && !isProposed, label: statusLabel)
                    Text(Formatters.relative(order.cycleGeneratedAt))
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                HStack(spacing: 8) {
                    Text(order.strategy)
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.secondary)
                    Text("·").foregroundStyle(.secondary)
                    Text(order.mode)
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.secondary)
                }
                if let message = order.message, !message.isEmpty {
                    Text(message)
                        .font(.caption)
                        .foregroundStyle(isRejected ? Palette.negative : .secondary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                } else if let reason = order.reason, !reason.isEmpty {
                    Text(reason)
                        .font(.caption)
                        .foregroundStyle(isRejected ? Palette.negative : .secondary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(accent.opacity(0.05), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(accent.opacity(0.2), lineWidth: 1))
    }
}
