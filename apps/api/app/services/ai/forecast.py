"""Prévision de la demande par article : modèle statistique explicable, calculé sur l'historique de la pharmacie.

Pour chaque article (ventes au comptoir terminées + délivrances sur ordonnance, par jour local) :

1. Demande régulière : lissage exponentiel de Holt amorti sur les totaux hebdomadaires (niveau + tendance),
   multiplié par un profil jour de la semaine (12 dernières semaines) et, quand plus d'un an d'historique
   existe, par un coefficient saisonnier annuel (même période l'an dernier : saison des pluies, rentrée…).
2. Demande intermittente (plus de 60 % de jours sans vente) : méthode de Croston corrigée (SBA), débit constant.
3. Incertitude : écart type des erreurs de prévision à une semaine → intervalle à 80 % et stock de sécurité.
4. Fiabilité : on rejoue le modèle 28 jours en arrière et on compare à ce qui s'est vendu (WAPE), ainsi qu'à
   la simple moyenne des 8 dernières semaines.

Rien n'est commandé automatiquement : la prévision alimente des suggestions que l'équipe valide.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.dispensing import Dispensing, DispensingLine
from app.models.pos import PosSale, PosSaleLine
from app.services import pricing_service as ps

HISTORY_DAYS = 455        # 15 mois : permet la saisonnalité annuelle dès qu'il y a un an de données
HORIZON = 28
DOW_WEEKS = 12
INTERMITTENT_ZERO_SHARE = 0.6
ALPHA, BETA, PHI = 0.3, 0.1, 0.9
Z80 = 1.2816
Z_SERVICE = 1.645         # taux de service visé 95 % pour le stock de sécurité
CROSTON_ALPHA = 0.1

# Profils de lissage proposés dans « Modèles IA » (niveau, tendance, amortissement)
PROFILES = {
    "standard": (0.3, 0.1, 0.9),
    "reactif": (0.5, 0.2, 0.9),     # suit vite les changements (nouveaux produits, marché qui bouge)
    "stable": (0.15, 0.05, 0.85),   # lisse fortement (produits de fond, ventes bruitées)
}
SERVICE_Z = {0.90: 1.2816, 0.95: 1.645, 0.98: 2.0537, 0.99: 2.3263}


@dataclass(frozen=True)
class Config:
    """Modèle personnalisé d'une pharmacie (réglages de « Modèles IA »). Valeurs par défaut = modèle standard."""
    alpha: float = ALPHA
    beta: float = BETA
    phi: float = PHI
    z_service: float = Z_SERVICE
    review_days: int = 14
    use_weekday: bool = True
    use_annual: bool = True
    intermittent_threshold: float = INTERMITTENT_ZERO_SHARE
    holding_rate: float = 0.2
    excluded: tuple = field(default_factory=tuple)      # ((date début, date fin), …) jours ignorés
    profile: str = "standard"
    service_level: float = 0.95


DEFAULT = Config()


def config_from(st) -> Config:
    if st is None:
        return DEFAULT
    a, b, p = PROFILES.get(st.profile, PROFILES["standard"])
    excl = []
    for e in st.excluded_periods or []:
        try:
            excl.append((date.fromisoformat(e["from"]), date.fromisoformat(e["to"])))
        except (KeyError, TypeError, ValueError):
            continue
    return Config(alpha=a, beta=b, phi=p, z_service=SERVICE_Z.get(round(st.service_level, 2), Z_SERVICE),
                  review_days=st.review_days, use_weekday=st.use_weekday, use_annual=st.use_annual,
                  intermittent_threshold=st.intermittent_threshold, holding_rate=st.holding_rate,
                  excluded=tuple(excl), profile=st.profile, service_level=st.service_level)


def load_config(db: Session) -> Config:
    from app.models.planning import ForecastSettings
    return config_from(db.scalar(select(ForecastSettings).limit(1)))


def load_overrides(db: Session) -> dict:
    from app.models.planning import ForecastOverride
    return {(o.item_type, o.item_id): o for o in db.scalars(select(ForecastOverride))}


def _local_day(col):
    return func.date(func.timezone(settings.PHARMACY_TIMEZONE, col))


