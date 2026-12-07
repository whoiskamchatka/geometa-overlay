import pytest
"""Adapters are tested on synthetic pages only — no third-party content in the repository."""
import json
from types import SimpleNamespace as NS

from geometa_overlay.sources import geometas, plonkit
from geometa_overlay.sources.fetch import USER_AGENT, PoliteFetcher


def test_plonkit_parse_guide():
    data = {"success": True, "data": {
        "public": {"title": "Czechia", "code": "CZ", "cat": ["Europe"], "updatedAt": "2026-01-01", "steps": [
            {"kind": "tip", "title": "Identifying Czechia", "items": [
                {"kind": "centeredImage", "id": "img0", "imageUrl": "/images/x/summary.png"},
                {"kind": "tip", "id": "a1", "data": {"image": {"imageUrl": "/images/x/a.png"}, "text": ["Line one", "Line two"]}},
            ]},
            {"kind": "tip", "title": "Regional and region-specific clues", "items": [
                {"kind": "tip", "id": "b2", "data": {"text": ["Regional clue"]}},
            ]},
            {"kind": "map", "title": "Maps and resources", "text": "..."},
        ]},
        "communityDocs": ["[Doc](https://example.org) by someone\n"],
    }}
    guide, recs = plonkit.parse_guide("czechia", data, "2026-12-06T00:00:00+00:00")
    assert guide["country"] == "Czech Republic" and guide["items"] == 2
    assert guide["community_docs"] == ["[Doc](https://example.org) by someone"]
    assert [r["level"] for r in recs] == ["country", "regional"]
    assert recs[0]["text"] == "Line one\nLine two"
    assert recs[0]["image_url"] == "https://www.plonkit.net/images/x/a.png"
    assert recs[0]["license"] == "CC BY-NC-SA 4.0" and recs[0]["id"] == "plonkit:czechia:a1"


def test_plonkit_country_names():
    assert plonkit.our_country("United States") == "United States of America (USA)"
    assert plonkit.our_country("Alaska") == "United States of America (USA)"
    assert plonkit.our_country("Réunion") == "Réunion"
    assert plonkit.our_country("Israel & West Bank") == "Israel"
    assert plonkit.our_country("Vanuatu") is None


def test_plonkit_preloaded():
    html = '<html><script id="__PRELOADED_DATA__" type="application/json">{"success": true}</script></html>'
    assert plonkit.preloaded(html) == {"success": True}
    assert plonkit.preloaded("<html></html>") is None


def test_geometas_parse_country():
    html = """<main><div class="md:grid">
      <a href="/metas/detail/abc-1/"><img src="https://cdn.example/abc-1.jpg"></a>
      <a href="/metas/detail/abc-1/">Bollards here are white with a red reflector.</a>
      <span>Bollards</span></div></main>"""
    metas = geometas.parse_country(html)
    assert metas == [{"id": "abc-1", "text": "Bollards here are white with a red reflector.",
                      "categories": ["Bollards"], "image_url": "https://cdn.example/abc-1.jpg"}]


def test_geometas_legacy_paths(tmp_path):
    assert geometas.metas_path(tmp_path) == tmp_path / "sources" / "geometas" / "metas.json"
    (tmp_path / "metas.json").write_text("[]")
    assert geometas.metas_path(tmp_path) == tmp_path / "metas.json"


class FakeSession:
    def __init__(self, robots: str, status: int = 200):
        self.headers = {}
        self.robots = robots
        self.status = status

    def get(self, url, headers=None, timeout=None):
        return NS(status_code=self.status, text=self.robots, headers={}, content=b"")


def test_robots_double_star_group_is_allowed(tmp_path):
    """Plonk It style: Allow / for * at the top, Disallow / for * at the end."""
    robots = "User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /\n"
    f = PoliteFetcher(tmp_path, session=FakeSession(robots))
    assert f.allowed("https://example.org/poland")


def test_robots_disallow(tmp_path):
    f = PoliteFetcher(tmp_path, session=FakeSession("User-agent: *\nDisallow: /private/\n"))
    assert f.allowed("https://example.org/public")
    assert not f.allowed("https://example.org/private/x")
    assert "geometa-overlay" in USER_AGENT


@pytest.mark.parametrize("status,allowed", [(404, True), (403, True), (401, True), (410, True),
                                            (429, False), (500, False), (503, False)])
def test_robots_status_codes_follow_rfc9309(tmp_path, status, allowed):
    """4xx = no robots.txt (e.g. a storage bucket answering 403); 429 / 5xx = assume disallowed."""
    f = PoliteFetcher(tmp_path, session=FakeSession("<Error>AccessDenied</Error>", status))
    assert f.allowed("https://bucket.example.org/img/1.jpg") is allowed


def test_robots_unreachable_means_disallowed(tmp_path):
    import requests

    class Down(FakeSession):
        def get(self, url, headers=None, timeout=None):
            raise requests.ConnectionError("down")

    assert not PoliteFetcher(tmp_path, session=Down("")).allowed("https://example.org/x")


def test_geometas_reuses_images_from_the_old_folder(tmp_path, monkeypatch):
    """Images already in data/img are copied, not downloaded again."""
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "abc.jpg").write_bytes(b"jpeg")
    downloads = []
    monkeypatch.setattr(geometas, "list_countries", lambda fetch: [("poland", "Poland", "Europe")])
    monkeypatch.setattr(geometas.PoliteFetcher, "get_text", lambda self, url: "<html></html>")
    monkeypatch.setattr(geometas, "parse_country", lambda html: [
        {"id": "abc", "text": "t", "categories": ["Bollards"], "image_url": "https://img/abc.jpg"},
        {"id": "new", "text": "t", "categories": ["Bollards"], "image_url": "https://img/new.jpg"}])
    monkeypatch.setattr(geometas.PoliteFetcher, "download", lambda self, url, dest: downloads.append(url) or True)
    geometas.scrape(tmp_path, images=True, delay=0)
    assert (tmp_path / "sources" / "geometas" / "img" / "abc.jpg").read_bytes() == b"jpeg"
    assert downloads == ["https://img/new.jpg"]
