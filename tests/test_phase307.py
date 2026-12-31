"""Version 3.0.7: PWA polish, landing links, version and changelog checks."""

from __future__ import annotations

import json
from pathlib import Path

from app import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_version_and_changelog_307(client):
    assert __version__ == "3.2.0"
    assert "Version: **3.2.0**" in (ROOT / "README.md").read_text()
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert "Version 3.0.7" in changelog and "Version 3.1" in changelog
    headings = [line for line in changelog.splitlines() if line.startswith("## ")]
    assert headings[0].startswith("## Version 3.2")
    assert headings[-1].startswith("## Patch 1 ")
    assert "newest first" in changelog.lower()
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["version"] == "3.2.0"


def test_pwa_manifest_is_polished_and_icons_exist():
    manifest = json.loads((ROOT / "website" / "static" / "manifest.json").read_text())
    assert manifest["name"] == "QuizForge — Study smarter"
    assert manifest["short_name"] == "QuizForge"
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"
    assert manifest["theme_color"] == "#0A0A0B"
    purposes = {icon.get("purpose") for icon in manifest["icons"]}
    assert "any" in purposes and "maskable" in purposes
    sizes = {icon.get("sizes") for icon in manifest["icons"]}
    assert "192x192" in sizes and "512x512" in sizes
    for icon in manifest["icons"]:
        if icon["src"].startswith("/static/"):
            path = ROOT / "website" / icon["src"].lstrip("/")
            assert path.is_file(), icon["src"]
    assert len(manifest.get("shortcuts", [])) >= 3
    assert all(s.get("url", "").startswith("/") for s in manifest["shortcuts"])

    html = (ROOT / "website" / "templates" / "index.html").read_text()
    assert '<link rel="manifest" href="/static/manifest.json">' in html
    assert 'name="apple-mobile-web-app-capable" content="yes"' in html
    assert 'rel="apple-touch-icon"' in html
    assert 'id="pwa-install-btn"' in html
    assert "Unstable Dev PWA" not in html and "pwa-dev-toggle" not in html


def test_service_worker_and_install_flow():
    sw = (ROOT / "website" / "static" / "sw.js").read_text()
    assert "quizforge-pwa-v3.2.0" in sw
    assert "You're offline" in sw
    assert "networkFirst" in sw
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert "beforeinstallprompt" in js
    assert "qfInstallApp" in js and "appinstalled" in js
    assert "navigator.serviceWorker.register('/static/sw.js')" in js
    assert "qfTogglePwaDev" not in js
    assert "qfEnsureManifestLink" not in js


def test_landing_footer_links_column_and_socials():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    landing = html[html.index('id="view-home"'):html.index("<!-- ══ EXPLORE")]
    footer = landing[landing.index('<footer class="lp-footer">'):landing.index('</footer>')]
    assert "<h4>Links</h4>" in footer
    for heading in ("Resources", "Legal", "Company", "Links"):
        assert f"<h4>{heading}</h4>" in footer
    for url, label in (
        ("https://www.tiktok.com/@adamtech2024", "TikTok · adamtech2024"),
        ("https://www.youtube.com/@adamtech2024-2", "YouTube · adamtech2024-2"),
        ("https://github.com/Adamtech2024/Quizforge", "GitHub · Quizforge"),
        ("https://github.com/Adamtech2024", "GitHub · Adamtech2024"),
    ):
        assert f'href="{url}"' in footer
        assert label in footer
        assert 'target="_blank" rel="noopener noreferrer"' in footer
    assert "Install app" in landing


def test_pwa_icon_pngs_are_valid():
    from PIL import Image

    for name, size in (
        ("icon-192.png", (192, 192)),
        ("icon-512.png", (512, 512)),
        ("icon-maskable-512.png", (512, 512)),
        ("apple-touch-icon.png", (180, 180)),
    ):
        path = ROOT / "website" / "static" / "icons" / name
        assert path.is_file()
        with Image.open(path) as img:
            assert img.size == size
            assert img.mode in ("RGBA", "RGB")
