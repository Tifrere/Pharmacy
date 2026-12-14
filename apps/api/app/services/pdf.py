"""Génération de PDF avec reportlab.

Deux templates : stockouts et expiring. En-tête NEURYNEX, pagination,
date de génération, totaux.
"""
import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def _header_footer(canvas, doc, title: str):
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 10)
    canvas.setFillColor(colors.HexColor("#0f172a"))
    canvas.drawString(20 * mm, A4[1] - 15 * mm, "NEURYNEX Pharmacy")
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#64748b"))
    canvas.drawString(20 * mm, A4[1] - 20 * mm, title)
    canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Page {doc.page}")
    canvas.drawString(20 * mm, 10 * mm, f"Généré le {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    canvas.restoreState()


def _table(data: list[list[str]], col_widths: list[float]) -> Table:
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    # transforme la première ligne en Paragraph pour le wrap
    header = [Paragraph(f"<b>{c}</b>", small) for c in data[0]]
    rows = [header] + [
        [Paragraph(str(c), small) if c is not None else Paragraph("—", small) for c in row]
        for row in data[1:]
    ]
    t = Table(rows, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def stockouts_pdf(report) -> bytes:
    """report = StockoutReport pydantic."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=25 * mm, bottomMargin=18 * mm)
    story = [Paragraph("<b>Rapport ruptures de stock</b>", getSampleStyleSheet()["Heading2"]),
             Spacer(1, 4 * mm)]
    story.append(Paragraph(
        f"{report.total_lines} ligne(s) sous le seuil de réapprovisionnement", 
        getSampleStyleSheet()["Normal"]))
    story.append(Spacer(1, 3 * mm))

    data = [["Code", "Nom", "Entrepôt", "Stock", "Seuil", "Manque", "Suggestion"]]
    for l in report.lines:
        data.append([
            l.code or "—", l.name or "—", l.warehouse_name or "—",
            f"{l.quantity:g}", f"{l.reorder_level:g}",
            f"{l.shortfall:g}", f"{l.suggested_order_qty:g}",
        ])

    col_widths = [25 * mm, 55 * mm, 35 * mm, 15 * mm, 15 * mm, 15 * mm, 20 * mm]
    story.append(_table(data, col_widths))

    def on_page(canvas, doc_):
        _header_footer(canvas, doc_, "Rapport ruptures de stock")

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def expiring_pdf(report) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=25 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("<b>Rapport péremptions</b>", styles["Heading2"]), Spacer(1, 4 * mm)]
    story.append(Paragraph(
        f"Horizon : {report.horizon_days} jours · "
        f"{report.total_lines} lot(s) · "
        f"Quantité totale : {report.total_quantity:g} · "
        f"Valeur au coût : ${report.total_value:,.2f}",
        styles["Normal"]))
    story.append(Spacer(1, 3 * mm))

    data = [["Lot", "Code", "Nom", "Expiration", "Jours", "Qté", "Valeur", "Statut"]]
    for l in report.lines:
        data.append([
            l.lot_number, l.code or "—", l.name or "—",
            l.expiry_date, str(l.days_to_expiry),
            f"{l.quantity_remaining:g}",
            f"${l.value_at_cost:,.2f}" if l.value_at_cost is not None else "—",
            l.bucket,
        ])

    col_widths = [22 * mm, 22 * mm, 45 * mm, 22 * mm, 12 * mm, 14 * mm, 22 * mm, 20 * mm]
    story.append(_table(data, col_widths))

    def on_page(canvas, doc_):
        _header_footer(canvas, doc_, "Rapport péremptions")

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
