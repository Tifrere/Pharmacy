"""Moteur de rapports générique.

Un rapport = une ReportDefinition (métadonnées + paramètres + fonction de calcul).
La fonction de calcul renvoie un ReportResult neutre (indicateurs, sections tabulaires,
notes, signatures) ; les renderers le transforment en PDF, Excel, CSV ou JSON.
Ajouter un rapport = écrire sa fonction de calcul et l'enregistrer dans le catalogue.
"""
from __future__ import annotations

import time as _time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.models.report import ReportExecution
from app.services.pricing_service import local_today

CATEGORIES = {
    "operational": "Opérationnels",
    "management": "Gestion",
    "strategic": "Stratégiques",
    "expenses": "Dépenses & charges",
    "compliance": "Conformité & audit",
}
FORMATS = {
    "pdf": ("application/pdf", "pdf"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "json": ("application/json", "json"),
}


class ReportError(ValueError):
    """Paramètre invalide ou donnée introuvable : message affichable tel quel."""


# ---------------------------------------------------------------- structures

@dataclass
class Column:
    key: str
    label: str
    kind: str = "text"  # text|int|qty|money|pct|date|datetime
    align: str | None = None


@dataclass
class Section:
    title: str
    columns: list[Column]
    rows: list[dict]
    note: str | None = None
    totals: dict | None = None
    in_pdf: bool = True   # une section très longue peut rester hors du PDF (Excel/CSV seulement)
    primary: bool = False  # section exportée en CSV


@dataclass
class Kpi:
    label: str
    value: Any
    kind: str = "money"
    hint: str | None = None
    tone: str | None = None  # ok|warn|bad


@dataclass
class ReportResult:
    title: str
    subtitle: str
    kpis: list[Kpi] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    signatures: list[str] = field(default_factory=list)
    landscape: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Param:
    name: str
    label: str
    kind: str  # date|date_from|date_to|warehouse|cash_session|batch|patient|int
    required: bool = False
    default: Any = None
    min: int | None = None
    max: int | None = None


@dataclass
class ReportDefinition:
    code: str
    title: str
    category: str
    frequency: str
    audience: str
    description: str
    permission: str
    formats: list[str]
    params: list[Param] = field(default_factory=list)
    builder: Callable[[Session, Any, dict], ReportResult] | None = None
    available: bool = True
    legacy_endpoint: str | None = None

    def meta(self, perms: set[str]) -> dict:
        return {
            "code": self.code, "title": self.title, "category": self.category,
            "category_label": CATEGORIES[self.category], "frequency": self.frequency,
            "audience": self.audience, "description": self.description, "formats": self.formats,
            "permission": self.permission, "allowed": self.permission in perms,
            "available": self.available,
            "schedulable": schedulable(self),
            "params": [asdict(p) | {"default": _default_value(p)} for p in self.params],
        }


def _default_value(p: Param):
    today = local_today()
    if p.kind == "date":
        return today.isoformat()
    if p.kind == "date_from":
        return today.replace(day=1).isoformat() if p.default is None else (today - timedelta(days=p.default)).isoformat()
    if p.kind == "date_to":
        return today.isoformat()
    return p.default


# ---------------------------------------------------------------- paramètres

def parse_params(defn: ReportDefinition, raw: dict | None) -> dict:
    raw = raw or {}
    out: dict = {}
    for p in defn.params:
        v = raw.get(p.name)
        if v in (None, ""):
            v = _default_value(p)
        if v in (None, ""):
            if p.required:
                raise ReportError(f"Paramètre obligatoire : {p.label}")
            out[p.name] = None
            continue
        try:
            if p.kind in ("date", "date_from", "date_to"):
                v = date.fromisoformat(str(v))
            elif p.kind == "int":
                v = int(v)
                if (p.min is not None and v < p.min) or (p.max is not None and v > p.max):
                    raise ReportError(f"{p.label} : valeur entre {p.min} et {p.max}")
            elif p.kind in ("warehouse", "cash_session", "batch", "patient"):
                import uuid
                v = uuid.UUID(str(v))
        except ReportError:
            raise
        except (TypeError, ValueError) as err:
            raise ReportError(f"{p.label} : valeur invalide") from err
        out[p.name] = v
    if out.get("date_from") and out.get("date_to"):
        if out["date_from"] > out["date_to"]:
            raise ReportError("La date de début doit précéder la date de fin")
        if (out["date_to"] - out["date_from"]).days > 731:
            raise ReportError("Période limitée à deux ans")
    return out


def params_to_json(params: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, date) else str(v) if v is not None and not isinstance(v, int) else v)
            for k, v in params.items()}


# ---------------------------------------------------------------- exécution

def build(db: Session, defn: ReportDefinition, tenant, params: dict) -> ReportResult:
    if not defn.available or defn.builder is None:
        raise ReportError("Ce rapport n'est pas encore disponible")
    return defn.builder(db, tenant, params)


ON_DEMAND_KINDS = ("batch", "patient")


def schedulable(defn: ReportDefinition) -> bool:
    """Un rapport sur un lot ou un patient précis se lance à la demande, jamais en envoi planifié."""
    return not any(p.kind in ON_DEMAND_KINDS for p in defn.params)


def file_name(defn: ReportDefinition, params: dict, fmt: str) -> str:
    parts = [defn.code.replace("_", "-")]
    for k in ("date", "as_of", "date_from", "date_to"):
        if params.get(k):
            parts.append(params[k].isoformat())
    return f"{'_'.join(parts)}.{FORMATS[fmt][1]}"


def run(db: Session, defn: ReportDefinition, tenant, user, raw_params: dict | None, fmt: str) -> ReportExecution:
    """Calcule, met en forme et archive le fichier produit."""
    from app.services.reports import render

    if fmt not in defn.formats:
        raise ReportError(f"Format {fmt} non proposé pour ce rapport")
    params = parse_params(defn, raw_params)
    t0 = _time.perf_counter()
    ex = ReportExecution(tenant_id=tenant.id, report_code=defn.code, title=defn.title,
                         params=params_to_json(params), format=fmt, created_by=user.id)
    result = build(db, defn, tenant, params)
    content = render.render(result, fmt, tenant_name=tenant.name)
    ex.status = "success"
    ex.content = content
    ex.size_bytes = len(content)
    ex.content_type = FORMATS[fmt][0]
    ex.file_name = file_name(defn, params, fmt)
    ex.summary = {"subtitle": result.subtitle,
                  "kpis": [{"label": k.label, "value": k.value, "kind": k.kind} for k in result.kpis[:6]]}
    ex.duration_ms = int((_time.perf_counter() - t0) * 1000)
    db.add(ex)
    db.flush()
    return ex
