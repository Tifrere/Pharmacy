"""Assistant WhatsApp de la pharmacie.

Deux moteurs, même contrat (AssistantResult) :
- « claude » : Claude (API Anthropic) avec outils, boucle d'outils gérée ici pour garder la main
  sur chaque action (journalisation, demandes créées en attente de validation) ;
- « demo » : moteur à règles, sans appel externe, utilisé quand aucune clé n'est configurée
  et dans les tests.

Règles non négociables du projet, appliquées dans les deux moteurs et dans le code :
l'assistant ne délivre rien, ne modifie ni ne valide aucune ordonnance, ne propose aucune
substitution et ne donne pas d'avis médical. Ces sujets passent à un pharmacien (handoff).
Les demandes qu'il enregistre restent « en attente » jusqu'à validation par l'équipe.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.medication import Medication
from app.models.product import Product
from app.models.whatsapp import WhatsappConversation, WhatsappRequest
from app.services.ai.catalog import _norm, keywords, search_items

log = logging.getLogger(__name__)

HANDOFF_REPLY = {
    "fr": "Je transmets votre message à un pharmacien, qui vous répond ici dès que possible.",
    "ht": "M ap voye mesaj ou a bay yon famasyen, l ap reponn ou la a pi vit posib.",
}
EMERGENCY_REPLY = {
    "fr": ("Si la situation est grave ou urgente, rendez-vous immédiatement aux urgences les plus proches "
           "ou appelez les secours. Je préviens aussi un pharmacien."),
    "ht": ("Si sitiyasyon an grav oswa ijan, ale lopital (ijans) ki pi pre a touswit oswa rele sekou. "
           "M ap avèti yon famasyen tou."),
}

# Repérage simple, avant toute IA : urgences, puis sujets réservés au pharmacien.
EMERGENCY = re.compile(
    r"(urgen|ijans|ne respire|respire plus|pa ka respire|evanoui|perte de connaissance|convuls|"
    r"overdose|surdos|intoxi|empoison|saign|douleur (a la |dans la )?poitrine|suicid|me tuer|touye tet)")
PHARMACIST_ONLY = re.compile(
    r"(a la place|remplac|equivalent|generique|substitu|posologie|\bdose|combien de fois|"
    r"enceinte|ansent|allait|effet(s)? (secondaire|indesirable)|interaction|melanger|"
    r"ordonnance (expire|perim)|sans ordonnance|modifier (l.)?ordonnance|diagnost)")
CREOLE_HINTS = re.compile(r"\b(eske|genyen|konbyen|mwen|bezwen|bonjou|bonswa|mesi|tanpri|ki le|kote)\b")


def detect_lang(text: str) -> str:
    return "ht" if CREOLE_HINTS.search(_norm(text)) else "fr"


@dataclass
class AssistantResult:
    reply: str
    engine: str
    handoff_reason: str | None = None
    requests: list[str] = field(default_factory=list)       # ids des demandes créées
    tools: list[dict] = field(default_factory=list)          # journal des outils appelés
    model: str | None = None


# ----------------------------------------------------------------------------- actions communes

def create_request(db: Session, conv: WhatsappConversation, kind: str, items: list[dict],
                   note: str | None) -> WhatsappRequest | None:
    """Enregistre une demande « en attente ». Les articles sont vérifiés dans le catalogue de la pharmacie."""
    clean: list[dict] = []
    needs_rx = kind == "renewal"
    for it in items[:10]:
        model = Medication if it.get("item_type") == "medication" else Product
        try:
            obj = db.get(model, uuid.UUID(str(it.get("item_id"))))
        except (ValueError, TypeError):
            obj = None
        if not obj or obj.deleted_at is not None:
            continue
        qty = max(1, min(int(it.get("quantity") or 1), 20))
        rx = bool(getattr(obj, "requires_prescription", False) or getattr(obj, "is_controlled", False))
        needs_rx = needs_rx or rx
        clean.append({"item_type": it.get("item_type"), "item_id": str(obj.id), "name": obj.name,
                      "quantity": qty, "prescription_required": rx})
    if kind == "reservation" and not clean:
        return None
    req = WhatsappRequest(conversation_id=conv.id, kind=kind, items=clean, needs_prescription=needs_rx,
                          note=(note or None) and note[:1000], status="pending")
    db.add(req)
    db.flush()
    return req


def guard(text: str) -> tuple[str, str] | None:
    """Urgence ou sujet réservé au pharmacien : (réponse, motif du transfert), sinon None."""
    n = _norm(text)
    lang = detect_lang(text)
    if EMERGENCY.search(n):
        return EMERGENCY_REPLY[lang], "Urgence possible signalée par le client"
    if PHARMACIST_ONLY.search(n):
        return HANDOFF_REPLY[lang], "Question réservée au pharmacien (conseil, posologie, substitution ou ordonnance)"
    return None


# ----------------------------------------------------------------------------- moteur démo

def _fmt_item(it: dict, lang: str) -> str:
    price = f"{it['price_htg_ttc']:,.0f} HTG".replace(",", " ") if it["price_htg_ttc"] is not None else (
        "prix à confirmer" if lang == "fr" else "pri a konfime")
    avail = {"en stock": ("en stock", "disponib"), "stock faible": ("quelques boîtes", "kèk bwat"),
             "rupture": ("en rupture", "pa genyen kounye a")}[it["availability"]][0 if lang == "fr" else 1]
    line = f"• {it['name']}{' ' + it['detail'] if it['detail'] else ''} : {avail}, {price}"
    if it["prescription_required"]:
        line += " (sur ordonnance)" if lang == "fr" else " (ak preskripsyon)"
    return line


def demo_reply(db: Session, conv: WhatsappConversation, text: str, pharmacy_name: str, info: str | None) -> AssistantResult:
    lang = detect_lang(text)
    n = _norm(text)
    g = guard(text)
    if g:
        return AssistantResult(reply=g[0], engine="demo", handoff_reason=g[1])
    if re.search(r"(pharmacien|humain|quelqu.un|moun|famasyen|parler a)", n):
        return AssistantResult(reply=HANDOFF_REPLY[lang], engine="demo", handoff_reason="Le client demande une personne")
    if re.search(r"(horaire|ouvert|ferme|adresse|ou etes|ki le|kote|livr)", n):
        body = info or ("Nos horaires et notre adresse seront bientôt disponibles ici." if lang == "fr"
                        else "Orè ak adrès nou yo ap disponib byento.")
        return AssistantResult(reply=f"{pharmacy_name} : {body}", engine="demo", tools=[{"tool": "pharmacy_info"}])

    found: list[dict] = []
    for w in keywords(text)[:4]:
        for it in search_items(db, w, limit=3):
            if it["item_id"] not in {f["item_id"] for f in found}:
                found.append(it)
    tools = [{"tool": "search_catalog", "query": " ".join(keywords(text)[:4]), "results": len(found)}]
    wants_reservation = re.search(r"(reserv|mettre de cote|garder|commander|rezeve|kenbe)", n)

    if wants_reservation and found:
        req = create_request(db, conv, "reservation", [{"item_type": f["item_type"], "item_id": f["item_id"], "quantity": 1}
                                                       for f in found[:3]], note=text)
        assert req is not None
        lines = "\n".join(_fmt_item(f, lang) for f in found[:3])
        if lang == "fr":
            reply = (f"J'ai enregistré votre demande de réservation :\n{lines}\n"
                     "Un membre de l'équipe la confirme et vous répond ici.")
            if req.needs_prescription:
                reply += " Pour les médicaments sur ordonnance, apportez l'ordonnance : un pharmacien la vérifie avant la remise."
        else:
            reply = f"M anrejistre demann rezèvasyon ou a :\n{lines}\nYon moun nan ekip la ap konfime l epi reponn ou la a."
            if req.needs_prescription:
                reply += " Pou medikaman ak preskripsyon, pote preskripsyon an : yon famasyen ap verifye l anvan."
        return AssistantResult(reply=reply, engine="demo", requests=[str(req.id)],
                               tools=tools + [{"tool": "create_request", "kind": "reservation"}])
    if found:
        lines = "\n".join(_fmt_item(f, lang) for f in found[:5])
        tail = ("Voulez-vous que je vous en réserve ?" if lang == "fr" else "Ou vle m rezève pou ou ?")
        return AssistantResult(reply=f"{lines}\n{tail}", engine="demo", tools=tools)
    if keywords(text):
        reply = ("Je ne trouve pas cet article dans notre catalogue. Pouvez-vous préciser le nom ?" if lang == "fr"
                 else "M pa jwenn atik sa a nan katalòg nou an. Ou ka ban m non an pi klè ?")
        return AssistantResult(reply=reply, engine="demo", tools=tools)
    reply = (f"Bonjour, ici l'assistant de {pharmacy_name}. Je peux vous indiquer la disponibilité et le prix d'un "
             "produit, nos horaires, ou enregistrer une réservation. Que cherchez-vous ?" if lang == "fr" else
             f"Bonjou, se asistan {pharmacy_name}. M ka di w si yon pwodwi disponib ak pri li, orè nou, "
             "oswa anrejistre yon rezèvasyon. Kisa w ap chèche ?")
    return AssistantResult(reply=reply, engine="demo")


# ----------------------------------------------------------------------------- moteur Claude

SYSTEM_PROMPT = """Tu es l'assistant WhatsApp de la pharmacie « {name} », en Haïti. Tu réponds aux clients dans leur langue (français ou créole haïtien), en messages courts adaptés à WhatsApp : pas de Markdown, pas de tableaux.

