"""Static checks for the web dashboard screen (integrations/web/static).

Contract: docs/asterbraid/design/2026-12-10-1640-W-DESIGN.md §5.4 (static names), §5.6.0 (blocks and
actions), §5.3 (CSRF in memory), §9.1 (textContent only, no external URL), §14 W-UI rows.
The screen is a block renderer; these tests read the files as text (no JS runtime is needed).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "integrations" / "web" / "static"
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(js|css|svg|png|ico)$")
TABS = ["overview", "tasks", "agents", "decisions", "git", "activity", "commands", "backlog", "models"]
BLOCK_TYPES = ["section", "line", "notice", "item", "group", "actions", "bars", "timeline"]
API_PATHS = {"/api/session", "/api/view", "/api/models", "/api/doc", "/api/refresh", "/api/dashboard",
             "/api/comparison", "/api/shutdown"}
ACTION_KINDS = {"approve", "revise", "decide-answer", "decide-comment", "away-review", "away-review-all",
                "unblock", "pause", "resume", "decision-policy", "review-mode", "limit", "priority",
                "model-apply", "effort-apply"}


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def text_files() -> dict:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(STATIC.iterdir())
            if p.suffix in (".html", ".js", ".css", ".svg")}


class WebStaticTest(unittest.TestCase):
    def test_web_static_files(self):
        self.assertTrue(STATIC.is_dir(), STATIC)
        names = set()
        for p in STATIC.iterdir():
            self.assertTrue(p.is_file(), f"no sub folders in static: {p.name}")
            names.add(p.name)
            if p.name != "index.html":
                self.assertRegex(p.name, NAME_RE, "§5.4 /static name rule")
        self.assertTrue({"index.html", "app.js", "app.css"} <= names, names)
        html = read("index.html")
        self.assertIn('src="/static/app.js"', html)
        self.assertIn('href="/static/app.css"', html)

    def test_web_static_tabs(self):
        html = read("index.html")
        self.assertEqual(re.findall(r'data-tab="([a-z]+)"', html), TABS)

    def test_web_static_no_external_or_inline(self):
        for name, text in text_files().items():
            with self.subTest(file=name):
                self.assertNotIn("http://", text)
                self.assertNotIn("https://", text)
                for bad in ('"//', "'//", "`//", "url(//", "src=//", "href=//"):
                    self.assertNotIn(bad, text)
        html = read("index.html")
        for m in re.finditer(r"<script\b([^>]*)>(.*?)</script\s*>", html, re.S | re.I):
            self.assertIn("src=", m.group(1), "every script has src")
            self.assertEqual(m.group(2).strip(), "", "no inline script body")
        self.assertIsNone(re.search(r"\sstyle\s*=", html, re.I), "no style= attribute (CSP)")
        self.assertIsNone(re.search(r"<style\b", html, re.I), "no <style> element (CSP)")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html, re.I), "no inline event handler (CSP)")
        self.assertNotIn("javascript:", html.lower())

    def test_web_static_no_unsafe_dom(self):
        js = read("app.js")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                    "new Function", 'setTimeout("', "setTimeout('", 'setInterval("', "setInterval('",
                    "setAttribute('style'", 'setAttribute("style"'):
            self.assertNotIn(bad, js)

    def test_web_static_api_paths(self):
        js = read("app.js")
        for need in ("/api/session", "/api/view", "/api/models", "/api/doc",
                     "/api/actions/model-apply", "/api/actions/effort-apply"):
            self.assertIn(need, js)
        found = re.findall(r"/api/[A-Za-z0-9_/-]*", js)
        self.assertTrue(found)
        for path in found:
            with self.subTest(path=path):
                if path.startswith("/api/actions/"):
                    kind = path[len("/api/actions/"):]
                    self.assertTrue(kind == "" or kind in ACTION_KINDS, path)
                else:
                    self.assertIn(path.rstrip("/"), API_PATHS | {"/api"})

    def test_web_static_csrf_handling(self):
        js = read("app.js")
        self.assertIn("X-AsterBraid-CSRF", js)
        self.assertIn("credentials: 'same-origin'", js)
        self.assertIn("'Content-Type': 'application/json'", js)
        self.assertIn("localStorage", js)
        for line in js.splitlines():
            if "localStorage" in line or "sessionStorage" in line:
                self.assertNotIn("csrf", line.lower(), line)
        self.assertNotIn("sessionStorage", js)
        self.assertNotIn("document.cookie", js)

    def test_web_static_action_fields(self):
        js = read("app.js")
        for field in ("steps", "input", "select", "confirm", "record", "in_detail", "open", "change",
                      "method", "endpoint", "body"):
            self.assertRegex(js, r"\.%s\b" % field, field)
        self.assertIn("opener = null", js)
        self.assertIn("noopener noreferrer", js)
        self.assertIn("{text}", js)

    def test_web_static_block_types(self):
        js = read("app.js")
        for t in BLOCK_TYPES:
            self.assertRegex(js, r"case '%s'\s*:" % t, t)


if __name__ == "__main__":
    unittest.main()
