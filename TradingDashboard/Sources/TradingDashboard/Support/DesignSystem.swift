import SwiftUI

enum Palette {
    static let portfolio = Color(red: 0.36, green: 0.78, blue: 0.98)   // cyan
    static let spy       = Color(red: 0.98, green: 0.65, blue: 0.36)   // amber
    static let qqq       = Color(red: 0.76, green: 0.55, blue: 0.96)   // violet
    static let positive  = Color(red: 0.32, green: 0.82, blue: 0.55)
    static let negative  = Color(red: 0.95, green: 0.36, blue: 0.40)
    static let neutral   = Color.secondary
    static let drawdown  = Color(red: 0.95, green: 0.36, blue: 0.40).opacity(0.8)

    static func tone(for value: Double?) -> Color {
        guard let value else { return .secondary }
        if value > 0 { return positive }
        if value < 0 { return negative }
        return .secondary
    }
}

/// A heavier-weight card surface used for KPI tiles and chart containers.
struct DashboardCard<Content: View>: View {
    var content: () -> Content
    var padding: CGFloat = 12

    init(padding: CGFloat = 12, @ViewBuilder content: @escaping () -> Content) {
        self.padding = padding
        self.content = content
    }

    var body: some View {
        content()
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.background.secondary, in: RoundedRectangle(cornerRadius: 12))
            .overlay(
                RoundedRectangle(cornerRadius: 12)
                    .strokeBorder(.separator.opacity(0.5), lineWidth: 1)
            )
    }
}

/// A header used at the top of card sections, supports a leading icon + trailing slot.
struct SectionHeader<Trailing: View>: View {
    var title: String
    var systemImage: String
    var subtitle: String?
    var accent: Color = Palette.portfolio
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Image(systemName: systemImage)
                .font(.body.weight(.semibold))
                .foregroundStyle(accent)
                .frame(width: 28, height: 28)
                .background(accent.opacity(0.12), in: RoundedRectangle(cornerRadius: 6))

            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .font(.headline)
                if let subtitle {
                    Text(subtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Spacer()
            trailing()
        }
    }
}

extension SectionHeader where Trailing == EmptyView {
    init(title: String, systemImage: String, subtitle: String? = nil, accent: Color = Palette.portfolio) {
        self.init(title: title, systemImage: systemImage, subtitle: subtitle, accent: accent, trailing: { EmptyView() })
    }
}

/// Read-only row used inside settings / status cards. Icon badge on the left,
/// label, and a flexible trailing value slot (text, Pill, etc.).
struct SettingsRow<Trailing: View>: View {
    var label: String
    var systemImage: String
    var accent: Color = Palette.portfolio
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: systemImage)
                .font(.caption.weight(.semibold))
                .foregroundStyle(accent)
                .frame(width: 22, height: 22)
                .background(accent.opacity(0.12), in: RoundedRectangle(cornerRadius: 5))
            Text(label)
                .font(.subheadline)
                .foregroundStyle(.secondary)
            Spacer(minLength: 8)
            trailing()
        }
    }
}

/// Plain monospaced value text suitable for `SettingsRow`'s trailing slot.
struct SettingsRowValue: View {
    var text: String

    var body: some View {
        Text(text)
            .font(.subheadline.monospacedDigit())
            .foregroundStyle(.primary)
            .lineLimit(1)
            .truncationMode(.middle)
    }
}

extension SettingsRow where Trailing == SettingsRowValue {
    /// Convenience for the common case: value rendered as monospaced-digit text.
    init(label: String, systemImage: String, accent: Color = Palette.portfolio, value: String) {
        self.init(label: label, systemImage: systemImage, accent: accent) {
            SettingsRowValue(text: value)
        }
    }
}

/// KPI tile with caption, value, optional delta, and an accent stripe.
struct KPITile: View {
    var title: String
    var value: String
    var subtitle: String? = nil
    var delta: Double? = nil
    var deltaText: String? = nil
    var icon: String
    var accent: Color = Palette.portfolio

    private var deltaColor: Color {
        guard let delta else { return .secondary }
        if delta > 0 { return Palette.positive }
        if delta < 0 { return Palette.negative }
        return .secondary
    }

