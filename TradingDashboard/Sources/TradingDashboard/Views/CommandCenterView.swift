import Charts
import SwiftUI

struct CommandCenterView: View {
    @EnvironmentObject private var store: DashboardStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HeaderView(
                    title: "Command Center",
                    subtitle: store.statusLine,
                    systemImage: "command"
                )

                if let error = store.errorMessage {
                    ErrorBanner(message: error)
                }

                if store.executionLocked {
                    HStack(spacing: 12) {
                        Image(systemName: "lock.fill")
                            .foregroundStyle(Palette.negative)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Execution locked")
                                .font(.headline)
                                .foregroundStyle(Palette.negative)
                            Text("Paper executions are blocked until you unlock them.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Button("Unlock Paper Mode") {
                            store.unlockExecution()
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(Palette.negative)
                    }
                    .padding(14)
                    .background(Palette.negative.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
                    .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.negative.opacity(0.4), lineWidth: 1))
                }

                accountKPIs
                LazyVGrid(
                    columns: [GridItem(.flexible(), spacing: 14), GridItem(.flexible(minimum: 280), spacing: 14)],
                    spacing: 14
                ) {
                    equitySparklineCard
                    autonomousCard
                }
                controlsCard
                activityCard
            }
            .padding(18)
        }
        .background(.background)
    }

    // MARK: - Account KPIs

    private var accountKPIs: some View {
        let account = store.status?.account
        let analytics = AnalyticsEngine.analyze(rawPoints: store.history?.points ?? [], cutoff: nil)
        let dayCutoff = Calendar.current.date(byAdding: .day, value: -1, to: Date())
        let dayAnalytics = AnalyticsEngine.analyze(rawPoints: store.history?.points ?? [], cutoff: dayCutoff)
        let alpha = analytics.alphaVsSpy

        return LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 14), count: 4),
            spacing: 14
        ) {
            KPITile(
                title: "Equity",
                value: Formatters.dollars(account?.equity),
                subtitle: account.map { _ in "\(store.status?.broker ?? store.broker)" },
                delta: analytics.totalReturn,
                deltaText: analytics.totalReturn.map(Formatters.signedPercent),
                icon: "chart.line.uptrend.xyaxis",
                accent: Palette.portfolio
            )
            KPITile(
                title: "Cash",
                value: Formatters.dollars(account?.cash),
                subtitle: account.flatMap { ac in
                    guard ac.equity > 0 else { return nil }
                    return "\(Formatters.signedPercent(ac.cash / ac.equity)) of equity"
                },
                delta: nil,
                deltaText: nil,
                icon: "banknote",
                accent: Palette.positive
            )
            KPITile(
                title: "Buying Power",
                value: Formatters.dollars(account?.buyingPower),
                subtitle: account?.currency,
                delta: nil,
                deltaText: nil,
                icon: "bolt",
                accent: Palette.qqq
            )
            KPITile(
                title: "1D Return",
                value: Formatters.signedPercent(dayAnalytics.totalReturn),
                subtitle: alpha.map { "α SPY \(Formatters.signedPercent($0))" },
                delta: dayAnalytics.totalReturn,
                deltaText: dayAnalytics.totalReturn.map(Formatters.bps),
                icon: "calendar",
                accent: Palette.spy
            )
        }
    }

    // MARK: - Equity sparkline card

    private var equitySparklineCard: some View {
        let analytics = AnalyticsEngine.analyze(rawPoints: store.history?.points ?? [], cutoff: nil)
        let points = analytics.points
        return DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(
                    title: "Equity Trajectory",
                    systemImage: "waveform.path.ecg",
                    subtitle: points.isEmpty ? "No snapshots yet" : "\(points.count) snapshots"
                ) {
                    if let total = analytics.totalReturn {
                        Pill(
                            text: Formatters.signedPercent(total),
                            color: Palette.tone(for: total),
                            systemImage: total >= 0 ? "arrow.up.right" : "arrow.down.right"
                        )
                    }
                }
                if points.isEmpty {
                    Text("Record a snapshot to start tracking equity.")
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, minHeight: 140, alignment: .center)
                } else {
                    Chart {
                        ForEach(points) { p in
                            AreaMark(
                                x: .value("t", p.date),
                                y: .value("equity", p.equity)
                            )
                            .foregroundStyle(
                                LinearGradient(
                                    colors: [Palette.portfolio.opacity(0.3), Palette.portfolio.opacity(0.02)],
                                    startPoint: .top, endPoint: .bottom
                                )
                            )
                            .interpolationMethod(.monotone)
                            LineMark(
                                x: .value("t", p.date),
                                y: .value("equity", p.equity)
                            )
                            .foregroundStyle(Palette.portfolio)
                            .lineStyle(StrokeStyle(lineWidth: 2))
                            .interpolationMethod(.monotone)
                        }
                    }
                    .chartXAxis(.hidden)
                    .chartYAxis {
                        AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { v in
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
                    .frame(height: 140)
                }
            }
        }
    }

    // MARK: - Autonomous card

    private var autonomousCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(
                    title: "Autonomous Mode",
                    systemImage: "bolt.badge.automatic",
                    subtitle: store.daemonRunning ? "Running" : "Stopped"
                ) {
                    Circle()
                        .fill(store.daemonRunning ? Palette.positive : .secondary)
                        .frame(width: 10, height: 10)
                        .overlay(Circle().stroke(.background, lineWidth: 1))
                }
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(store.intervalLabel)
                        .font(.system(size: 32, weight: .semibold, design: .rounded).monospacedDigit())
                    Text(store.autonomousMode == "smart" ? "smart cadence" : "between AI paper cycles")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if store.autonomousMode == "smart" {
                    VStack(alignment: .leading, spacing: 4) {
                        Label(store.schedulerWindow ?? "window pending", systemImage: "clock")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(.secondary)
                        Text(store.schedulerReason ?? "Scheduler will evaluate market window, triggers, and cooldowns.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                    }
                }
                HStack(spacing: 12) {
                    Label(
                        store.daemonRunning ? "AI is making trades" : "Idle",
                        systemImage: store.daemonRunning ? "bolt.circle.fill" : "pause.circle"
                    )
                    .foregroundStyle(store.daemonRunning ? Palette.positive : .secondary)
                    .font(.caption.weight(.medium))
                    Spacer()
                    Label(
                        store.autoStartAutonomous ? "Auto-start on" : "Manual start",
                        systemImage: store.autoStartAutonomous ? "checkmark.seal.fill" : "hand.tap"
                    )
                    .font(.caption)
                    .foregroundStyle(.secondary)
                }
                Button {
                    store.daemonRunning ? store.stopDaemon() : store.startAutonomousMode()
                } label: {
                    Label(
                        store.daemonRunning ? "Stop Autonomous" : "Start Autonomous",
                        systemImage: store.daemonRunning ? "stop.fill" : "bolt.circle"
                    )
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(store.daemonRunning ? Palette.negative : Palette.positive)
                .disabled(store.isBusy || (store.executionLocked && !store.daemonRunning))
            }
        }
    }

    // MARK: - Controls

    private var controlsCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(title: "Controls", systemImage: "switch.2")
                LazyVGrid(
                    columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 3),
                    spacing: 12
                ) {
                    ActionButton(title: "Dry Run", systemImage: "play", tint: Palette.portfolio, disabled: store.isBusy) {
                        Task { await store.runDryCycle() }
                    }
                    ActionButton(title: "Paper Execute", systemImage: "paperplane", tint: Palette.spy, disabled: store.isBusy || store.executionLocked) {
                        Task { await store.runPaperCycle() }
                    }
                    ActionButton(title: "AI Paper", systemImage: "brain.head.profile", tint: Palette.qqq, disabled: store.isBusy || store.executionLocked) {
                        Task { await store.runAICycle() }
                    }
                    ActionButton(title: "Manual Ticket", systemImage: "doc.text", tint: .secondary, disabled: store.isBusy) {
                        Task { await store.generateManualTicket() }
                    }
                    ActionButton(title: "Snapshot", systemImage: "camera.metering.center.weighted", tint: .secondary, disabled: store.isBusy) {
                        Task { await store.recordSnapshot() }
                    }
                    ActionButton(title: "Refresh", systemImage: "arrow.clockwise", tint: .secondary, disabled: store.isBusy) {
                        Task { await store.refreshAll() }
                    }
                }
            }
        }
    }

    // MARK: - Activity

    private var activityCard: some View {
        DashboardCard {
            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(
                    title: "Activity",
                    systemImage: "text.justify.left",
                    subtitle: "Last \(min(store.activityLog.count, 12)) events"
                )
                if store.activityLog.isEmpty {
                    Text("No activity yet — run a cycle or refresh to begin.")
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(store.activityLog.prefix(12).enumerated()), id: \.offset) { _, item in
                            ActivityRow(text: item)
                        }
                    }
                }
            }
        }
    }
}

