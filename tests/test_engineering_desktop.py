from arx.desktop.app import ARXDesktopApp
from arx.desktop.ux import UIStateStore
from arx.engineering.reports import load
from pathlib import Path


def test_engineering_navigation_filter_and_details(tmp_path):
    app = ARXDesktopApp(state_store=UIStateStore(tmp_path / "state.json"))
    try:
        panel = app.engineering
        panel.show(load(Path(__file__).parent / "fixtures/arx4-rust-183.json"))
        panel.section.set("Software")
        panel.search.set("rustc")
        app.update()
        assert len(panel.tree.get_children()) == 1
        assert "PROBE_FAILED" in panel.evidence.get("1.0", "end")
        panel.section.set("Settings")
        panel.render()
        assert panel.preferences.winfo_manager() == "pack"
        panel.dark.set(False)
        panel.change_theme()
        panel.dark.set(True)
        panel.change_theme()
    finally:
        app.destroy()
