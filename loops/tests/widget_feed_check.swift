// Compiled with macwidget/Widget/Model.swift by tests/test_widget.py: the widget's Recent keeps every event type a
// step enters on (here signal.diagnosed) and unit.closed, and drops types no step claims.
import Foundation

let snapshot = """
{"units": [], "projects": [], "recent": [],
 "steps": {"outer": [{"id": "sense", "name": "Sense", "enters_on": ["signal.received"]},
                     {"id": "diagnose", "name": "Diagnose", "enters_on": ["signal.diagnosed"]}]},
 "latest": [{"type": "signal.diagnosed", "unit": "acme:sig-1"}, {"type": "unit.closed", "unit": "ACME-1"},
            {"type": "head.observed", "unit": "ACME-2"}]}
"""
let s = try! JSONDecoder().decode(Snapshot.self, from: Data(snapshot.utf8))
print(feed(s).map { $0.type }.joined(separator: ","))