private struct ActivityRow: View {
    var text: String

    private var color: Color {
        let lower = text.lowercased()
        if lower.contains("failed") || lower.contains("error") || lower.contains("blocked") { return Palette.negative }
        if lower.contains("started") || lower.contains("submitted") || lower.contains("saved") { return Palette.positive }
        if lower.contains("kill") || lower.contains("locked") { return Palette.spy }
        return .secondary
    }

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Circle().fill(color).frame(width: 6, height: 6).padding(.top, 6)
            Text(text)
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(.primary.opacity(0.85))
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

struct HeaderView: View {
    var title: String
    var subtitle: String
    var systemImage: String

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: systemImage)
                .font(.title2.weight(.semibold))
                .foregroundStyle(Palette.portfolio)
                .frame(width: 44, height: 44)
                .background(
                    LinearGradient(
                        colors: [Palette.portfolio.opacity(0.18), Palette.portfolio.opacity(0.06)],
                        startPoint: .topLeading, endPoint: .bottomTrailing
                    ),
                    in: RoundedRectangle(cornerRadius: 10)
                )
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.portfolio.opacity(0.25), lineWidth: 1))
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.title.bold())
                Text(subtitle)
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
    }
}

/// Kept for backward compatibility with other views still using MetricView.
struct MetricView: View {
    var title: String
    var value: String
    var icon: String

    var body: some View {
        KPITile(title: title, value: value, icon: icon)
    }
}

struct ActionButton: View {
    var title: String
    var systemImage: String
    var tint: Color = Palette.portfolio
    var disabled: Bool
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: systemImage)
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
        .tint(tint)
        .disabled(disabled)
    }
}

struct ErrorBanner: View {
    var message: String

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(Palette.negative)
            VStack(alignment: .leading, spacing: 2) {
                Text("Something went wrong")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Palette.negative)
                Text(message)
                    .font(.caption)
                    .foregroundStyle(.primary)
                    .textSelection(.enabled)
            }
            Spacer()
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Palette.negative.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.negative.opacity(0.3), lineWidth: 1))
    }
}
