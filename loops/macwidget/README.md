# Loops app (macOS)

Sends Loops' notifications under Loops' own name. It has no window, menu bar icon or login item, and runs only to send one or to answer a click.

- `loops.py notify` runs `Loops --notify <title> <text> [unit]`. A click opens that unit in the dashboard. Without the app, or its permission to notify, `loops.py` falls back to `osascript`, which macOS shows as Script Editor.
- `Loops --status` prints whether it may notify and whether notifications stay on screen. To make them stay: System Settings, Notifications, Loops, alert style Persistent.
- Opened by hand, it asks for permission the first time and opens the dashboard.

Build and install (Xcode installed; no Apple ID needed, it signs to run locally):

```sh
brew install xcodegen
xcodegen generate
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project LoopsWidget.xcodeproj -scheme Loops -configuration Release -derivedDataPath build build
rm -rf /Applications/Loops.app && cp -R build/Build/Products/Release/Loops.app /Applications/ && open /Applications/Loops.app
```

The folder and the Xcode project keep the name of the widget that was here before, because the reviewed proof profile builds them by that name.