    private var deltaIcon: String? {
        guard let delta else { return nil }
        if delta > 0 { return "arrow.up.right" }
        if delta < 0 { return "arrow.down.right" }
        return "arrow.right"
    }

    var body: some View {
        DashboardCard(padding: 11) {
            HStack(alignment: .top, spacing: 12) {
                Rectangle()
                    .fill(accent)
                    .frame(width: 3)
                    .clipShape(Capsule())
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Image(systemName: icon)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Text(title.uppercased())
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .tracking(0.5)
                    }
                    Text(value)
                        .font(.title3.monospacedDigit().weight(.semibold))
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                    HStack(spacing: 6) {
                        if let deltaText, let deltaIcon {
                            Label(deltaText, systemImage: deltaIcon)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(deltaColor)
                                .labelStyle(.titleAndIcon)
                        }
                        if let subtitle {
                            Text(subtitle)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                    }
                }
            }
        }
    }
}

/// Pill used to render the side of an order, status, etc.
struct Pill: View {
    var text: String
    var color: Color
    var systemImage: String? = nil

    var body: some View {
        HStack(spacing: 4) {
            if let systemImage {
                Image(systemName: systemImage)
            }
            Text(text.uppercased())
        }
        .font(.caption2.weight(.bold))
        .tracking(0.5)
        .padding(.horizontal, 8)
        .padding(.vertical, 3)
        .background(color.opacity(0.15), in: Capsule())
        .foregroundStyle(color)
    }
}

extension Pill {
    static func side(_ side: String) -> Pill {
        switch side.lowercased() {
        case "buy", "long":
            return Pill(text: side, color: Palette.positive, systemImage: "arrow.up")
        case "sell", "short":
            return Pill(text: side, color: Palette.negative, systemImage: "arrow.down")
        default:
            return Pill(text: side, color: .secondary)
        }
    }

    static func status(accepted: Bool, label: String) -> Pill {
        if accepted {
            return Pill(text: label, color: Palette.positive, systemImage: "checkmark")
        } else {
            return Pill(text: label, color: Palette.negative, systemImage: "xmark")
        }
    }
}

/// Always-visible banner declaring the current trading mode. The single most
/// important safety affordance: the user must never be unsure whether an action
/// touches real money: cyan research vs. full-bleed red trade.
struct ModeBanner: View {
    var mode: TradingMode
    var locked: Bool

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: mode.systemImage)
                .font(.callout.weight(.bold))
            Text(mode.title)
                .font(.caption.weight(.bold))
                .tracking(1.0)
            Text(mode.explanation)
                .font(.caption)
                .foregroundStyle(.primary.opacity(0.8))
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 8)
            if locked {
                Label("EXECUTION LOCKED", systemImage: "lock.fill")
                    .font(.caption2.weight(.bold))
                    .tracking(0.5)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(.background.opacity(0.35), in: Capsule())
            }
        }
        .foregroundStyle(mode == .trade ? Color.white : mode.tint)
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(mode == .trade ? mode.tint : mode.tint.opacity(0.14))
        .overlay(alignment: .bottom) {
            Rectangle().fill(mode.tint).frame(height: mode == .trade ? 0 : 2)
        }
    }
}

/// Compact circular gauge for values in 0…1 (e.g. AI confidence).
struct ConfidenceGauge: View {
    var value: Double  // 0...1
    var label: String = "Confidence"
    var size: CGFloat = 96

    private var clamped: Double { max(0, min(1, value)) }
    private var color: Color {
        switch clamped {
        case 0.75...: return Palette.positive
        case 0.4..<0.75: return Palette.portfolio
        default: return Palette.negative
        }
    }

    var body: some View {
        ZStack {
            Circle()
                .stroke(.quaternary, lineWidth: 8)
            Circle()
                .trim(from: 0, to: clamped)
                .stroke(color, style: StrokeStyle(lineWidth: 8, lineCap: .round))
                .rotationEffect(.degrees(-90))
            VStack(spacing: 0) {
                Text("\(Int(clamped * 100))")
                    .font(.title2.monospacedDigit().weight(.semibold))
                Text(label.uppercased())
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
                    .tracking(0.6)
            }
        }
        .frame(width: size, height: size)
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
