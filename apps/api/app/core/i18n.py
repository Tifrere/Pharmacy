"""Langue des réponses : français (textes du code) ou anglais.

Les textes restent écrits en français dans le code. Quand le client demande l'anglais (en-tête
Accept-Language: en), le middleware traduit les chaînes des réponses JSON avec le dictionnaire
app/i18n/en.py (clé = texte français). Les textes composés (« Budget dépassé : {0} ({1} %) ») sont
reconnus par motif, ce qui traduit aussi les alertes déjà enregistrées en base. Les rapports
(PDF, Excel, CSV) passent par tr_obj() avant le rendu.
"""
from __future__ import annotations

import json
import re
from contextvars import ContextVar
from functools import lru_cache

_lang: ContextVar[str] = ContextVar("nx_lang", default="fr")


def get_lang() -> str:
    return _lang.get()


def set_lang(lang: str | None):
    return _lang.set("en" if (lang or "").lower().startswith("en") else "fr")


def lang_from_header(value: str | None) -> str:
    first = (value or "").split(",")[0].strip().lower()
    return "en" if first.startswith("en") else "fr"


@lru_cache(maxsize=1)
def _tables():
    from app.i18n.en import EN
    exact: dict[str, str] = {}
    patterns: dict[str, list[tuple[re.Pattern, str]]] = {}
    for fr, en in EN.items():
        if "{0}" not in fr:
            exact[fr] = en
            continue
        lit = re.sub(r"\{\d+\}", "", fr)
        if len(re.sub(r"[^A-Za-zÀ-ÿ]", "", lit)) < 4:
            continue  # motif trop générique
        rx = "^" + re.sub(r"\\\{(\d+)\\\}", lambda m: f"(?P<a{m.group(1)}>.*?)", re.escape(fr)) + "$"
        try:
            pat = re.compile(rx, re.S)
        except re.error:
            continue
        key = fr[:3] if not fr.startswith("{") else ""
        patterns.setdefault(key, []).append((pat, en, len(lit)))
    # motif le plus précis (le plus de texte fixe) d'abord
    for lst in patterns.values():
        lst.sort(key=lambda x: -x[2])
    return exact, patterns


def _fill(en: str, m: re.Match) -> str:
    def rep(x):
        g = m.groupdict().get(f"a{x.group(1)}")
        return tr(g) if g is not None else x.group(0)
    return re.sub(r"\{(\d+)\}", rep, en)


def tr(s: str) -> str:
    """Traduit un texte français en anglais (si la langue est l'anglais), sinon le renvoie tel quel."""
    if not s or not isinstance(s, str) or _lang.get() != "en":
        return s
    exact, patterns = _tables()
    hit = exact.get(s)
    if hit is not None:
        return hit
    if not re.search(r"[A-Za-zÀ-ÿ]{2}", s) or len(s) > 2000:
        return s
    # texte précédé d'un symbole (« ⚠ Budget dépassé », « → Vérifier… »)
    m = re.match(r"^([^\wÀ-ÿ]{1,3}\s*)(.+)$", s, re.S)
    if m:
        inner = tr(m.group(2))
        if inner != m.group(2):
            return m.group(1) + inner
    for pat, en, _ in patterns.get(s[:3], []) + patterns.get("", []):
        mm = pat.match(s)
        if mm:
            return _fill(en, mm)
    # « Titre connu : détail » (titres d'alertes composés)
    m = re.match(r"^(.+?) : (.+)$", s, re.S)
    if m and m.group(1) in exact:
        return f"{exact[m.group(1)]}: {tr(m.group(2))}"
    # morceaux séparés (« Journée du 21/12/2026 - toutes les pharmacies », « Marketing · sans sous-catégorie »)
    for sep in (" - ", " · "):
        if sep in s:
            parts = s.split(sep)
            out = [tr(x) for x in parts]
            if out != parts:
                return sep.join(out)
    m = re.match(r"^(\d+) cas$", s)
    if m:
        return f"{m.group(1)} case(s)"
    return s


SKIP_KEYS = {"id", "code", "status", "number", "email", "token", "access_token", "refresh_token", "url", "link",
             "filename", "content_type", "sync_id", "slug", "barcode", "lot_number", "reference", "currency"}


def tr_obj(obj, key: str | None = None, skip: set[str] | frozenset[str] = SKIP_KEYS):
    """Traduit récursivement les chaînes d'un objet JSON, sauf sous les clés `skip` (codes, numéros…)."""
    if isinstance(obj, str):
        return obj if key in skip else tr(obj)
    if isinstance(obj, list):
        return [tr_obj(v, key, skip) for v in obj]
    if isinstance(obj, dict):
        return {k: tr_obj(v, k, skip) for k, v in obj.items()}
    return obj


class LanguageMiddleware:
    """Pose la langue de la requête et traduit les réponses JSON quand l'anglais est demandé."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        lang = lang_from_header(headers.get(b"accept-language", b"").decode("latin-1"))
        token = _lang.set(lang)
        try:
            if lang != "en":
                return await self.app(scope, receive, send)
            start: dict = {}
            chunks: list[bytes] = []
            is_json = False

            async def _send(msg):
                nonlocal start, is_json
                if msg["type"] == "http.response.start":
                    hdrs = dict(msg.get("headers") or [])
                    is_json = hdrs.get(b"content-type", b"").startswith(b"application/json")
                    if not is_json:
                        return await send(msg)
                    start = msg
                    return
                if msg["type"] == "http.response.body" and is_json:
                    chunks.append(msg.get("body", b""))
                    if msg.get("more_body"):
                        return
                    body = b"".join(chunks)
                    try:
                        body = json.dumps(tr_obj(json.loads(body)), ensure_ascii=False).encode("utf-8")
                    except (ValueError, RecursionError):
                        pass
                    hdrs = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                    hdrs.append((b"content-length", str(len(body)).encode()))
                    await send({**start, "headers": hdrs})
                    return await send({"type": "http.response.body", "body": body})
                return await send(msg)

            return await self.app(scope, receive, _send)
        finally:
            _lang.reset(token)
