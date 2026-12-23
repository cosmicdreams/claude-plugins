import Foundation
import SwiftUI

/// The real home folder: inside the sandbox NSHomeDirectory() is the container.
func realHome() -> String {
    if let pw = getpwuid(getuid()), let dir = pw.pointee.pw_dir { return String(cString: dir) }
    return NSHomeDirectory()
}

struct Snapshot: Decodable {
    struct Refs: Decodable { let branch: String?; let pr: Int?; let url: String? }
    struct Unit: Decodable, Identifiable {
        let unit: String; let project: String?; let key: String?; let title: String?
        let refs: Refs?; let loop: String; let step: Int; let held: Bool; let detail: String?; let since: String?
        var id: String { unit }
    }
    struct Step: Decodable { let id: String; let name: String; let hover: [String]?; let enters_on: [String]? }
    struct Project: Decodable, Identifiable {
        let slug: String; let name: String; let inner: Bool; let jira: Bool?
        var id: String { slug }
    }
    struct Event: Decodable {
        let time: String?; let type: String; let project: String?; let unit: String?
        let key: String?; let title: String?; let detail: String?; let url: String?
    }
    let units: [Unit]
    let steps: [String: [Step]]
    let projects: [Project]
    let recent: [Event]
    /// One line per unit, newest first (written by newer loops.py; older snapshots lack it).
    let latest: [Event]?
    let jira_base: String?
    /// Projects chosen in the Loops app's settings; empty or missing means the default.
    let watch: [String]?
    /// When the Loops app wrote this snapshot (older snapshots lack it).
    let written: String?

    static func load() -> Snapshot? {
        let url = URL(fileURLWithPath: realHome() + "/.local/state/loops/widget/snapshot.json")
        guard let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(Snapshot.self, from: data)
    }
}

enum Look {
    static let bg = Color(red: 0.08, green: 0.09, blue: 0.11)
    static let panel = Color(red: 0.12, green: 0.14, blue: 0.16)
    static let ink = Color(red: 0.91, green: 0.92, blue: 0.93)
    static let soft = Color(red: 0.72, green: 0.75, blue: 0.79)
    static let mute = Color(red: 0.60, green: 0.64, blue: 0.68)
    static let inner = Color(red: 0.37, green: 0.89, blue: 0.94)
    static let outer = Color(red: 1.0, green: 0.70, blue: 0.28)
    static let held = Color(red: 1.0, green: 0.42, blue: 0.42)
    static let warn = Color(red: 1.0, green: 0.84, blue: 0.04)
    static let off = Color(red: 0.36, green: 0.38, blue: 0.43)
    // No white: on a dark face white reads as "off". Same order as the dashboard's palette.
    // No white: on a dark face white reads as "off". Same order as the dashboard's palette.
    static let palette: [Color] = [
        Color(red: 0.71, green: 0.61, blue: 1.0), Color(red: 0.48, green: 0.84, blue: 0.63), Color(red: 1.0, green: 0.62, blue: 0.78),
        Color(red: 0.56, green: 0.72, blue: 1.0), Color(red: 0.61, green: 0.91, blue: 0.85),
        Color(red: 0.79, green: 0.89, blue: 0.42), Color(red: 1.0, green: 0.78, blue: 0.66)]
    static func color(_ slug: String?) -> Color {
        let h = (slug ?? "").unicodeScalars.reduce(UInt32(7)) { ($0 &* 31) &+ $1.value }
        return palette[Int(h % UInt32(palette.count))]
    }
}

/// One recent event in the agreed form: KEY: title: what changed.
func describe(_ e: Snapshot.Event) -> String {
    let d = e.detail ?? ""
    switch e.type {
    case "unit.picked": return "picked up"
    case "quick.checked": return "quick checks " + (d.isEmpty ? "ran" : d)
    case "proof.finished": return "ready proof " + (d.isEmpty ? "finished" : d)
    case "pr.allowed": return "PR gate allowed it"
    case "pr.refused": return "PR gate refused: " + d
    case "pr.opened": return "pull request opened"
    case "review.updated": return "review: " + (d.isEmpty ? "updated" : d)
    case "pr.merged": return "merged"
    case "unit.closed": return "closed without merging"
    case "signal.received": return "signal: " + (d.isEmpty ? (e.title ?? "") : d)
    default: return e.type
    }
}

/// Event types worth reading: every type a step enters on, plus unit.closed (it belongs to no step).
/// An older snapshot without enters_on falls back to the fixed list.
func knownTypes(_ s: Snapshot) -> Set<String> {
    let fromSteps = Set(s.steps.values.flatMap { $0.flatMap { $0.enters_on ?? [] } })
    if fromSteps.isEmpty {
        return ["unit.picked", "quick.checked", "proof.finished", "pr.allowed", "pr.refused",
                "pr.opened", "review.updated", "pr.merged", "unit.closed", "signal.received"]
    }
    return fromSteps.union(["unit.closed"])
}

/// Recent events worth reading: known types, each piece of news once.
func feed(_ s: Snapshot) -> [Snapshot.Event] {
    let known = knownTypes(s)
    if let latest = s.latest { return latest.filter { known.contains($0.type) } }
    var seen = Set<String>()
    return s.recent.filter { e in
        let k = (e.unit ?? "") + "|" + e.type + "|" + (e.detail ?? "")
        guard known.contains(e.type), !seen.contains(k) else { return false }
        seen.insert(k)
        return true
    }
}
