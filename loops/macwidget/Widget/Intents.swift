import AppIntents
import WidgetKit

struct ProjectEntity: AppEntity {
    let id: String
    let name: String
    static var typeDisplayRepresentation: TypeDisplayRepresentation { "Project" }
    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)") }
    static var defaultQuery = ProjectQuery()
}

struct ProjectQuery: EntityQuery {
    func all() -> [ProjectEntity] { (Snapshot.load()?.projects ?? []).map { ProjectEntity(id: $0.slug, name: $0.name) } }
    func entities(for identifiers: [String]) async throws -> [ProjectEntity] { all().filter { identifiers.contains($0.id) } }
    func suggestedEntities() async throws -> [ProjectEntity] { all() }
}

/// Right-click the widget, Edit "Loops": the projects it watches. None chosen means the default.
struct LoopsConfig: WidgetConfigurationIntent {
    static var title: LocalizedStringResource = "Loops"
    static var description = IntentDescription("Choose the projects this widget watches.")
    @Parameter(title: "Projects") var projects: [ProjectEntity]?
}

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
