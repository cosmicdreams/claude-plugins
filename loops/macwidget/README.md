# Loops widget (macOS)

An Extra Large desktop widget that draws the inner and outer loops, and a menu bar app that keeps it current.

- The app runs `~/.local/share/loops/scripts/loops.py watch` and, on each event (at most every 20 seconds), writes `status --json` to `~/.local/state/loops/widget/snapshot.json` and asks the widget to redraw. Its window and menu show how many units are held, whether the widget is drawing, Open dashboard and Open at login. It reads the display settings (`~/.config/loops/widget.json`, edited in the dashboard) on every refresh.
- The widget reads only that snapshot and is display-only. Clicking it opens `loops://dashboard`, which the app answers by opening the dashboard in the browser.

Build (Xcode installed; no Apple ID needed, it signs to run locally):

    brew install xcodegen
    xcodegen generate
    DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project LoopsWidget.xcodeproj -scheme Loops -configuration Release -derivedDataPath build build
    cp -R build/Build/Products/Release/Loops.app /Applications/ && open /Applications/Loops.app
