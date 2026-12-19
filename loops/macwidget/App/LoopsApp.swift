import ServiceManagement
import SwiftUI
import WidgetKit

/// Keeps the widget's data current: follows the loops bus and rewrites the snapshot the widget reads.
@MainActor
final class Feeder: ObservableObject {
    @Published var held = 0
    @Published var units = 0
    @Published var problem = ""
    @Published var projects: [(slug: String, name: String)] = []
    @Published var names: [String: String] = [:]
    @Published var jira = ""

    let home = FileManager.default.homeDirectoryForCurrentUser.path
    var script: String { home + "/.local/share/loops/scripts/loops.py" }
    var dir: String { home + "/.local/state/loops/widget" }
    var settings: String { home + "/.config/loops/widget.json" }
    let python = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
        .first { FileManager.default.isExecutableFile(atPath: $0) } ?? "/usr/bin/python3"
    var watcher: Process?
    var pending: Task<Void, Never>?
    var last = Date.distantPast

    init() {
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        if let data = FileManager.default.contents(atPath: settings),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let n = obj["names"] as? [String: String] {
            names = n
            jira = (obj["jira_base"] as? String) ?? ""
        }
        refresh()
        watch()
        Timer.scheduledTimer(withTimeInterval: 120, repeats: true) { _ in Task { @MainActor in self.refresh() } }
    }

    func run(_ args: [String]) -> Data? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-I", script] + args
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        p.environment = env
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { problem = "cannot run loops.py: \(error.localizedDescription)"; return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return data
    }

    func refresh() {
        guard let data = run(["status", "--json"]),
              var obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              obj["units"] != nil else { problem = "loops status failed; is loops set up?"; return }
        problem = ""
        // Your names win over the project's own.
        if var list = obj["projects"] as? [[String: Any]] {
            for i in list.indices { if let s = list[i]["slug"] as? String, let n = names[s], !n.isEmpty { list[i]["name"] = n } }
            obj["projects"] = list
            projects = list.compactMap { p in (p["slug"] as? String).map { ($0, (p["name"] as? String) ?? $0) } }
        }
        if jira.hasPrefix("https://") { obj["jira_base"] = jira }
        let units = (obj["units"] as? [[String: Any]]) ?? []
        self.units = units.count
        held = units.filter { ($0["held"] as? Bool) == true }.count
        if let out = try? JSONSerialization.data(withJSONObject: obj) {
            let url = URL(fileURLWithPath: dir + "/snapshot.json")
            try? out.write(to: url, options: .atomic)
            WidgetCenter.shared.reloadTimelines(ofKind: "LoopsRings2")
        }
        last = .now
    }

    /// Redraw on each event, at most every 20 seconds, so a burst of edits costs one refresh.
    func soon() {
        pending?.cancel()
        let wait = max(2, 20 - Date.now.timeIntervalSince(last))
        pending = Task { try? await Task.sleep(for: .seconds(wait)); if !Task.isCancelled { refresh() } }
    }

    func watch() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-I", script, "watch"]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        p.environment = env
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        out.fileHandleForReading.readabilityHandler = { h in
            if h.availableData.isEmpty { return }
            Task { @MainActor in self.soon() }
        }
        p.terminationHandler = { _ in
            Task { @MainActor in try? await Task.sleep(for: .seconds(10)); self.watch() }
        }
        try? p.run()
        watcher = p
    }

    func saveNames() {
        let obj: [String: Any] = ["names": names.filter { !$0.value.trimmingCharacters(in: .whitespaces).isEmpty },
                                  "jira_base": jira.trimmingCharacters(in: .whitespaces)]
        if let data = try? JSONSerialization.data(withJSONObject: obj, options: .prettyPrinted) {
            try? data.write(to: URL(fileURLWithPath: settings), options: .atomic)
        }
        refresh()
    }
}

struct NamesView: View {
    @ObservedObject var feeder: Feeder
    var body: some View {
        Form {
            Section("Names shown in the widget") {
                ForEach(feeder.projects, id: \.slug) { p in
                    TextField(p.slug, text: Binding(get: { feeder.names[p.slug] ?? "" }, set: { feeder.names[p.slug] = $0 }),
                              prompt: Text(p.name))
                }
            }
            Section("Jira issue link") {
                TextField("Link", text: $feeder.jira, prompt: Text("https://your-site.atlassian.net/browse/"))
            }
            Section {
                Text("Choose which projects the widget shows from the widget itself: right-click it, Edit \"Loops\".")
                    .font(.caption).foregroundStyle(.secondary)
                Button("Save names") { feeder.saveNames() }
            }
        }
        .formStyle(.grouped)
        .frame(width: 420, height: 460)
    }
}

struct MainView: View {
    @ObservedObject var feeder: Feeder
    @Binding var atLogin: Bool
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Loops").font(.title2.bold())
            Text("\(feeder.units) units in the loops, \(feeder.held) held.")
            if !feeder.problem.isEmpty { Text(feeder.problem).foregroundStyle(.red) }
            Text("This app keeps the Loops desktop widget current. To add the widget: Control-click the desktop, Edit Widgets, search Loops.")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button("Refresh now") { feeder.refresh() }
                SettingsLink { Text("Project names and Jira link…") }
            }
            Toggle("Open at login", isOn: Binding(get: { atLogin }, set: { on in
                do { if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() } } catch {}
                atLogin = SMAppService.mainApp.status == .enabled
            }))
        }
        .padding(20)
        .frame(width: 420)
    }
}

@main
struct LoopsApp: App {
    @StateObject var feeder = Feeder()
    @State var atLogin = SMAppService.mainApp.status == .enabled

    var body: some Scene {
        Window("Loops", id: "main") { MainView(feeder: feeder, atLogin: $atLogin) }
            .windowResizability(.contentSize)
        MenuBarExtra(feeder.held > 0 ? "Loops · \(feeder.held) held" : "Loops", systemImage: "circle.circle") {
            Text("\(feeder.units) units in the loops")
            if !feeder.problem.isEmpty { Text(feeder.problem) }
            Button("Refresh now") { feeder.refresh() }
            SettingsLink { Text("Project names…") }
            Toggle("Open at login", isOn: Binding(get: { atLogin }, set: { on in
                do { if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() } } catch {}
                atLogin = SMAppService.mainApp.status == .enabled
            }))
            Divider()
            Button("Quit Loops") { NSApp.terminate(nil) }
        }
        Settings { NamesView(feeder: feeder) }
    }
}
