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
    @Published var shown: Set<String> = []
    @Published var widgetState = ""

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

    /// Display settings are edited in the dashboard; read them fresh each time so a change shows at the next redraw.
    func loadSettings() {
        guard let data = FileManager.default.contents(atPath: settings),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
        names = (obj["names"] as? [String: String]) ?? [:]
        jira = Feeder.jiraBase((obj["jira_base"] as? String) ?? "")
        shown = Set((obj["watch"] as? [String]) ?? [])
    }

    /// Opens the dashboard in the browser, signed in with the token loops setup wrote.
    func openDashboard() {
        if let why = Feeder.openDashboard() { problem = why }
    }

    static func openDashboard() -> String? {
        let path = FileManager.default.homeDirectoryForCurrentUser.path + "/.config/loops/dashboard-token"
        guard let token = (try? String(contentsOfFile: path, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines),
              !token.isEmpty, let url = URL(string: "http://127.0.0.1:4280/?t=" + token) else {
            return "No dashboard token yet: run loops.py setup."
        }
        NSLog("loops: opening the dashboard")
        NSWorkspace.shared.open(url)
        return nil
    }

    func refresh() {
        loadSettings()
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
        let base = Feeder.jiraBase(jira); if !base.isEmpty { obj["jira_base"] = base }
        obj["watch"] = Array(shown).sorted()
        obj["written"] = ISO8601DateFormatter().string(from: .now) // the widget shows how old its picture is
        let units = (obj["units"] as? [[String: Any]]) ?? []
        self.units = units.count
        held = units.filter { ($0["held"] as? Bool) == true }.count
        if let out = try? JSONSerialization.data(withJSONObject: obj) {
            let url = URL(fileURLWithPath: dir + "/snapshot.json")
            try? out.write(to: url, options: .atomic)
            WidgetCenter.shared.reloadTimelines(ofKind: "LoopsRings")
        }
        last = .now
        Task { try? await Task.sleep(for: .seconds(5)); checkWidget() }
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
            // End of file stays readable, so a handler left in place runs forever and holds a processor core.
            if h.availableData.isEmpty { h.readabilityHandler = nil; return }
            Task { @MainActor in self.soon() }
        }
        p.terminationHandler = { _ in
            Task { @MainActor in try? await Task.sleep(for: .seconds(10)); self.watch() }
        }
        try? p.run()
        watcher = p
    }

    /// Any Jira address pasted in (a board, a project, an issue) becomes the issue-link form: https://host/browse/
    static func jiraBase(_ text: String) -> String {
        let t = text.trimmingCharacters(in: .whitespaces)
        guard let url = URL(string: t), url.scheme == "https", let host = url.host, !host.isEmpty else { return "" }
        return "https://\(host)/browse/"
    }

    /// Reads the receipt the widget writes each time it draws, so the app can say whether it is working.
    func checkWidget() {
        let path = dir + "/drawn.json"
        guard let data = FileManager.default.contents(atPath: path),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let time = obj["time"] as? String, let when = ISO8601DateFormatter().date(from: time) else {
            widgetState = "The widget has not drawn with this version yet. If one is on your desktop, remove it and add Loops again."
            return
        }
        let age = Date.now.timeIntervalSince(when)
        widgetState = age < 900
            ? "Widget drew at \(when.formatted(date: .omitted, time: .shortened)) (build \(obj["build"] as? String ?? "?"), \(obj["units"] as? Int ?? 0) units)."
            : "The widget last drew at \(when.formatted(date: .omitted, time: .shortened)). It may have been removed."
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
            if !feeder.widgetState.isEmpty {
                Text(feeder.widgetState).foregroundStyle(feeder.widgetState.hasPrefix("Widget drew") ? Color.green : Color.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if feeder.jira.hasPrefix("https://") { Text("Jira links: \(feeder.jira)KEY").font(.caption).foregroundStyle(.secondary) }
            Text("This app keeps the Loops desktop widget current; clicking the widget opens the dashboard. Display settings (project names, which projects show, Jira link) are in the dashboard.")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button("Open dashboard") { feeder.openDashboard() }.keyboardShortcut(.defaultAction)
                Button("Refresh now") { feeder.refresh() }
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

/// The widget links to loops://dashboard; answer it by opening the dashboard, without bringing up a window.
final class OpenLinks: NSObject, NSApplicationDelegate {
    func application(_ application: NSApplication, open urls: [URL]) {
        if urls.contains(where: { $0.scheme == "loops" }) { _ = Feeder.openDashboard() }
    }
}

@main
struct LoopsApp: App {
    @NSApplicationDelegateAdaptor(OpenLinks.self) var links
    @StateObject var feeder = Feeder()
    @State var atLogin = SMAppService.mainApp.status == .enabled

    var body: some Scene {
        Window("Loops", id: "main") { MainView(feeder: feeder, atLogin: $atLogin) }
            .windowResizability(.contentSize)
            .handlesExternalEvents(matching: [])
        MenuBarExtra(feeder.held > 0 ? "Loops · \(feeder.held) held" : "Loops", systemImage: "circle.circle") {
            Text("\(feeder.units) units in the loops")
            if !feeder.problem.isEmpty { Text(feeder.problem) }
            Button("Refresh now") { feeder.refresh() }
            Button("Open dashboard") { feeder.openDashboard() }
            Toggle("Open at login", isOn: Binding(get: { atLogin }, set: { on in
                do { if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() } } catch {}
                atLogin = SMAppService.mainApp.status == .enabled
            }))
            Divider()
            Button("Quit Loops") { NSApp.terminate(nil) }
        }
    }
}
