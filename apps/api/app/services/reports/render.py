"""Rendu d'un ReportResult : PDF (reportlab), Excel (openpyxl), CSV (;) et JSON."""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import settings
from app.core.i18n import get_lang, tr, tr_obj
from app.services.reports.engine import Column, ReportResult

INK = colors.HexColor("#0f172a")
MUTE = colors.HexColor("#64748b")
LINE = colors.HexColor("#cbd5e1")
ACCENT = colors.HexColor("#0e7490")
BAND = colors.HexColor("#f1f5f9")
TONES = {"ok": colors.HexColor("#047857"), "warn": colors.HexColor("#b45309"), "bad": colors.HexColor("#b91c1c")}


# Cellules de rapport : on traduit aussi les statuts affichés, pas les identifiants
ROW_SKIP = frozenset({"id", "number", "reference", "lot_number", "lot", "batch", "code", "email", "url", "barcode"})


def translate_result(r: ReportResult) -> ReportResult:
    """Copie anglaise d'un rapport : titres, libellés, notes et cellules de texte."""
    import copy
    r = copy.deepcopy(r)
    r.title, r.subtitle = tr(r.title), tr(r.subtitle)
    for k in r.kpis:
        k.label, k.hint = tr(k.label), tr(k.hint) if k.hint else k.hint
        if isinstance(k.value, str):
            k.value = tr(k.value)
    for sec in r.sections:
        sec.title, sec.note = tr(sec.title), tr(sec.note) if sec.note else sec.note
        for c in sec.columns:
            c.label = tr(c.label)
        sec.rows = [tr_obj(row, skip=ROW_SKIP) for row in sec.rows]
        if sec.totals:
            sec.totals = tr_obj(sec.totals, skip=ROW_SKIP)
    r.notes = [tr(n) for n in r.notes]
    r.signatures = [tr(x) for x in r.signatures]
    return r


# ---------------------------------------------------------------- formats de valeurs

def _num(v: float, decimals: int) -> str:
    s = f"{v:,.{decimals}f}"
    return s if get_lang() == "en" else s.replace(",", " ").replace(".", ",")


def fmt_value(v, kind: str) -> str:
    if v is None or v == "":
        return "-"
    try:
        if kind == "money":
            return f"{_num(float(v), 2)} HTG"
        if kind == "int":
            return _num(float(v), 0)
        if kind == "qty":
            f = float(v)
            return _num(f, 0) if f == int(f) else _num(f, 2)
        if kind == "pct":
            return f"{_num(float(v), 1)} %"
        if kind == "days":
            return f"{_num(float(v), 0)} j"
    except (TypeError, ValueError):
        return str(v)
    if kind == "date" and isinstance(v, str) and len(v) >= 10:
        y, m, d = v[:10].split("-")
        return f"{d}/{m}/{y}"
    if kind == "datetime" and isinstance(v, str) and len(v) >= 16:
        y, m, d = v[:10].split("-")
        return f"{d}/{m}/{y} {v[11:16]}"
    return str(v)


def _now_local() -> str:
    return datetime.now(ZoneInfo(settings.PHARMACY_TIMEZONE)).strftime("%d/%m/%Y %H:%M")


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- PDF

def _styles():
    return {
        "title": ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=INK),
        "sub": ParagraphStyle("s", fontName="Helvetica", fontSize=9, leading=12, textColor=MUTE),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=ACCENT,
                             spaceBefore=8, spaceAfter=4),
        "cell": ParagraphStyle("c", fontName="Helvetica", fontSize=7.8, leading=9.5, textColor=INK),
        "cellr": ParagraphStyle("cr", fontName="Helvetica", fontSize=7.8, leading=9.5, textColor=INK, alignment=2),
        "head": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=7.6, leading=9.5, textColor=INK),
        "headr": ParagraphStyle("hr", fontName="Helvetica-Bold", fontSize=7.6, leading=9.5, textColor=INK,
                                alignment=2),
        "note": ParagraphStyle("n", fontName="Helvetica-Oblique", fontSize=7.8, leading=10, textColor=MUTE),
        "kl": ParagraphStyle("kl", fontName="Helvetica", fontSize=7.5, leading=9, textColor=MUTE),
        "kv": ParagraphStyle("kv", fontName="Helvetica-Bold", fontSize=11.5, leading=14, textColor=INK),
        "kh": ParagraphStyle("kh", fontName="Helvetica", fontSize=7, leading=8.5, textColor=MUTE),
    }


NUMERIC = {"int", "qty", "money", "pct", "days"}


def _is_right(c: Column) -> bool:
    return c.align == "right" or (c.align is None and c.kind in NUMERIC)


