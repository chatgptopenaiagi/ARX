"""Inspection and comparison of the canonical ARX engineering observation."""

import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from arx import RELEASE_NAME
from arx.engineering.engine import observe
from arx.engineering.reports import compare, export, isf_export, load, write_new

SECTIONS = {
    "Overview": None,
    "Hardware": "machine",
    "Software": "providers",
    "Capabilities": "capabilities",
    "Runtimes": "python_environments",
    "Native toolchains": "native_toolchains",
    "Android": "android",
    "GPU compute": "gpu_compute",
    "Databases": "databases",
    "Creative tools": "creative_tools",
    "Project analysis": "project",
    "Compatibility": "compatibility",
    "Production preflight": "production_preflight",
    "Contradictions": "contradictions",
    "History": "historical_comparison",
    "Evidence": "evidence",
    "ISF integration": "isf",
    "Settings": "settings",
    "About": "about",
}


class EngineeringPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(10, 8))
        self.app = app
        self.report = None
        self.details = {}
        self.section = tk.StringVar(value="Overview")
        self.search = tk.StringVar()
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 8))
        for label, action in (
            ("Observe", lambda: self.scan()),
            ("Select project", self.select_project),
            ("Open report", self.open_report),
            ("Compare", self.compare_report),
            ("Export", self.export_report),
        ):
            ttk.Button(toolbar, text=label, command=action).pack(
                side="left", padx=(0, 4)
            )
        ttk.Label(toolbar, text="Filter").pack(side="left", padx=(10, 3))
        ttk.Entry(toolbar, textvariable=self.search, width=18).pack(side="left")
        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True)
        nav = ttk.Frame(body)
        body.add(nav, weight=0)
        self.nav = tk.Listbox(
            nav,
            exportselection=False,
            width=20,
            bg="#17262b",
            fg="#e1edef",
            selectbackground="#225c64",
            selectforeground="white",
            font=("Segoe UI", 10),
            bd=0,
            highlightthickness=0,
            activestyle="none",
        )
        self.nav.pack(fill="both", expand=True)
        for label in SECTIONS:
            self.nav.insert("end", label)
        self.nav.selection_set(0)
        self.nav.bind("<<ListboxSelect>>", self.select)
        main = ttk.Frame(body, padding=(12, 0))
        body.add(main, weight=1)
        self.title = ttk.Label(main, text="Overview", style="Title.TLabel")
        self.title.pack(anchor="w")
        pane = ttk.Panedwindow(main, orient="vertical")
        pane.pack(fill="both", expand=True, pady=5)
        frame = ttk.Frame(pane)
        pane.add(frame, weight=3)
        self.tree = ttk.Treeview(
            frame, columns=("name", "state", "value"), show="headings", height=7
        )
        for key, label, width in (
            ("name", "Observation", 170),
            ("state", "Status", 160),
            ("value", "Evidence", 360),
        ):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, minwidth=60)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.inspect)
        self.evidence = tk.Text(
            pane,
            height=5,
            wrap="word",
            background="#17262b",
            foreground="#e1edef",
            font=("Consolas", 10),
            padx=10,
            pady=8,
            state="disabled",
        )
        pane.add(self.evidence, weight=1)
        self.preferences = ttk.Frame(main)
        self.dark = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            self.preferences,
            text="Dark appearance",
            variable=self.dark,
            command=self.change_theme,
        ).pack(side="left")
        self.search.trace_add("write", lambda *args: self.render())
        self.render()

    def change_theme(self):
        from .theme import set_appearance

        set_appearance(self.app, self.dark.get())
        self.render()

    def select(self, _event=None):
        if self.nav.curselection():
            self.section.set(self.nav.get(self.nav.curselection()[0]))
            self.render()

    def display(self, value):
        self.evidence.configure(state="normal")
        self.evidence.delete("1.0", "end")
        self.evidence.insert(
            "end",
            value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False, indent=2),
        )
        self.evidence.configure(state="disabled")

    def inspect(self, _event=None):
        selected = self.tree.selection()
        if selected:
            self.display(self.details[selected[0]])

    def scan(self, path=None):
        self.app._run(
            "Observe engineering environment",
            lambda: observe("project" if path else "standard", path),
            self.show,
        )

    def select_project(self):
        path = filedialog.askdirectory(parent=self)
        if path:
            self.scan(path)

    def show(self, report):
        self.report = report
        self.render()

    def open_report(self):
        path = filedialog.askopenfilename(
            parent=self, filetypes=[("ARX JSON", "*.json")]
        )
        if path:
            self.app._run("Open report", lambda: load(path), self.show)

    def compare_report(self):
        if not self.report:
            self.display("Open or observe the current report first.")
            return
        path = filedialog.askopenfilename(
            parent=self,
            title="Select the earlier observation",
            filetypes=[("ARX JSON", "*.json")],
        )
        if path:

            def complete(diff):
                self.report["historical_comparison"] = diff
                self.nav.selection_clear(0, "end")
                self.nav.selection_set(list(SECTIONS).index("History"))
                self.select()

            self.app._run(
                "Compare observations",
                lambda: compare(load(path), self.report),
                complete,
            )

    def export_report(self):
        if not self.report:
            self.display("Open or observe a report first.")
            return
        exchange = self.section.get() == "ISF integration"
        path = filedialog.asksaveasfilename(
            parent=self,
            defaultextension=".json",
            filetypes=[("JSON", "*.json")]
            if exchange
            else [
                ("JSON", "*.json"),
                ("HTML", "*.html"),
                ("CSV", "*.csv"),
                ("Markdown", "*.md"),
            ],
        )
        if not path:
            return
        try:
            if exchange:
                write_new(path, json.dumps(isf_export(self.report), indent=2))
            else:
                safe = messagebox.askyesnocancel(
                    "Report privacy",
                    "Use the public-safe projection? Choose No for a local detailed report.",
                    parent=self,
                )
                if safe is None:
                    return
                export(path, self.report, safe)
            self.app._set_status("Exported " + Path(path).name)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Export", str(exc), parent=self)

    def render(self):
        section = self.section.get()
        self.title.configure(text=section)
        self.preferences.pack_forget()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.details.clear()
        self.display("")
        if section == "Settings":
            self.preferences.pack(anchor="w")
            self.display("Appearance applies to this session.")
            return
        if section == "About":
            self.display(
                RELEASE_NAME
                + "\nUniversal Engineering Intelligence\nLocal Windows observation and project compatibility analysis."
            )
            return
        if not self.report:
            self.display(
                "Choose Observe to inspect this machine, Select project to assess a build, or Open report to review saved evidence."
            )
            return
        r = self.report
        key = SECTIONS[section]
        if section == "Overview":
            data = {
                "Providers observed": sum(
                    p["presence"] == "PRESENT" for p in r["providers"].values()
                ),
                "Python environments": len(r["python_environments"]),
                "Contradictions": len(r["contradictions"]),
                "Scan scope": r["observation"].get("scope"),
                "Observed at": r["generated_at"],
            }
        elif key == "isf":
            data = isf_export(r)
        else:
            data = r.get(key)
        if not data:
            self.display("No observations in this scope.")
            return
        entries = data.items() if isinstance(data, dict) else enumerate(data)
        for label, value in entries:
            raw = json.dumps(value, ensure_ascii=False)
            if self.search.get().casefold() not in (str(label) + raw).casefold():
                continue
            summary = raw[:160]
            status = ""
            if isinstance(value, dict):
                label = value.get("id", value.get("target", value.get("name", label)))
                status = value.get(
                    "status", value.get("presence", value.get("compatibility", ""))
                )
                summary = (
                    value.get("interpretation")
                    or value.get("explanation")
                    or value.get("path")
                    or summary
                )
                if value.get("execution_health"):
                    status += " / " + value["execution_health"]
            health = str(status)
            tag = (
                "warn"
                if any(
                    k in health
                    for k in ("FAILED", "CONTEXT", "CONSTRAINED", "DENIED", "TIMEOUT")
                )
                else "bad"
                if "BLOCKED" in health or "INCOMPATIBLE" in health
                else "good"
                if "HEALTHY" in health or health == "READY"
                else "neutral"
            )
            item = self.tree.insert(
                "", "end", values=(label, status, summary), tags=(tag,)
            )
            self.details[item] = value
        colors = (
            ("#82d8ac", "#ffcc7b", "#ff9291", "#c5cfd4")
            if self.dark.get()
            else ("#22623c", "#714500", "#9a2424", "#34444a")
        )
        for tag, color in zip(("good", "warn", "bad", "neutral"), colors):
            self.tree.tag_configure(tag, foreground=color)
        if self.details:
            first = next(iter(self.details))
            self.tree.selection_set(first)
            self.inspect()
