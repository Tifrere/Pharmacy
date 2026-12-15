"""Pharmacy AI : copilote de gestion pour l'équipe (questions sur les ventes, le stock, les achats).

Outils en lecture seule : le copilote explique et suggère, il n'exécute aucune action.
Il n'autorise aucune délivrance, ne modifie aucune ordonnance et ne recommande aucune
substitution thérapeutique : ces décisions restent au pharmacien.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import settings
from app.services import dashboard_service
from app.services.ai import insights
from app.services.ai.catalog import _norm, search_items
from app.services.ai.whatsapp_assistant import FALLBACK_MODELS, get_client

log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 8

SYSTEM_PROMPT = """Tu es Pharmacy AI, le copilote de gestion de l'équipe de la pharmacie « {name} » (Haïti). Tu aides à piloter les ventes, le stock, les péremptions, les achats et les contrôles. Réponds dans la langue de la question (français ou créole haïtien), de façon concise et concrète : quelques phrases ou une courte liste, chiffres à l'appui. Montants en HTG.

Utilise les outils pour tout chiffre : n'invente aucune donnée. Si un outil ne renvoie rien, dis-le. Indique quand une estimation repose sur peu de données.

Tes réponses sont des suggestions : tu n'exécutes aucune action (commande, prix, stock), l'équipe décide et agit dans l'application. Tu n'autorises jamais la délivrance d'un médicament réglementé, tu ne modifies aucune ordonnance et tu ne recommandes aucune substitution thérapeutique : ces décisions relèvent du pharmacien. Pour une question clinique, rappelle-le simplement et renvoie aux références professionnelles."""

TOOLS = [
    {"name": "get_overview", "description": "Indicateurs du jour et des 30 derniers jours : chiffre d'affaires, marge, valeur du stock, ruptures, alertes.",
     "strict": True, "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "get_reorder_suggestions", "description": "Articles à recommander : demande moyenne, stock, couverture en jours, délai fournisseur, quantité suggérée.",
     "strict": True, "input_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}, "required": ["limit"], "additionalProperties": False}},
    {"name": "get_expiry_risks", "description": "Lots qui risquent de périmer avant d'être vendus (quantité et valeur à risque).",
     "strict": True, "input_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}, "required": ["limit"], "additionalProperties": False}},
    {"name": "get_anomalies", "description": "Anomalies détectées : pics de sorties de réglementés, écarts de caisse, annulations, prix sous le coût.",
     "strict": True, "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "search_catalog", "description": "Cherche un article : disponibilité, prix TTC, ordonnance exigée.",
     "strict": True, "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"], "additionalProperties": False}},
]


@dataclass
class CopilotResult:
    reply: str
    engine: str
    tools: list[str] = field(default_factory=list)
    model: str | None = None


def _overview(db: Session, tenant_id) -> dict:
    o = dashboard_service.build_overview(db, tenant_id, days=30)
    return {"kpis": o["kpis"], "alerts": [{"key": a["key"], "count": a["count"]} for a in o["alerts"]]}


def _tool(db: Session, tenant_id, name: str, data: dict) -> str:
    limit = max(1, min(int(data.get("limit") or 10), 30)) if isinstance(data, dict) else 10
    if name == "get_overview":
        return json.dumps(_overview(db, tenant_id), ensure_ascii=False, default=str)
    if name == "get_reorder_suggestions":
        return json.dumps(insights.reorder_suggestions(db)[:limit], ensure_ascii=False, default=str)
    if name == "get_expiry_risks":
        return json.dumps(insights.expiry_risks(db)[:limit], ensure_ascii=False, default=str)
    if name == "get_anomalies":
        return json.dumps(insights.anomalies(db), ensure_ascii=False, default=str)
    if name == "search_catalog":
        return json.dumps(search_items(db, str(data.get("query", ""))[:80]), ensure_ascii=False)
    raise ValueError(f"Outil inconnu : {name}")


def _fmt_htg(v) -> str:
    return f"{v:,.0f} HTG".replace(",", " ") if v is not None else "—"


