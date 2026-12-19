# Loops widget (macOS)

An Extra Large desktop widget that draws the inner and outer loops, and a menu bar app that keeps it current.

- The app runs `~/.local/share/loops/scripts/loops.py watch` and, on each event (at most every 20 seconds), writes `status --json` to `~/.local/state/loops/widget/snapshot.json` and asks the widget to redraw. Its menu shows how many units are held, project names, the Jira link and Open at login.
- The widget reads only that snapshot. Click an atom for its details; click the rings elsewhere for Recent. Right-click, Edit "Loops", to choose the projects it watches.

Build (Xcode installed; no Apple ID needed, it signs to run locally):

    brew install xcodegen
    xcodegen generate
    DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project LoopsWidget.xcodeproj -scheme Loops -configuration Release -derivedDataPath build build
    cp -R build/Build/Products/Release/Loops.app /Applications/ && open /Applications/Loops.app
