import Foundation

enum Formatters {
    static let currency: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.maximumFractionDigits = 2
        return formatter
    }()

    static let percent: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.numberStyle = .percent
        formatter.maximumFractionDigits = 2
        return formatter
    }()

    static let compactCurrency: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.maximumFractionDigits = 2
        formatter.minimumFractionDigits = 0
        return formatter
    }()

    static func dollars(_ value: Double?) -> String {
        guard let value else { return "—" }
        return currency.string(from: NSNumber(value: value)) ?? "$\(value)"
    }

    /// Renders large dollar values compactly ($94.3K, $1.21M, $2.4B).
    static func compactDollars(_ value: Double?) -> String {
        guard let value else { return "—" }
        let absValue = abs(value)
        let sign = value < 0 ? "-" : ""
        switch absValue {
        case 1_000_000_000...:
            return "\(sign)$\(String(format: "%.2f", absValue / 1_000_000_000))B"
        case 1_000_000...:
            return "\(sign)$\(String(format: "%.2f", absValue / 1_000_000))M"
        case 10_000...:
            return "\(sign)$\(String(format: "%.1f", absValue / 1_000))K"
        case 1_000...:
            return "\(sign)$\(String(format: "%.2f", absValue / 1_000))K"
        default:
            return dollars(value)
        }
    }

    static func signedDollars(_ value: Double?) -> String {
        guard let value else { return "—" }
        let base = dollars(abs(value))
        return value >= 0 ? "+\(base)" : "-\(base)"
    }

    static func number(_ value: Double?, digits: Int = 2) -> String {
        guard let value else { return "—" }
        return String(format: "%.\(digits)f", value)
    }

    static func signedPercent(_ value: Double?) -> String {
        guard let value else { return "—" }
        let formatted = percent.string(from: NSNumber(value: value)) ?? String(format: "%.2f%%", value * 100)
        return value > 0 ? "+\(formatted)" : formatted
    }

    /// Renders a fractional value as basis points (0.0021 → "+21 bps").
    static func bps(_ value: Double?) -> String {
        guard let value else { return "—" }
        let bps = value * 10_000
        let sign = bps > 0 ? "+" : (bps < 0 ? "" : "")
        return "\(sign)\(Int(bps.rounded())) bps"
    }

    static func integer(_ value: Int?) -> String {
        guard let value else { return "—" }
        return value.formatted(.number)
    }

    nonisolated(unsafe) private static let fractionalISOFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    nonisolated(unsafe) private static let basicISOFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter
    }()

    static func parseISO(_ string: String?) -> Date? {
        guard let string else { return nil }
        if let d = fractionalISOFormatter.date(from: string) { return d }
        return basicISOFormatter.date(from: string)
    }

    static func relative(_ isoString: String?) -> String {
        guard let date = parseISO(isoString) else { return "—" }
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .abbreviated
        return f.localizedString(for: date, relativeTo: Date())
    }

    static func mediumDateTime(_ isoString: String?) -> String {
        guard let date = parseISO(isoString) else { return isoString ?? "—" }
        return date.formatted(date: .abbreviated, time: .shortened)
    }
}
