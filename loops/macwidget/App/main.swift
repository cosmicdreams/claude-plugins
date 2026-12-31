// Loops' notifications, under Loops' own name. The app has no window and does not stay running:
//   Loops --notify <title> <text> [unit]   send one, then quit. Exit 3: not allowed to notify.
//   Loops --status                         print whether it may notify, and whether notifications stay on screen.
//   opened by a click on a notification    open that unit in the dashboard, then quit.
//   opened by hand                         ask for permission the first time, open the dashboard, then quit.
import AppKit
import UserNotifications

let center = UNUserNotificationCenter.current()

func finish(_ code: Int32, _ words: String = "") -> Never {
    if !words.isEmpty { print(words) }
    exit(code)
}

/// The dashboard, signed in with the token loops setup wrote, at one unit when it is known.
func openDashboard(_ unit: String) {
    let path = FileManager.default.homeDirectoryForCurrentUser.path + "/.config/loops/dashboard-token"
    let token = ((try? String(contentsOfFile: path, encoding: .utf8)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let plain = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")
    let part = { (text: String) in text.addingPercentEncoding(withAllowedCharacters: plain) ?? "" }
    let address = "http://127.0.0.1:4280/?t=" + part(token) + (unit.isEmpty ? "" : "#unit=" + part(unit))
    if let url = URL(string: address) { NSWorkspace.shared.open(url) }
}

final class Clicks: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    var clicked = false

    func applicationWillFinishLaunching(_ note: Notification) { center.delegate = self }

    func applicationDidFinishLaunching(_ note: Notification) {
        // A click arrives just after launch. With none, a person opened the app.
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            if self.clicked { return }
            center.requestAuthorization(options: [.alert, .sound]) { _, _ in
                DispatchQueue.main.async { self.open("") }
            }
        }
    }

    func open(_ unit: String) {
        openDashboard(unit)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { NSApp.terminate(nil) }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        clicked = true
        let unit = response.notification.request.content.userInfo["unit"] as? String ?? ""
        DispatchQueue.main.async { self.open(unit); done() }
    }
}

let args = Array(CommandLine.arguments.dropFirst())
if args.first == "--notify", args.count >= 3 {
    let content = UNMutableNotificationContent()
    content.title = args[1]
    content.body = args[2]
    content.sound = .default
    let unit = args.count > 3 ? args[3] : ""
    content.userInfo = ["unit": unit]
    // The same item again replaces its earlier notification instead of piling up.
    let name = unit.isEmpty ? UUID().uuidString : unit
    center.requestAuthorization(options: [.alert, .sound]) { allowed, error in
        if !allowed { finish(3, "not allowed to notify\(error.map { ": \($0.localizedDescription)" } ?? "")") }
        center.add(UNNotificationRequest(identifier: name, content: content, trigger: nil)) { error in
            if let error { finish(1, error.localizedDescription) }
            finish(0)
        }
    }
    RunLoop.main.run()
} else if args.first == "--status" {
    center.getNotificationSettings { s in
        let may = s.authorizationStatus == .authorized ? "allowed" : s.authorizationStatus == .denied ? "refused" : "not asked"
        finish(0, "{\"notifications\": \"\(may)\", \"stay\": \(s.alertStyle == .alert)}")
    }
    RunLoop.main.run()
} else {
    let clicks = Clicks()
    NSApplication.shared.delegate = clicks
    NSApplication.shared.setActivationPolicy(.accessory)
    NSApplication.shared.run()
}