def _kpi_grid(result: ReportResult, st, width: float):
    per_row = 4
    cells = []
    for k in result.kpis:
        val_style = ParagraphStyle("kvx", parent=st["kv"], textColor=TONES.get(k.tone or "", INK))
        block = [Paragraph(_esc(k.label), st["kl"]), Paragraph(_esc(fmt_value(k.value, k.kind)), val_style)]
        if k.hint:
            block.append(Paragraph(_esc(k.hint), st["kh"]))
        cells.append(block)
    while len(cells) % per_row:
        cells.append("")
    rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
    t = Table(rows, colWidths=[width / per_row] * per_row)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.5, LINE),
        ("BACKGROUND", (0, 0), (-1, -1), BAND), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _col_widths(cols: list[Column], rows: list[dict], width: float) -> list[float]:
    weights = []
    for c in cols:
        longest = max([len(w) for w in c.label.split()] + [len(fmt_value(r.get(c.key), c.kind)) for r in rows[:200]])
        weights.append(min(max(longest, 4), 40 if c.kind == "text" else 16) + 2.5)
    total = sum(weights)
    return [width * w / total for w in weights]


def _section_table(sec, st, width: float):
    cols = sec.columns
    head = [Paragraph(_esc(c.label), st["headr"] if _is_right(c) else st["head"]) for c in cols]
    body = []
    for r in sec.rows:
        body.append([Paragraph(_esc(fmt_value(r.get(c.key), c.kind)), st["cellr"] if _is_right(c) else st["cell"])
                     for c in cols])
    data = [head] + body
    style = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    for i in range(1, len(data)):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), BAND))
    if sec.totals:
        data.append([Paragraph("<b>" + _esc(fmt_value(sec.totals.get(c.key), c.kind) if c.key in sec.totals
                                             else "") + "</b>", st["cellr"] if _is_right(c) else st["cell"])
                     for c in cols])
        style.append(("LINEABOVE", (0, len(data) - 1), (-1, len(data) - 1), 0.8, INK))
    t = Table(data, colWidths=_col_widths(cols, sec.rows, width), repeatRows=1)
    t.setStyle(TableStyle(style))
    return t


def to_pdf(result: ReportResult, tenant_name: str) -> bytes:
    buf = io.BytesIO()
    size = landscape(A4) if result.landscape else A4
    margin = 15 * mm
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=margin, rightMargin=margin,
                            topMargin=24 * mm, bottomMargin=16 * mm, title=result.title,
                            author="NEURYNEX Pharmacy")
    width = size[0] - 2 * margin
    st = _styles()
    generated = _now_local()

    def frame(canvas, d):
        canvas.saveState()
        canvas.setFillColor(ACCENT)
        canvas.rect(0, size[1] - 4 * mm, size[0], 4 * mm, stroke=0, fill=1)
        canvas.setFont("Helvetica-Bold", 9.5)
        canvas.setFillColor(INK)
        canvas.drawString(margin, size[1] - 12 * mm, "NEURYNEX Pharmacy")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTE)
        canvas.drawRightString(size[0] - margin, size[1] - 12 * mm, tenant_name)
        canvas.setStrokeColor(LINE)
        canvas.line(margin, size[1] - 15 * mm, size[0] - margin, size[1] - 15 * mm)
        canvas.drawString(margin, 9 * mm, tr(f"{result.title} - généré le {generated} (heure d'Haïti)"))
        canvas.drawRightString(size[0] - margin, 9 * mm, f"Page {d.page}")
        canvas.restoreState()

    story = [Paragraph(_esc(result.title), st["title"]), Paragraph(_esc(result.subtitle), st["sub"]),
             Spacer(1, 6)]
    if result.kpis:
        story += [_kpi_grid(result, st, width), Spacer(1, 4)]
    for sec in result.sections:
        if not sec.in_pdf:
            continue
        head = [Paragraph(_esc(sec.title), st["h2"])]
        if not sec.rows:
            story.append(KeepTogether(head + [Paragraph(tr("Aucune donnée sur la période."), st["note"])]))
            continue
        story += head + [_section_table(sec, st, width)]
        if sec.note:
            story.append(Paragraph(_esc(sec.note), st["note"]))
    if result.notes:
        story.append(Spacer(1, 6))
        story += [Paragraph(_esc(n), st["note"]) for n in result.notes]
    if result.signatures:
        n = len(result.signatures)
        cells = [[Paragraph(f"<b>{_esc(s)}</b><br/>Nom :<br/><br/>Signature :<br/><br/><br/>Date :", st["cell"])
                  for s in result.signatures]]
        t = Table(cells, colWidths=[width / n] * n, rowHeights=[34 * mm])
        t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, INK), ("INNERGRID", (0, 0), (-1, -1), 0.6, INK),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5)]))
        story += [Spacer(1, 10), KeepTogether([Paragraph("Signatures", st["h2"]), t])]
    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return buf.getvalue()


