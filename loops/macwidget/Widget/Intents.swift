import AppIntents
import WidgetKit

let pickedPath = realHome() + "/.local/state/loops/widget/picked.txt"

func pickedUnit() -> String? {
    let s = (try? String(contentsOfFile: pickedPath, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    return s.isEmpty ? nil : s
}

/// Clicking an atom shows its details; clicking the rings elsewhere brings Recent back.
struct PickUnit: AppIntent {
    static var title: LocalizedStringResource = "Show a unit of work"
    static var isDiscoverable = false
    @Parameter(title: "Unit") var unit: String
    init() {}
    init(unit: String) { self.unit = unit }
    func perform() async throws -> some IntentResult {
        try? unit.write(toFile: pickedPath, atomically: true, encoding: .utf8)
        return .result()
    }
}
