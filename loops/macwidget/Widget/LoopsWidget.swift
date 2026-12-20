import SwiftUI
import WidgetKit

struct Entry: TimelineEntry {
    let date: Date
    let snap: Snapshot?
    let watch: Set<String>?
    let picked: String?
}

/// No widget-side configuration: macOS can hand any Loops widget to this build, even one placed
/// by an older build, and it still draws. Projects are chosen in the Loops app's settings.
struct Provider: TimelineProvider {
    func entry() -> Entry {
        let snap = Snapshot.load()
        let chosen = Set(snap?.watch ?? [])
        return Entry(date: .now, snap: snap, watch: chosen.isEmpty ? nil : chosen, picked: pickedUnit())
    }
    func placeholder(in context: Context) -> Entry { Entry(date: .now, snap: nil, watch: nil, picked: nil) }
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

struct KeyLabel: View {
    let key: String?
    var body: some View {
        if let key { Text(key).fontWeight(.semibold).foregroundColor(Look.ink) }
        else {
            Text("No Jira issue").foregroundColor(Look.warn)
                .padding(.horizontal, 5).background(Capsule().fill(Color(red: 0.23, green: 0.2, blue: 0.09)))
        }
    }
}

struct EventLine: View {
    let e: Snapshot.Event
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Circle().fill(e.type == "pr.refused" || (e.detail ?? "").contains("fail") ? Look.held
                          : e.type == "signal.received" ? Look.outer : Look.inner).frame(width: 7, height: 7)
            (Text("") + Text(e.key ?? "No Jira issue").fontWeight(.semibold).foregroundColor(e.key == nil ? Look.warn : Look.ink)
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

    /// Smaller sizes: the rings alone (large, medium) or the counts (small). Extra Large is the full face.
    func compact(_ s: Snapshot) -> some View {
        let held = s.units.filter(\.held).count
        return VStack(alignment: .leading, spacing: 6) {
            Text("Loops").font(.system(size: 13, weight: .semibold)).foregroundColor(Look.ink)
            if family == .systemSmall {
                Text("\(s.units.count) units").font(.title3.bold()).foregroundColor(Look.ink)
                Text("\(held) held").foregroundColor(held > 0 ? Look.held : Look.soft)
                Spacer(minLength: 0)
            } else {
                RingsView(snap: s, units: s.units, picked: nil)
            }
        }
        .containerBackground(Look.bg, for: .widget)
    }

    func face(_ s: Snapshot) -> some View {
        // Watched projects: those chosen in Edit "Loops", else the inner-loop projects and any with work.
        let shown = s.projects.filter { p in entry.watch?.contains(p.slug) ?? (p.inner || s.units.contains { $0.project == p.slug }) }
        let slugs = Set(shown.map(\.slug))
        let units = s.units.filter { slugs.contains($0.project ?? "") || ($0.project == "inbox" && entry.watch == nil) }
        let news = feed(s).filter { slugs.contains($0.project ?? "") }
        let sel = units.first { $0.unit == entry.picked }
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Text("Loops").font(.system(size: 15, weight: .semibold)).foregroundColor(Look.ink)
                if let top = news.first {
                    EventLine(e: top).lineLimit(1)
                        .padding(.horizontal, 10).frame(height: 24)
                        .background(Capsule().fill(Look.panel))
                }
                Spacer(minLength: 0)
            }
            HStack(alignment: .top, spacing: 14) {
                VStack(spacing: 8) {
                    RingsView(snap: s, units: units, picked: sel?.unit)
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
                    if let u = sel { Details(u: u, snap: s) }
                    else {
                        Text("Recent").font(.system(size: 11, weight: .semibold)).foregroundColor(Look.mute)
                        ForEach(Array(news.prefix(7).enumerated()), id: \.offset) { _, e in EventLine(e: e) }
                    }
                    Spacer(minLength: 0)
                }
                .frame(width: 250)
                .padding(.leading, 12)
                .overlay(alignment: .leading) { Rectangle().fill(Color(red: 0.15, green: 0.17, blue: 0.2)).frame(width: 1) }
            }
        }
        .containerBackground(Look.bg, for: .widget)
    }
}

struct Details: View {
    let u: Snapshot.Unit
    let snap: Snapshot
    var body: some View {
        let step = snap.steps[u.loop]?[safe: u.step]?.name ?? ""
        let name = snap.projects.first { $0.slug == u.project }?.name ?? (u.project ?? "")
        let work = u.refs?.pr.map { "PR #\($0)" } ?? u.refs?.branch ?? u.unit
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Unit of work").font(.system(size: 11, weight: .semibold)).foregroundColor(Look.mute)
                Spacer()
                Button(intent: PickUnit(unit: "")) { Image(systemName: "xmark").font(.system(size: 10)) }
                    .buttonStyle(.plain).foregroundColor(Look.soft)
            }
            if let key = u.key, let base = snap.jira_base, base.hasPrefix("https://"), let url = URL(string: base + key) {
                Link(destination: url) { Text(key).fontWeight(.semibold) }
            } else { KeyLabel(key: nil) }
            Text(u.title ?? u.unit).font(.system(size: 12, weight: .semibold)).foregroundColor(Look.ink).lineLimit(3)
            if let d = u.detail, !d.isEmpty { Text(d).font(.system(size: 11)).foregroundColor(Look.soft).lineLimit(4) }
            Grid(alignment: .leading, horizontalSpacing: 8, verticalSpacing: 3) {
                GridRow { Text("Project").foregroundColor(Look.mute); Text(name) }
                GridRow { Text("Step").foregroundColor(Look.mute); Text((u.loop == "inner" ? "Inner · " : "Outer · ") + step) }
                GridRow {
                    Text("Work").foregroundColor(Look.mute)
                    if let link = u.refs?.url, link.hasPrefix("https://"), let url = URL(string: link) { Link(work, destination: url) }
                    else { Text(work).lineLimit(1) }
                }
                GridRow { Text("State").foregroundColor(Look.mute); Text(u.held ? "Held" : "Moving").foregroundColor(u.held ? Look.held : Look.ink) }
            }
            .font(.system(size: 11)).foregroundColor(Look.ink)
        }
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
