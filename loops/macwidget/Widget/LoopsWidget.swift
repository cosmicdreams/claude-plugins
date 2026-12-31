import SwiftUI
import WidgetKit

struct Entry: TimelineEntry {
    let date: Date
    let snap: Snapshot?
    let watch: Set<String>?
}

/// No widget-side configuration: macOS can hand any Loops widget to this build, even one placed
/// by an older build, and it still draws. Display settings come from the dashboard. The widget only shows;
/// clicking it opens the dashboard.
struct Provider: TimelineProvider {
    func entry() -> Entry {
        let snap = Snapshot.load()
        let chosen = Set(snap?.watch ?? [])
        return Entry(date: .now, snap: snap, watch: chosen.isEmpty ? nil : chosen)
    }
    func placeholder(in context: Context) -> Entry { Entry(date: .now, snap: nil, watch: nil) }
    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) { completion(entry()) }
    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        let e = entry()
        noteDrawn(e, context)
        completion(Timeline(entries: [e], policy: .after(.now.addingTimeInterval(300))))
    }
    /// Leaves a receipt each time macOS asks this build for the widget's content, so a
    /// person can check which build is feeding the desktop without trusting anyone's word.
    func noteDrawn(_ e: Entry, _ context: Context) {
        let info: [String: Any] = [
            "time": ISO8601DateFormatter().string(from: e.date),
            "build": Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "?",
            "family": "\(context.family)",
            "units": e.snap?.units.count ?? -1,
        ]
        if let data = try? JSONSerialization.data(withJSONObject: info, options: [.sortedKeys]) {
            try? data.write(to: URL(fileURLWithPath: realHome() + "/.local/state/loops/widget/drawn.json"), options: .atomic)
        }
    }
}

struct EventLine: View {
    let e: Snapshot.Event
    let snap: Snapshot
    var body: some View {
        let project = snap.projects.first { $0.slug == e.project }
        let label = e.key ?? ((project?.jira ?? false) ? "No Jira issue" : (project?.name ?? e.project ?? ""))
        let warn = e.key == nil && (project?.jira ?? false)
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Circle().fill(e.type == "pr.refused" || (e.detail ?? "").contains("fail") ? Look.held
                          : e.type == "signal.received" ? Look.outer : Look.inner).frame(width: 7, height: 7)
            (Text("") + Text(label).fontWeight(.semibold).foregroundColor(warn ? Look.warn : Look.ink)
             + Text(": ").foregroundColor(Look.soft)
             + Text(e.title ?? e.unit ?? "").foregroundColor(Look.ink)
             + Text(": " + describe(e)).foregroundColor(Look.soft))
                .lineLimit(2)
        }
        .font(.system(size: 11))
    }
}

struct LoopsView: View {
    let entry: Entry
    @Environment(\.widgetFamily) var family
    var body: some View {
        if let s = entry.snap { if family == .systemExtraLarge { face(s) } else { compact(s) } }
        else {
            VStack(spacing: 6) {
                Text("Loops").font(.headline)
                Text("No loops data yet. Is the loops service set up?").font(.caption).foregroundColor(Look.soft)
            }
            .containerBackground(Look.bg, for: .widget)
        }
    }

    /// Shown projects and their units, the same at every size: those switched on in the dashboard's settings,
    /// else the inner-loop projects and any with work.
    func visible(_ s: Snapshot) -> (projects: [Snapshot.Project], units: [Snapshot.Unit]) {
        let shown = s.projects.filter { p in entry.watch?.contains(p.slug) ?? (p.inner || s.units.contains { $0.project == p.slug }) }
        let slugs = Set(shown.map(\.slug))
        return (shown, s.units.filter { slugs.contains($0.project ?? "") || ($0.project == "inbox" && entry.watch == nil) })
    }

    /// How old the picture is. Over 15 minutes it turns amber: the Loops app may have stopped feeding it.
    func age(_ s: Snapshot) -> some View {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let when = s.written.flatMap { ISO8601DateFormatter().date(from: $0) ?? fractional.date(from: $0) }
        return Group {
            if let when {
                (Text("updated ") + Text(when, style: .relative) + Text(" ago"))
                    .foregroundColor(Date.now.timeIntervalSince(when) > 900 ? Look.warn : Look.mute)
            } else {
                Text("update time unknown").foregroundColor(Look.warn)
            }
        }
        .font(.system(size: 10))
    }

    /// Smaller sizes: the rings alone (large, medium) or the counts (small). Extra Large is the full face.
    func compact(_ s: Snapshot) -> some View {
        let units = visible(s).units
        let held = units.filter(\.held).count
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Loops").font(.system(size: 13, weight: .semibold)).foregroundColor(Look.ink)
                Spacer(minLength: 0)
                if family != .systemSmall { age(s) }
            }
            if family == .systemSmall {
                Text("\(units.count) units").font(.title3.bold()).foregroundColor(Look.ink)
                Text("\(held) held").foregroundColor(held > 0 ? Look.held : Look.soft)
                Spacer(minLength: 0)
                age(s)
            } else {
                RingsView(snap: s, units: units)
            }
        }
        .containerBackground(Look.bg, for: .widget)
        .widgetURL(URL(string: "loops://dashboard"))
    }

    func face(_ s: Snapshot) -> some View {
        let (shown, units) = visible(s)
        let slugs = Set(shown.map(\.slug))
        let news = feed(s).filter { slugs.contains($0.project ?? "") }
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Text("Loops").font(.system(size: 15, weight: .semibold)).foregroundColor(Look.ink)
                if let top = news.first {
                    EventLine(e: top, snap: s).lineLimit(1)
                        .padding(.horizontal, 10).frame(height: 24)
                        .background(Capsule().fill(Look.panel))
                }
                Spacer(minLength: 0)
                age(s)
            }
            HStack(alignment: .top, spacing: 14) {
                VStack(spacing: 8) {
                    RingsView(snap: s, units: units)
                    HStack(spacing: 6) {
                        ForEach(shown) { p in
                            HStack(spacing: 5) {
                                Circle().fill(p.inner ? Look.color(p.slug) : Look.off).frame(width: 8, height: 8)
                                Text(p.name).font(.system(size: 11, weight: .semibold))
                            }
                            .foregroundColor(p.inner ? Look.ink : Look.mute)
                            .padding(.horizontal, 10).frame(height: 24)
                            .background(Capsule().fill(p.inner ? Color(red: 0.15, green: 0.17, blue: 0.2) : .clear))
                            .overlay(Capsule().stroke(Color(red: 0.23, green: 0.25, blue: 0.29)))
                        }
                    }
                }
                VStack(alignment: .leading, spacing: 7) {
                    Text("Recent").font(.system(size: 11, weight: .semibold)).foregroundColor(Look.mute)
                    ForEach(Array(news.prefix(7).enumerated()), id: \.offset) { _, e in EventLine(e: e, snap: s) }
                    Spacer(minLength: 0)
                }
                .frame(width: 250)
                .padding(.leading, 12)
                .overlay(alignment: .leading) { Rectangle().fill(Color(red: 0.15, green: 0.17, blue: 0.2)).frame(width: 1) }
            }
        }
        .containerBackground(Look.bg, for: .widget)
        .widgetURL(URL(string: "loops://dashboard"))
    }
}

extension Array { subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil } }

@main
struct LoopsWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "LoopsRings", provider: Provider()) { LoopsView(entry: $0) }
            .configurationDisplayName("Loops")
            .description("Where your work sits in the inner and outer loops.")
            .supportedFamilies([.systemExtraLarge, .systemLarge, .systemMedium, .systemSmall])
    }
}
