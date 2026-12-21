import AppIntents
import SwiftUI

/// `start` is where a ring begins and ends, in degrees clockwise from the top. The rings face each other there
/// (inner at 3 o'clock, outer at 9 o'clock), so work changing loops crosses the short gap between them.
struct RingGeo { let loop: String; let c: CGPoint; let R: CGFloat; let W: CGFloat; let hue: Color; let start: Double }

func geometry(_ size: CGSize) -> [RingGeo] {
    let r = min(size.width / 4.6, size.height / 2.25)
    return [RingGeo(loop: "inner", c: CGPoint(x: size.width * 0.27, y: size.height / 2), R: r * 0.72, W: r * 0.22, hue: Look.inner, start: 90),
            RingGeo(loop: "outer", c: CGPoint(x: size.width * 0.73, y: size.height / 2), R: r, W: r * 0.23, hue: Look.outer, start: 270)]
}

/// Seconds since 1970 for an event time, with or without fractions, so order follows time and not text.
func seconds(_ text: String?) -> Double {
    guard let text else { return 0 }
    let plain = ISO8601DateFormatter()
    let fractional = ISO8601DateFormatter()
    fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return (fractional.date(from: text) ?? plain.date(from: text))?.timeIntervalSince1970 ?? 0
}

/// One "+N" marker: the units at a full step that did not fit.
struct More { let id: String; let at: CGPoint; let dot: CGFloat; let count: Int }

/// Where each unit rests: against the end of its step, two lanes, oldest first. A step holds only as many dots as
/// fit inside it; the rest become one "+N" marker in its last slot. Same rule as the dashboard's rings.js.
func layout(_ units: [Snapshot.Unit], _ snap: Snapshot, _ size: CGSize) -> (spots: [(Snapshot.Unit, CGPoint, CGFloat)], more: [More]) {
    var out: [(Snapshot.Unit, CGPoint, CGFloat)] = []
    var more: [More] = []
    for g in geometry(size) {
        let n = max(snap.steps[g.loop]?.count ?? 1, 1), span = 360.0 / Double(n)
        let dot: CGFloat = max(5, g.W * 0.2)
        let gap = Double(dot * 2.2 / g.R) * 57.3
        let dotDeg = Double(dot / g.R) * 57.3
        let room = max(1, Int(((span - 4 - gap * 1.25 - dotDeg) / gap).rounded(.down)) + 1) * 2
        let groups = Dictionary(grouping: units.filter { $0.loop == g.loop }, by: { $0.step })
        for (step, list) in groups {
            func slot(_ i: Int) -> CGPoint {
                let lane = i % 2, col = i / 2
                let ang = g.start + Double(step + 1) * span - 2 - gap * 0.75 - Double(col) * gap - Double(lane) * gap / 2
                let rr = g.R + (lane == 1 ? -g.W / 4.5 : g.W / 4.5)
                let t = (ang - 90) * .pi / 180
                return CGPoint(x: g.c.x + rr * cos(t), y: g.c.y + rr * sin(t))
            }
            let sorted = list.sorted { seconds($0.since) < seconds($1.since) }
            let fits = sorted.count > room ? room - 1 : sorted.count
            // Who goes behind the marker: the newest un-held units first. Held work keeps its dot.
            let order = sorted.filter { $0.held } + sorted.filter { !$0.held }
            let hidden = Set(order.suffix(sorted.count - fits).map(\.unit))
            for (i, u) in sorted.filter({ !hidden.contains($0.unit) }).enumerated() { out.append((u, slot(i), dot)) }
            if !hidden.isEmpty {
                more.append(More(id: "\(g.loop)-\(step)", at: slot(fits), dot: dot, count: hidden.count))
            }
        }
    }
    return (out, more)
}

func placements(_ units: [Snapshot.Unit], _ snap: Snapshot, _ size: CGSize) -> [(Snapshot.Unit, CGPoint, CGFloat)] {
    layout(units, snap, size).spots
}

struct RingsView: View {
    let snap: Snapshot
    let units: [Snapshot.Unit]

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                Canvas { ctx, size in
                    for g in geometry(size) {
                        let steps = snap.steps[g.loop] ?? []
                        let n = max(steps.count, 1), span = 360.0 / Double(n)
                        for i in 0..<n {
                            let a1 = g.start + Double(i) * span + 2, a2 = g.start + Double(i + 1) * span - 2
                            var p = Path()
                            p.addArc(center: g.c, radius: g.R + g.W / 2, startAngle: .degrees(a1 - 90), endAngle: .degrees(a2 - 90), clockwise: false)
                            p.addArc(center: g.c, radius: g.R - g.W / 2, startAngle: .degrees(a2 - 90), endAngle: .degrees(a1 - 90), clockwise: true)
                            p.closeSubpath()
                            let busy = units.contains { $0.loop == g.loop && $0.step == i }
                            ctx.fill(p, with: .color(g.hue.opacity(busy ? 0.26 : 0.09)))
                            ctx.stroke(p, with: .color(g.hue.opacity(0.6)), lineWidth: 1.5)
                        }
                        ctx.draw(Text(g.loop == "inner" ? "Inner loop" : "Outer loop").font(.system(size: 12)).foregroundColor(Look.ink), at: g.c)
                    }
                }
                .allowsHitTesting(false)
                let placed = layout(units, snap, geo.size)
                ForEach(placed.spots, id: \.0.unit) { u, pt, dot in
                    Atom(unit: u, dot: dot, jira: snap.projects.first { $0.slug == u.project }?.jira ?? false)
                        .position(pt)
                }
                ForEach(placed.more, id: \.id) { m in
                    Text("+\(m.count)").font(.system(size: max(8, m.dot * 1.1), weight: .semibold)).foregroundColor(Look.ink)
                        .frame(width: m.dot * 2.8, height: m.dot * 2.8)
                        .background(Circle().fill(Look.bg).overlay(Circle().stroke(Look.ink.opacity(0.6), lineWidth: 1)))
                        .position(m.at)
                }
            }
        }
    }
}

struct Atom: View {
    let unit: Snapshot.Unit
    let dot: CGFloat
    let jira: Bool
    var body: some View {
        let color = Look.color(unit.project)
        ZStack {
            Circle().fill((unit.held ? Look.held : color).opacity(0.3)).frame(width: dot * 3.6, height: dot * 3.6)
            Circle().fill(color).frame(width: dot * 2, height: dot * 2)
                .overlay(Circle().stroke(unit.held ? Look.held : Look.bg, lineWidth: unit.held ? 2.2 : 1))
            if unit.key == nil && jira {
                Circle().fill(Look.warn).frame(width: dot, height: dot)
                    .overlay(Circle().stroke(Look.bg, lineWidth: 1)).offset(x: dot, y: -dot)
            }
        }
        .frame(width: dot * 3.6, height: dot * 3.6)
        .contentShape(Circle())
    }
}