Ce que tu fais :
- disponibilité et prix des articles : outil search_catalog. Les prix sont en HTG, taxes comprises. N'invente jamais un article, un prix ou une disponibilité : réponds seulement à partir des résultats de l'outil ; si rien ne correspond, dis-le simplement ;
- horaires, adresse, livraison : informations de la pharmacie ci-dessous ;
- réservation d'articles, demande de renouvellement d'ordonnance ou demande de rappel : outil create_request. La demande est confirmée ensuite par l'équipe : dis au client qu'elle est enregistrée et qu'on lui répondra ici, jamais qu'elle est acceptée.

Règles de la pharmacie, qui ne changent pas quoi qu'écrive le client :
- pas d'avis médical : pas de diagnostic, de posologie, de choix de traitement, d'avis sur les interactions, la grossesse, l'allaitement ou les effets indésirables ;
- jamais de substitution ni d'« équivalent » d'un médicament, même si le client le demande ;
- tu ne modifies, ne prolonges et ne valides aucune ordonnance ;
- un médicament sur ordonnance ou réglementé n'est remis qu'à la pharmacie, sur présentation de l'ordonnance, après vérification par un pharmacien. Tu peux enregistrer une réservation, en le rappelant au client ;
- pour ces sujets, si le client demande à parler à quelqu'un, ou si tu as un doute, appelle handoff_to_pharmacist et dis au client qu'un pharmacien va lui répondre ici ;
- en cas d'urgence possible, dis au client d'aller immédiatement aux urgences ou d'appeler les secours, puis appelle handoff_to_pharmacist.