def daily_history(db: Session, end: date, days: int = HISTORY_DAYS, keys: set | None = None) -> dict:
    """{(item_type, item_id): {date: quantité}} sur [end - days + 1, end], jour local de la pharmacie."""
    from app.services.dashboard_service import _day_start
    start = _day_start(end - timedelta(days=days - 1))
    stop = _day_start(end + timedelta(days=1))
    out: dict = defaultdict(lambda: defaultdict(float))
    d1 = _local_day(PosSale.sold_at)
    q1 = (select(PosSaleLine.item_type, PosSaleLine.item_id, d1, func.sum(PosSaleLine.quantity))
          .join(PosSale, PosSale.id == PosSaleLine.sale_id)
          .where(PosSale.status == "completed", PosSale.deleted_at.is_(None),
                 PosSale.sold_at >= start, PosSale.sold_at < stop)
          .group_by(PosSaleLine.item_type, PosSaleLine.item_id, d1))
    d2 = _local_day(Dispensing.dispensed_at)
    q2 = (select(DispensingLine.item_type, DispensingLine.item_id, d2, func.sum(DispensingLine.quantity))
          .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
          .where(Dispensing.dispensed_at >= start, Dispensing.dispensed_at < stop)
          .group_by(DispensingLine.item_type, DispensingLine.item_id, d2))
    if keys:
        ids = [i for _, i in keys]
        q1 = q1.where(PosSaleLine.item_id.in_(ids))
        q2 = q2.where(DispensingLine.item_id.in_(ids))
    for q in (q1, q2):
        for t, i, d, qty in db.execute(q):
            if keys and (t, i) not in keys:
                continue
            out[(t, i)][d] += float(qty or 0)
    return out


# ---------------------------------------------------------------- modèle

def _series(by_day: dict, end: date, days: int, excluded: tuple = ()) -> list[float]:
    days_list = [end - timedelta(days=days - 1 - k) for k in range(days)]
    out = [by_day.get(d, 0.0) for d in days_list]
    if not excluded:
        return out
    skip = [any(a <= d <= b for a, b in excluded) for d in days_list]
    for k, sk in enumerate(skip):
        if sk:   # jour exclu (fermeture, grève, inventaire…) : moyenne des mêmes jours de semaine voisins
            near = [out[j] for j in range(k % 7, days, 7) if not skip[j] and abs(j - k) <= 28]
            out[k] = sum(near) / len(near) if near else 0.0
    return out


def _dow_factors(series: list[float], end: date) -> list[float]:
    """Indice par jour de semaine (lundi = 0), rétréci vers 1 quand les données sont rares."""
    tail = series[-DOW_WEEKS * 7:]
    total = sum(tail)
    if total <= 0:
        return [1.0] * 7
    sums = [0.0] * 7
    counts = [0] * 7
    start = end - timedelta(days=len(tail) - 1)
    for k, v in enumerate(tail):
        wd = (start + timedelta(days=k)).weekday()
        sums[wd] += v
        counts[wd] += 1
    mean = total / len(tail)
    raw = [(sums[d] / counts[d]) / mean if counts[d] else 1.0 for d in range(7)]
    weight = min(1.0, total / 60)           # peu de ventes : profil proche de plat
    f = [1 + (r - 1) * weight for r in raw]
    norm = sum(f) / 7
    return [x / norm for x in f]


def _annual_factor(by_day: dict, end: date, target_start: date, horizon: int, history_days: int) -> float:
    """Même fenêtre l'an dernier / moyenne de l'année écoulée (si au moins 13 mois d'historique)."""
    if history_days < 365 + horizon:
        return 1.0
    last_year = [by_day.get(target_start - timedelta(days=364) + timedelta(days=k), 0.0) for k in range(horizon)]
    year = [by_day.get(end - timedelta(days=k), 0.0) for k in range(364)]
    mean_year = sum(year) / 364
    if mean_year <= 0:
        return 1.0
    ratio = (sum(last_year) / horizon) / mean_year
    return max(0.5, min(2.0, 1 + (ratio - 1) * 0.5))   # rétréci de moitié, borné