def demo_answer(db: Session, tenant_id, question: str) -> CopilotResult:
    n = _norm(question)
    if re.search(r"(substitu|remplac|a la place|equivalent|posologie|dose|interaction|ordonnance)", n):
        return CopilotResult(engine="demo", reply=(
            "Je ne fais pas de recommandation clinique (substitution, posologie, ordonnance) : la décision revient au "
            "pharmacien, avec les références professionnelles. Je peux en revanche vous donner les chiffres de stock et de vente."))
    if re.search(r"(command|reappro|rupture|manque|achat|stock)", n):
        rows = insights.reorder_suggestions(db)[:8]
        if not rows:
            return CopilotResult(engine="demo", reply="Aucun réapprovisionnement urgent d'après les ventes des 8 dernières semaines.", tools=["get_reorder_suggestions"])
        lines = [f"• {r['name']} : {r['suggested_qty']} à commander ({r['reason']})" for r in rows]
        total = sum(r["est_cost"] or 0 for r in rows)
        return CopilotResult(engine="demo", tools=["get_reorder_suggestions"], reply=(
            "À commander en priorité :\n" + "\n".join(lines) + f"\nCoût estimé : {_fmt_htg(total)}. "
            "Vous pouvez créer des bons de commande brouillons depuis l'onglet Réapprovisionnement."))
    if re.search(r"(perim|expir|peremption)", n):
        rows = insights.expiry_risks(db)[:8]
        if not rows:
            return CopilotResult(engine="demo", reply="Aucun lot à risque de péremption dans les 6 prochains mois.", tools=["get_expiry_risks"])
        lines = [f"• {r['name']} lot {r['lot_number']} ({r['expiry_date']}) : {r['at_risk_qty']:g} à risque, {_fmt_htg(r['at_risk_value'])}" for r in rows]
        return CopilotResult(engine="demo", tools=["get_expiry_risks"], reply="Lots à risque :\n" + "\n".join(lines))
    if re.search(r"(anomal|fraude|ecart|caisse|annul|suspect)", n):
        found = [a for a in insights.anomalies(db) if a["items"]]
        if not found:
            return CopilotResult(engine="demo", reply="Aucune anomalie détectée sur la période.", tools=["get_anomalies"])
        lines = [f"• {a['title']} : " + "; ".join(i["label"] for i in a["items"][:3]) for a in found]
        return CopilotResult(engine="demo", tools=["get_anomalies"], reply="Points à vérifier :\n" + "\n".join(lines))
    k = _overview(db, tenant_id)["kpis"]
    return CopilotResult(engine="demo", tools=["get_overview"], reply=(
        f"Aujourd'hui : {_fmt_htg(k.get('sales_today'))} de ventes. Valeur du stock : {_fmt_htg(k.get('stock_value'))}, "
        f"{k.get('stockouts', 0)} article(s) en rupture. Demandez-moi : « que dois-je commander ? », "
        "« quels lots risquent de périmer ? » ou « y a-t-il des anomalies ? »."))


def answer(db: Session, tenant_id, pharmacy_name: str, messages: list[dict]) -> CopilotResult:
    question = messages[-1]["content"] if messages else ""
    if not settings.ANTHROPIC_API_KEY:
        return demo_answer(db, tenant_id, question)

    import anthropic

    client = get_client()
    convo = [{"role": m["role"], "content": m["content"]} for m in messages[-20:]]
    while convo and convo[0]["role"] != "user":
        convo.pop(0)
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if settings.AI_MODEL in FALLBACK_MODELS else {}
    result = CopilotResult(reply="", engine="claude", model=settings.AI_MODEL)
    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = client.beta.messages.create(
                model=settings.AI_MODEL, max_tokens=16000, system=SYSTEM_PROMPT.format(name=pharmacy_name),
                tools=TOOLS, messages=convo, output_config={"effort": "medium"},
                cache_control={"type": "ephemeral"}, **extra)
        except anthropic.APIConnectionError:
            result.reply = "Le copilote est momentanément injoignable. Réessayez dans un instant."
            return result
        except anthropic.RateLimitError:
            result.reply = "Trop de demandes en même temps : réessayez dans une minute."
            return result
        except anthropic.APIStatusError as e:
            log.warning("Copilote : erreur API %s : %s", e.status_code, e.message)
            result.reply = f"Le copilote a rencontré une erreur (HTTP {e.status_code})."
            return result
        result.model = getattr(resp, "model", settings.AI_MODEL)
        if resp.stop_reason == "refusal":
            result.reply = "Je ne peux pas répondre à cette demande."
            return result
        texts = [b.text for b in resp.content if b.type == "text"]
        calls = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not calls:
            result.reply = "\n".join(t for t in texts if t.strip()).strip() or "Je n'ai pas de réponse."
            if resp.stop_reason == "max_tokens":
                result.reply += "\n(Réponse tronquée.)"
            return result
        convo.append({"role": "assistant", "content": resp.content})
        res = []
        for c in calls:
            try:
                content, err = _tool(db, tenant_id, c.name, c.input if isinstance(c.input, dict) else {}), False
            except (ValueError, TypeError) as e:
                content, err = str(e), True
            result.tools.append(c.name)
            res.append({"type": "tool_result", "tool_use_id": c.id, "content": content, "is_error": err})
        convo.append({"role": "user", "content": res})
    result.reply = "La question demande trop d'étapes : pouvez-vous la préciser ?"
    return result
