import AppIntents
import SwiftUI

struct RingGeo { let loop: String; let c: CGPoint; let R: CGFloat; let W: CGFloat; let hue: Color }

func geometry(_ size: CGSize) -> [RingGeo] {
    let r = min(size.width / 4.6, size.height / 2.25)
    return [RingGeo(loop: "inner", c: CGPoint(x: size.width * 0.27, y: size.height / 2), R: r * 0.72, W: r * 0.22, hue: Look.inner),
            RingGeo(loop: "outer", c: CGPoint(x: size.width * 0.73, y: size.height / 2), R: r, W: r * 0.23, hue: Look.outer)]
}

/// Where each unit rests: against the end of its step, two lanes, oldest first.
func placements(_ units: [Snapshot.Unit], _ snap: Snapshot, _ size: CGSize) -> [(Snapshot.Unit, CGPoint, CGFloat)] {
    var out: [(Snapshot.Unit, CGPoint, CGFloat)] = []
    for g in geometry(size) {
        let n = max(snap.steps[g.loop]?.count ?? 1, 1), span = 360.0 / Double(n)
        let dot: CGFloat = max(5, g.W * 0.2)
        let groups = Dictionary(grouping: units.filter { $0.loop == g.loop }, by: { $0.step })
        for (step, list) in groups {
            let gap = Double(dot * 2.2 / g.R) * 57.3
            for (i, u) in list.sorted(by: { ($0.since ?? "") < ($1.since ?? "") }).enumerated() {
                let lane = i % 2, col = i / 2
                let ang = Double(step + 1) * span - 2 - gap * 0.75 - Double(col) * gap - Double(lane) * gap / 2
                let rr = g.R + (lane == 1 ? -g.W / 4.5 : g.W / 4.5)
                let t = (ang - 90) * .pi / 180
                out.append((u, CGPoint(x: g.c.x + rr * cos(t), y: g.c.y + rr * sin(t)), dot))
            }
        }
    }
    return out
}

struct RingsView: View {
    let snap: Snapshot
    let units: [Snapshot.Unit]
    let picked: String?

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                Button(intent: PickUnit(unit: "")) { Color.clear.contentShape(Rectangle()) }
                    .buttonStyle(.plain)
                Canvas { ctx, size in
                    for g in geometry(size) {
                        let steps = snap.steps[g.loop] ?? []
                        let n = max(steps.count, 1), span = 360.0 / Double(n)
                        for i in 0..<n {
                            let a1 = Double(i) * span + 2, a2 = Double(i + 1) * span - 2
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
                ForEach(placements(units, snap, geo.size), id: \.0.unit) { u, pt, dot in
                    Button(intent: PickUnit(unit: u.unit)) { Atom(unit: u, dot: dot, selected: u.unit == picked) }
                        .buttonStyle(.plain)
                        .position(pt)
                }
            }
        }
    }
}

struct Atom: View {
    let unit: Snapshot.Unit
    let dot: CGFloat
    let selected: Bool
    var body: some View {
        let color = Look.color(unit.project)
        ZStack {
            Circle().fill((unit.held ? Look.held : color).opacity(0.3)).frame(width: dot * 3.6, height: dot * 3.6)
            Circle().fill(color).frame(width: dot * 2, height: dot * 2)
                .overlay(Circle().stroke(selected ? .white : unit.held ? Look.held : Look.bg, lineWidth: selected ? 3 : unit.held ? 2.2 : 1))
            if unit.key == nil {
                Circle().fill(Look.warn).frame(width: dot, height: dot)
                    .overlay(Circle().stroke(Look.bg, lineWidth: 1)).offset(x: dot, y: -dot)
            }
        }
        .frame(width: dot * 3.6, height: dot * 3.6)
        .contentShape(Circle())
    }
}