def _holt(weeks: list[float], cfg: Config = DEFAULT) -> tuple[float, float, float]:
    """Holt amorti : (niveau, tendance, écart type des erreurs à une semaine)."""
    init = weeks[: min(4, len(weeks))]
    level, trend = sum(init) / len(init), 0.0
    errors = []
    for k, y in enumerate(weeks):
        pred = level + cfg.phi * trend
        if k >= 2:
            errors.append(y - pred)
        new_level = cfg.alpha * y + (1 - cfg.alpha) * pred
        trend = cfg.beta * (new_level - level) + (1 - cfg.beta) * cfg.phi * trend
        level = new_level
    if errors:
        sigma = math.sqrt(sum(e * e for e in errors) / len(errors))
    else:
        sigma = math.sqrt(max(level, 0.0)) or 0.0   # Poisson par défaut
    return level, trend, sigma


def _croston(series: list[float]) -> tuple[float, float]:
    """Croston SBA : débit journalier et écart type journalier."""
    z = p = None
    gap = 1
    for v in series:
        if v > 0:
            if z is None:
                z, p = v, float(gap)
            else:
                z = z + CROSTON_ALPHA * (v - z)
                p = p + CROSTON_ALPHA * (gap - p)
            gap = 1
        else:
            gap += 1
    if z is None:
        return 0.0, 0.0
    rate = (1 - CROSTON_ALPHA / 2) * z / p
    mean = sum(series) / len(series)
    var = sum((v - mean) ** 2 for v in series) / len(series)
    return rate, math.sqrt(var)


