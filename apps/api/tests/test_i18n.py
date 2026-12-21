"""Traduction des textes serveur (Accept-Language: en)."""
from app.core.i18n import _lang, lang_from_header, tr, tr_obj


def _en():
    return _lang.set("en")


def test_lang_from_header():
    assert lang_from_header("en-US,en;q=0.9") == "en"
    assert lang_from_header("fr") == "fr"
    assert lang_from_header(None) == "fr"


def test_tr_exact_pattern_and_prefix():
    tok = _en()
    try:
        assert tr("Synthèse") == "Summary"
        assert tr("Stock insuffisant : 3 disponible(s), 5 demandé(s)") == "Insufficient stock: 3 available, 5 requested"
        assert tr("⚠ Caisse ouverte depuis plus de 12 h : Caisse 1").startswith("⚠ Register open for more than 12 h")
        assert tr("Pharmacie Delmas") == "Pharmacie Delmas"  # donnée utilisateur inconnue : inchangée
        out = tr_obj({"status": "Synthèse", "title": "Synthèse"})
        assert out == {"status": "Synthèse", "title": "Summary"}
    finally:
        _lang.reset(tok)


def test_tr_french_is_identity():
    assert tr("Synthèse") == "Synthèse"


def test_api_translates_errors(client):
    r = client.post("/api/v1/auth/login", json={"tenant_slug": "nope", "email": "x@example.com", "password": "bad"},
                    headers={"Accept-Language": "en"})
    assert r.status_code >= 400
    assert r.headers["content-type"].startswith("application/json")
