
from fastapi.testclient import TestClient

from scanner.council import _parse_opencode_ndjson, is_opencode_free_model, parse_model_spec
from scanner.fetch_sites import extract_funding_mentions
from scanner.server import app
from scanner.sessions import create_session, list_sessions, load_session, record_session_source
from scanner.sources.producthunt import parse_leaderboard_html


def test_model_spec_and_free_detection():
    assert parse_model_spec("opencode:opencode/big-pickle") == ("opencode", "opencode/big-pickle")
    assert parse_model_spec("nvidia:nvidia/nemotron-3.5-lightning-30b-a3b") == (
        "nvidia",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
    )
    assert parse_model_spec("openrouter/google/gemma-4-31b-it:free") == (
        "opencode",
        "openrouter/google/gemma-4-31b-it:free",
    )
    assert is_opencode_free_model("openrouter/google/gemma-4-31b-it:free") is True
    assert is_opencode_free_model("opencode/big-pickle") is True
    assert is_opencode_free_model("opencode/deepseek-v4.1-flash-free") is True
    assert is_opencode_free_model("anthropic/claude-opus-4") is False


def test_extract_funding_mentions():
    text = "Acme raised $25M in Seed funding backed by Sequoia Capital and Index Ventures."
    mentions = extract_funding_mentions(text)
    assert mentions
    assert any("raised $25M" in m.lower() or "backed by" in m.lower() for m in mentions)


def test_dossier_includes_all_pages_and_cross_sources(tmp_path, monkeypatch):
    import scanner.llm_analyzer as la
    from scanner.storage import write_text

    monkeypatch.setattr(la, "ARTICLE_TEXT_DIR", tmp_path)
    monkeypatch.setattr(
        la,
        "load_sites",
        lambda: {"acme.io": {"status": "ok", "pricing": {}, "site_funding_mentions": ["Backed by Sequoia"]}},
    )
    write_text(tmp_path / "site__acme.io__home.txt", "Welcome to Acme.")
    write_text(tmp_path / "site__acme.io__about.txt", "Founded in 2026 by Alice and Bob.")
    write_text(tmp_path / "site__acme.io__team.txt", "Team of 12 engineers.")
    ctx = la.assemble_company_context(
        {
            "slug": "acme-seed",
            "source": "thesaasnews",
            "company": "Acme",
            "domain": "acme.io",
            "website": "https://acme.io",
            "round_field": "Seed",
            "raised_raw": "$20M",
            "usd_equivalent": 20_000_000.0,
            "lead_investor": "Sequoia",
            "additional_investors": "Khosla",
            "also_in_sources": ["yc", "startups_gallery"],
        }
    )
    assert "Welcome to Acme." in ctx
    assert "Founded in 2026 by Alice and Bob." in ctx
    assert "Team of 12 engineers." in ctx
    assert "Backed by Sequoia" in ctx
    assert "yc, startups_gallery" in ctx


def test_parse_opencode_ndjson():
    stdout = "\n".join([
        '{"type":"step_start","sessionID":"ses_abc"}',
        '{"type":"text","sessionID":"ses_abc","part":{"text":"Hello "}}',
        '{"type":"text","sessionID":"ses_abc","part":{"text":"world"}}',
        '{"type":"step_finish","sessionID":"ses_abc","part":{"cost":0.01,"tokens":{"input":100,"output":20,"reasoning":5}}}',
    ])
    text, tokens, cost, sid = _parse_opencode_ndjson(stdout)
    assert text == "Hello world"
    assert tokens == {"input": 100, "output": 20, "reasoning": 5}
    assert cost == 0.01
    assert sid == "ses_abc"


def test_parse_producthunt_snapshot():
    html = """
    <section>
      <a href="/products/acme">Acme</a>
      <span>Best tool</span>
      <span>AI</span>
      <span>•</span>
      <span>SaaS</span>
      <span>42</span>
      <span>712</span>
    </section>
    <section>
      <a href="/products/small">Small</a>
      <span>Tiny launch</span>
      <span>10</span>
      <span>499</span>
    </section>
    """
    rows = parse_leaderboard_html(html, year=2026, min_votes=500)
    assert len(rows) == 1
    assert rows[0]["name"] == "Acme"
    assert rows[0]["votesCount"] == 712
    assert rows[0]["commentsCount"] == 42


def test_sessions_segregation(tmp_path, monkeypatch):
    import scanner.sessions as sess

    monkeypatch.setattr(sess, "SESSIONS", tmp_path)
    monkeypatch.setattr(sess, "session_dir", lambda sid: tmp_path / sid)
    monkeypatch.setattr(sess, "session_source_dir", lambda sid, src: tmp_path / sid / src)

    meta = create_session("test", session_id="s1", sources=["yc"])
    assert meta["session_id"] == "s1"
    record_session_source("s1", "yc", {"count": 42})
    loaded = load_session("s1")
    assert loaded is not None
    assert loaded["per_source"]["yc"]["summary"]["count"] == 42
    assert len(list_sessions()) == 1


def test_server_endpoints():
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    assert "totals" in ov.json()

    sources = client.get("/api/sources")
    assert sources.status_code == 200
    assert {s["source"] for s in sources.json()} == {
        "thesaasnews",
        "techcrunch",
        "startups_gallery",
        "yc",
        "producthunt",
    }

    companies = client.get("/api/companies?source=producthunt&limit=5")
    assert companies.status_code == 200
    assert "items" in companies.json()

    bad = client.get("/api/companies/../../etc/passwd")
    assert bad.status_code in (400, 404)

    empty_council = client.post("/api/council/run", json={"source": "producthunt", "models": []})
    assert empty_council.status_code == 400