# ---------------------------------------------------------------- Excel

XLSX_FORMATS = {"money": '#,##0.00 "HTG"', "int": "#,##0", "qty": "#,##0.###", "pct": '0.0" %"',
                "days": '0" j"'}


def _xl(v, kind: str):
    if v is None:
        return None
    if kind in NUMERIC:
        try:
            return float(v)
        except (TypeError, ValueError):
            return v
    if kind == "date" and isinstance(v, str):
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return v
    if kind == "datetime" and isinstance(v, str):
        try:
            return datetime.fromisoformat(v).replace(tzinfo=None)
        except ValueError:
            return v
    return v if isinstance(v, int | float | str | bool) else str(v)


def _sheet_name(title: str, used: set[str]) -> str:
    base = "".join(ch for ch in title if ch not in "[]:*?/\\")[:28] or "Feuille"
    name, i = base, 2
    while name in used:
        name, i = f"{base[:25]} {i}", i + 1
    used.add(name)
    return name


def to_xlsx(result: ReportResult, tenant_name: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    used: set[str] = set()
    ws.title = _sheet_name(tr("Synthèse"), used)
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="E2E8F0")
    ws.append([result.title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([result.subtitle])
    ws.append([tr(f"{tenant_name} - généré le {_now_local()} (heure d'Haïti)")])
    ws.append([])
    if result.kpis:
        ws.append([tr("Indicateur"), tr("Valeur"), tr("Précision")])
        for c in ws[ws.max_row]:
            c.font, c.fill = bold, head_fill
        for k in result.kpis:
            ws.append([k.label, _xl(k.value, k.kind), k.hint])
            if k.kind in XLSX_FORMATS:
                ws.cell(ws.max_row, 2).number_format = XLSX_FORMATS[k.kind]
    for n in result.notes:
        ws.append([])
        ws.append([n])
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 22
    ws.column_dimensions["C"].width = 50

    for sec in result.sections:
        sh = wb.create_sheet(_sheet_name(sec.title, used))
        sh.append([c.label for c in sec.columns])
        for c in sh[1]:
            c.font, c.fill = bold, head_fill
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for r in sec.rows:
            sh.append([_xl(r.get(c.key), c.kind) for c in sec.columns])
        if sec.totals:
            sh.append([_xl(sec.totals.get(c.key), c.kind) if c.key in sec.totals else None for c in sec.columns])
            for c in sh[sh.max_row]:
                c.font = bold
        for j, c in enumerate(sec.columns, start=1):
            letter = get_column_letter(j)
            if c.kind in XLSX_FORMATS:
                for row in sh.iter_rows(min_row=2, min_col=j, max_col=j):
                    row[0].number_format = XLSX_FORMATS[c.kind]
            elif c.kind == "date":
                for row in sh.iter_rows(min_row=2, min_col=j, max_col=j):
                    row[0].number_format = "dd/mm/yyyy"
            elif c.kind == "datetime":
                for row in sh.iter_rows(min_row=2, min_col=j, max_col=j):
                    row[0].number_format = "dd/mm/yyyy hh:mm"
            longest = max([len(c.label)] + [len(str(r.get(c.key) or "")) for r in sec.rows[:300]])
            sh.column_dimensions[letter].width = min(max(longest + 2, 10), 48)
        sh.freeze_panes = "A2"
        if sec.note:
            sh.append([])
            sh.append([sec.note])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- CSV / JSON

def _csv_value(v, kind: str):
    if v is None:
        return ""
    if kind in NUMERIC:
        try:
            return f"{float(v):.2f}".replace(".", ",") if kind == "money" else str(v).replace(".", ",")
        except (TypeError, ValueError):
            return str(v)
    return str(v)


def to_csv(result: ReportResult) -> bytes:
    """Section principale au format tableur français : séparateur ;, virgule décimale, BOM UTF-8."""
    if not result.sections:
        return "\ufeff".encode()
    sec = next((s for s in result.sections if s.primary), result.sections[0])
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([c.label for c in sec.columns])
    for r in sec.rows:
        w.writerow([_csv_value(r.get(c.key), c.kind) for c in sec.columns])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def to_json(result: ReportResult) -> bytes:
    return json.dumps(result.to_dict(), ensure_ascii=False, default=str, indent=1).encode("utf-8")


def render(result: ReportResult, fmt: str, *, tenant_name: str) -> bytes:
    if get_lang() == "en":
        result = translate_result(result)
    if fmt == "pdf":
        return to_pdf(result, tenant_name)
    if fmt == "xlsx":
        return to_xlsx(result, tenant_name)
    if fmt == "csv":
        return to_csv(result)
    return to_json(result)