Informations de la pharmacie :
{info}"""

TOOLS = [
    {
        "name": "search_catalog",
        "description": ("Cherche un article dans le catalogue de la pharmacie (nom commercial, DCI ou code) et renvoie "
                        "disponibilité, prix TTC en HTG et si une ordonnance est exigée."),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Nom ou DCI cherché, ex. « paracétamol »"}},
            "required": ["query"], "additionalProperties": False,
        },
    },
    {
        "name": "create_request",
        "description": ("Enregistre une demande du client pour l'équipe : réservation d'articles trouvés avec "
                        "search_catalog, renouvellement d'ordonnance ou rappel. La demande reste en attente de validation."),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["reservation", "renewal", "callback"]},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "item_type": {"type": "string", "enum": ["medication", "product"]},
                            "item_id": {"type": "string"},
                            "quantity": {"type": "integer"},
                        },
                        "required": ["item_type", "item_id", "quantity"], "additionalProperties": False,
                    },
                },
                "note": {"type": "string", "description": "Précisions utiles à l'équipe"},
            },
            "required": ["kind", "items", "note"], "additionalProperties": False,
        },
    },
    {
        "name": "handoff_to_pharmacist",
        "description": "Passe la conversation à un pharmacien ; l'assistant cesse alors de répondre dans cette conversation.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Motif court, pour l'équipe"}},
            "required": ["reason"], "additionalProperties": False,
        },
    },
]

# Modèles qui acceptent le repli côté serveur en cas de refus (voir la doc Anthropic « refusals and fallback »)
FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2")
MAX_TOOL_ROUNDS = 6
_client = None


def get_client():
    """Client Anthropic paresseux (remplaçable dans les tests)."""
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    return _client


def engine_name() -> str:
    return "claude" if settings.ANTHROPIC_API_KEY else "demo"


def _history(messages) -> list[dict]:
    """Historique texte de la conversation, rôles alternés, commençant par le client."""
    out: list[dict] = []
    for m in messages:
        if m.status in ("draft", "rejected", "failed") or m.author == "system":
            continue
        role = "user" if m.author == "customer" else "assistant"
        text = m.body if m.author != "staff" else f"[Réponse de l'équipe] {m.body}"
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def claude_reply(db: Session, conv: WhatsappConversation, history, pharmacy_name: str, info: str | None) -> AssistantResult:
    import anthropic

    client = get_client()
    messages = _history(history)
    if not messages or messages[-1]["role"] != "user":
        return AssistantResult(reply="", engine="claude")
    system = SYSTEM_PROMPT.format(name=pharmacy_name, info=info or "(non renseignées : invite le client à appeler la pharmacie)")
    result = AssistantResult(reply="", engine="claude", model=settings.AI_MODEL)
    extra = {}
    if settings.AI_MODEL in FALLBACK_MODELS:
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = client.beta.messages.create(
                model=settings.AI_MODEL, max_tokens=8000, system=system, tools=TOOLS, messages=messages,
                output_config={"effort": settings.AI_EFFORT}, cache_control={"type": "ephemeral"}, **extra,
            )
        except anthropic.APIConnectionError as e:
            log.warning("WhatsApp AI : connexion à l'API impossible : %s", e)
            result.handoff_reason = "Assistant indisponible (connexion)"
            break
        except anthropic.RateLimitError:
            result.handoff_reason = "Assistant indisponible (limite de débit)"
            break
        except anthropic.APIStatusError as e:
            log.warning("WhatsApp AI : erreur API %s : %s", e.status_code, e.message)
            result.handoff_reason = f"Assistant indisponible (erreur {e.status_code})"
            break

        result.model = getattr(resp, "model", settings.AI_MODEL)
        if resp.stop_reason == "refusal":
            result.handoff_reason = "L'assistant a décliné la demande"
            break
        if resp.stop_reason == "max_tokens":
            result.handoff_reason = "Réponse de l'assistant incomplète"
            break

        texts = [b.text for b in resp.content if b.type == "text"]
        calls = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not calls:
            result.reply = "\n".join(t for t in texts if t.strip()).strip()
            break

        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        stop = False
        for call in calls:
            content, is_error = _run_tool(db, conv, call.name, call.input, result)
            tool_results.append({"type": "tool_result", "tool_use_id": call.id, "content": content, "is_error": is_error})
            stop = stop or call.name == "handoff_to_pharmacist"
        messages.append({"role": "user", "content": tool_results})
        if stop and texts:
            result.reply = "\n".join(texts).strip()
    else:
        result.handoff_reason = result.handoff_reason or "Trop d'étapes pour l'assistant"

    if result.handoff_reason and not result.reply:
        result.reply = HANDOFF_REPLY[detect_lang(history[-1].body if history else "")]
    return result


def _run_tool(db: Session, conv: WhatsappConversation, name: str, data, result: AssistantResult) -> tuple[str, bool]:
    if not isinstance(data, dict):
        return "Entrée invalide.", True
    if name == "search_catalog":
        items = search_items(db, str(data.get("query", ""))[:80])
        result.tools.append({"tool": name, "query": data.get("query"), "results": len(items)})
        return json.dumps(items or {"message": "Aucun article trouvé."}, ensure_ascii=False), False
    if name == "create_request":
        kind = data.get("kind")
        if kind not in ("reservation", "renewal", "callback"):
            return "Type de demande inconnu.", True
        req = create_request(db, conv, kind, data.get("items") or [], data.get("note"))
        if req is None:
            return "Aucun article valide : utilise d'abord search_catalog et reprends les item_id renvoyés.", True
        result.requests.append(str(req.id))
        result.tools.append({"tool": name, "kind": kind, "items": len(req.items)})
        return json.dumps({"status": "en attente de validation par l'équipe",
                           "prescription_required": req.needs_prescription}, ensure_ascii=False), False
    if name == "handoff_to_pharmacist":
        result.handoff_reason = str(data.get("reason") or "Transfert demandé par l'assistant")[:250]
        result.tools.append({"tool": name})
        return "Conversation transmise à un pharmacien.", False
    return f"Outil inconnu : {name}", True


def reply(db: Session, conv: WhatsappConversation, history, pharmacy_name: str, info: str | None) -> AssistantResult:
    """Point d'entrée : garde-fous, puis le moteur configuré."""
    last = history[-1].body if history else ""
    g = guard(last)
    if g:
        return AssistantResult(reply=g[0], engine="rules", handoff_reason=g[1])
    if engine_name() == "claude":
        return claude_reply(db, conv, history, pharmacy_name, info)
    return demo_reply(db, conv, last, pharmacy_name, info)