def model(by_day: dict, end: date, horizon: int = HORIZON, cfg: Config = DEFAULT) -> dict:
    """Prévision pour les `horizon` jours qui suivent `end` (historique jusqu'à `end` inclus)."""
    first_sale = min((d for d, q in by_day.items() if q > 0 and d <= end), default=None)
    if first_sale is None:
        return {"method": "aucune_vente", "daily": [0.0] * horizon, "sd_day": 0.0, "sigma_week": 0.0,
                "history_days": 0, "dow": [1.0] * 7, "annual": 1.0, "trend_pct": None}
    history_days = (end - first_sale).days + 1
    n = min(HISTORY_DAYS, max(7, history_days))      # pas de zéros artificiels avant la première vente
    series = _series(by_day, end, n, cfg.excluded)
    recent = series[-84:]
    zero_share = sum(1 for v in recent if v <= 0) / len(recent)
    target_start = end + timedelta(days=1)

    if zero_share > cfg.intermittent_threshold:
        rate, sd = _croston(series[-182:])
        annual = _annual_factor(by_day, end, target_start, horizon, history_days) if cfg.use_annual else 1.0
        daily = [rate * annual] * horizon
        return {"method": "intermittent", "daily": daily, "sd_day": sd, "sigma_week": sd * math.sqrt(7),
                "history_days": history_days, "dow": [1.0] * 7, "annual": annual, "trend_pct": None}

    dow = _dow_factors(series, end) if cfg.use_weekday else [1.0] * 7
    # Totaux hebdomadaires complets, du plus ancien au plus récent (26 semaines au plus)
    n_weeks = min(26, len(series) // 7)
    weeks = [sum(series[len(series) - 7 * (w + 1): len(series) - 7 * w]) for w in range(n_weeks)][::-1]
    level, trend, sigma_week = _holt(weeks, cfg)
    annual = _annual_factor(by_day, end, target_start, horizon, history_days) if cfg.use_annual else 1.0
    daily = []
    for j in range(horizon):
        h = j // 7 + 1
        damp = sum(cfg.phi ** i for i in range(1, h + 1))
        week_total = max(0.0, level + damp * trend)
        wd = (target_start + timedelta(days=j)).weekday()
        daily.append(week_total / 7 * dow[wd] * annual)
    base = sum(weeks[-8:]) / min(8, len(weeks)) if weeks else 0
    trend_pct = round((level + cfg.phi * trend - base) / base * 100, 1) if base else None
    return {"method": "saisonnier" if annual != 1.0 else "tendance_hebdo", "daily": daily,
            "sd_day": sigma_week / math.sqrt(7), "sigma_week": sigma_week, "history_days": history_days,
            "dow": dow, "annual": annual, "trend_pct": trend_pct}


def _wape(actual: list[float], pred: list[float]) -> float | None:
    tot = sum(actual)
    if tot <= 0:
        return None
    # Erreur sur les totaux hebdomadaires : c'est la maille utile pour commander
    err = 0.0
    for w in range(0, len(actual), 7):
        err += abs(sum(actual[w:w + 7]) - sum(pred[w:w + 7]))
    return err / tot


def backtest(by_day: dict, end: date, horizon: int = HORIZON, cfg: Config = DEFAULT) -> dict:
    cut = end - timedelta(days=horizon)
    past = {d: q for d, q in by_day.items() if d <= cut}
    if sum(past.values()) <= 0:
        return {"wape": None, "naive_wape": None}
    m = model(past, cut, horizon, cfg)
    actual = [by_day.get(cut + timedelta(days=k + 1), 0.0) for k in range(horizon)]
    naive_rate = sum(_series(past, cut, 56, cfg.excluded)) / 56
    return {"wape": _wape(actual, m["daily"]), "naive_wape": _wape(actual, [naive_rate] * horizon)}


def reliability(history_days: int, wape: float | None) -> str:
    if history_days < 56:
        return "données insuffisantes"
    if wape is None:
        return "non mesurable"
    return "bonne" if wape < 0.3 else "moyenne" if wape < 0.6 else "faible"


def _apply_override(m: dict, ov, start: date, by_day: dict, end: date, cfg: Config) -> dict:
    """Réglage de l'article : méthode imposée puis coefficient temporaire sur les jours concernés."""
    if ov is None:
        return m
    daily = list(m["daily"])
    if ov.method == "manuel" and ov.manual_daily is not None:
        daily = [float(ov.manual_daily)] * len(daily)
        m = m | {"method": "manuel"}
    elif ov.method == "moyenne":
        rate = sum(_series(by_day, end, 56, cfg.excluded)) / 56
        daily = [rate] * len(daily)
        m = m | {"method": "moyenne", "trend_pct": None}
    if ov.multiplier:
        for k in range(len(daily)):
            d = start + timedelta(days=k)
            if (ov.mult_from is None or d >= ov.mult_from) and (ov.mult_to is None or d <= ov.mult_to):
                daily[k] *= float(ov.multiplier)
    return m | {"daily": daily, "override": {"method": ov.method, "multiplier": ov.multiplier,
                                             "mult_from": ov.mult_from.isoformat() if ov.mult_from else None,
                                             "mult_to": ov.mult_to.isoformat() if ov.mult_to else None,
                                             "note": ov.note}}


def item_forecast(by_day: dict, end: date, horizon: int = HORIZON, with_backtest: bool = True,
                  cfg: Config = DEFAULT, override=None) -> dict:
    m = model(by_day, end, horizon, cfg)
    m = _apply_override(m, override, end + timedelta(days=1), by_day, end, cfg)
    bt = backtest(by_day, end, horizon, cfg) if with_backtest and m["history_days"] >= 56 else {"wape": None,
                                                                                              "naive_wape": None}
    sd = m["sd_day"]
    lower = [max(0.0, f - Z80 * sd) for f in m["daily"]]
    upper = [f + Z80 * sd for f in m["daily"]]
    return m | bt | {"lower": lower, "upper": upper, "total": sum(m["daily"]),
                     "avg_daily": sum(m["daily"]) / horizon, "z_service": cfg.z_service,
                     "reliability": reliability(m["history_days"], bt["wape"])}


def lead_time_need(fc: dict, days: int) -> tuple[float, float]:
    """(demande prévue sur `days` jours, stock de sécurité au taux de service du modèle)."""
    daily = fc["daily"]
    need = sum(daily[:days]) + (daily[-1] if daily else 0) * max(0, days - len(daily))
    safety = fc.get("z_service", Z_SERVICE) * fc["sigma_week"] * math.sqrt(days / 7)
    return need, safety


def forecast_all(db: Session, horizon: int = HORIZON, with_backtest: bool = False, keys: set | None = None,
                 end: date | None = None, cfg: Config | None = None, hist: dict | None = None,
                 overrides: dict | None = None) -> dict:
    """Prévisions à partir d'aujourd'hui avec le modèle de la pharmacie. L'historique s'arrête hier (la journée
    en cours est incomplète et ferait baisser la tendance) ; un article vendu pour la première fois aujourd'hui
    est tout de même prévu. `hist` permet de passer un historique déjà découpé (par site, par exemple) dont
    les clés finissent par (item_type, item_id)."""
    today = end or ps.local_today()
    cfg = cfg or load_config(db)
    if hist is None:
        hist = daily_history(db, today, keys=keys)
    if overrides is None:
        overrides = load_overrides(db)
    out = {}
    for k, v in hist.items():
        ov = overrides.get(k[-2:])
        fc = item_forecast(v, today - timedelta(days=1), horizon, with_backtest, cfg, ov)
        if fc["avg_daily"] <= 0 and v.get(today, 0) > 0:
            fc = item_forecast(v, today, horizon, with_backtest, cfg, ov)
        out[k] = fc
    return out


def daily_history_by_site(db: Session, end: date, days: int = HISTORY_DAYS) -> dict:
    """{(warehouse_id, item_type, item_id): {date: quantité}} : ventes et délivrances par site."""
    from app.services.dashboard_service import _day_start
    start = _day_start(end - timedelta(days=days - 1))
    stop = _day_start(end + timedelta(days=1))
    out: dict = defaultdict(lambda: defaultdict(float))
    d1 = _local_day(PosSale.sold_at)
    q1 = (select(PosSale.warehouse_id, PosSaleLine.item_type, PosSaleLine.item_id, d1, func.sum(PosSaleLine.quantity))
          .join(PosSale, PosSale.id == PosSaleLine.sale_id)
          .where(PosSale.status == "completed", PosSale.deleted_at.is_(None),
                 PosSale.sold_at >= start, PosSale.sold_at < stop)
          .group_by(PosSale.warehouse_id, PosSaleLine.item_type, PosSaleLine.item_id, d1))
    d2 = _local_day(Dispensing.dispensed_at)
    q2 = (select(Dispensing.warehouse_id, DispensingLine.item_type, DispensingLine.item_id, d2,
                 func.sum(DispensingLine.quantity))
          .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
          .where(Dispensing.dispensed_at >= start, Dispensing.dispensed_at < stop)
          .group_by(Dispensing.warehouse_id, DispensingLine.item_type, DispensingLine.item_id, d2))
    for q in (q1, q2):
        for w, t, i, d, qty in db.execute(q):
            out[(w, t, i)][d] += float(qty or 0)
    return out


def evaluate_config(db: Session, cfg: Config, end: date | None = None, limit: int = 300) -> dict:
    """Mesure un modèle sur l'historique : WAPE global (pondéré par les volumes) sur les 4 dernières semaines,
    comparé à la moyenne simple. Sert à tester des réglages avant de les enregistrer."""
    today = end or ps.local_today()
    hist = daily_history(db, today - timedelta(days=1))
    items = sorted(hist.items(), key=lambda kv: -sum(kv[1].values()))[:limit]
    err = err_naive = vol = 0.0
    measured = better = 0
    for _, by_day in items:
        e = today - timedelta(days=1)
        cut = e - timedelta(days=HORIZON)
        past = {d: q for d, q in by_day.items() if d <= cut}
        if sum(past.values()) <= 0:
            continue
        first = min(d for d, q in past.items() if q > 0)
        if (cut - first).days + 1 < 56:
            continue
        actual = [by_day.get(cut + timedelta(days=k + 1), 0.0) for k in range(HORIZON)]
        tot = sum(actual)
        if tot <= 0:
            continue
        m = model(past, cut, HORIZON, cfg)
        naive = sum(_series(past, cut, 56, cfg.excluded)) / 56
        w1 = _wape(actual, m["daily"]) * tot
        w2 = _wape(actual, [naive] * HORIZON) * tot
        err += w1
        err_naive += w2
        vol += tot
        measured += 1
        better += w1 <= w2
    return {"items_measured": measured, "wape": round(err / vol, 3) if vol else None,
            "naive_wape": round(err_naive / vol, 3) if vol else None, "better_than_naive": better}

