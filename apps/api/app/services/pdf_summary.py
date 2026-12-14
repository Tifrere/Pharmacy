"""PDF combiné : synthèse KPI + tableau ruptures + tableau péremptions.

Une seule page d'en-tête KPI, puis deux sections avec saut de page entre
elles pour la lisibilité.
"""
import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.schemas.reports_summary import ReportsSummary


def _header_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 10)
    canvas.setFillColor(colors.HexColor("#0f172a"))
    canvas.drawString(20 * mm, A4[1] - 15 * mm, "NEURYNEX Pharmacy")
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#64748b"))
    canvas.drawString(20 * mm, A4[1] - 20 * mm, "Rapport synthétique stock")
    canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Page {doc.page}")
    canvas.drawString(20 * mm, 10 * mm,
                      f"Généré le {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    canvas.restoreState()


def _small():
    s = getSampleStyleSheet()
    return ParagraphStyle("small", parent=s["Normal"], fontSize=8, leading=10)


def _table(data: list[list[str]], col_widths: list[float]) -> Table:
    style = _small()
    header = [Paragraph(f"<b>{c}</b>", style) for c in data[0]]
    rows = [header] + [
        [Paragraph(str(c) if c is not None and str(c) != "" else "—", style) for c in row]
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


def _kpi_table(kpi) -> Table:
    style = _small()
    rows = [
        [Paragraph("<b>Indicateur</b>", style), Paragraph("<b>Valeur</b>", style)],
        [Paragraph("Valeur du stock (coût)", style), Paragraph(f"${kpi.stock_value:,.2f}", style)],
        [Paragraph("Produits actifs", style), Paragraph(f"{kpi.active_products}", style)],
        [Paragraph("Lignes en rupture", style), Paragraph(f"{kpi.stockouts_count}", style)],
        [Paragraph("Manque total (unités)", style), Paragraph(f"{kpi.stockout_shortfall_total:g}", style)],
        [Paragraph("Lots proches péremption", style), Paragraph(f"{kpi.expiring_soon_count}", style)],
        [Paragraph("Lots déjà expirés", style), Paragraph(f"{kpi.expired_count}", style)],
        [Paragraph("Valeur au coût en péremption", style),
         Paragraph(f"${kpi.expiring_value_at_cost:,.2f}", style)],
    ]
    t = Table(rows, colWidths=[80 * mm, 60 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def summary_pdf(summary: ReportsSummary) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=25 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    story: list = []

    story.append(Paragraph("<b>Rapport synthétique stock</b>", styles["Heading1"]))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(
        f"Horizon péremption : {summary.horizon_days} jours", styles["Normal"]))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("<b>Synthèse</b>", styles["Heading3"]))
    story.append(_kpi_table(summary.kpi))
    story.append(Spacer(1, 6 * mm))

    # --- Section ruptures ---
    story.append(Paragraph("<b>Ruptures de stock</b>", styles["Heading2"]))
    story.append(Paragraph(
        f"{len(summary.stockouts)} ligne(s) sous le seuil", styles["Normal"]))
    story.append(Spacer(1, 2 * mm))
    if summary.stockouts:
        data = [["Code", "Nom", "Entrepôt", "Stock", "Seuil", "Manque", "Suggestion"]]
        for l in summary.stockouts:
            data.append([
                l.get("code") or "—",
                l.get("name") or "—",
                l.get("warehouse_name") or "—",
                f"{l.get('quantity', 0):g}",
                f"{l.get('reorder_level', 0):g}",
                f"{l.get('shortfall', 0):g}",
                f"{l.get('suggested_order_qty', 0):g}",
            ])
        story.append(_table(data, [25*mm, 55*mm, 35*mm, 15*mm, 15*mm, 15*mm, 20*mm]))
    else:
        story.append(Paragraph("Aucune rupture.", styles["Italic"]))

    story.append(PageBreak())

    # --- Section péremptions ---
    story.append(Paragraph("<b>Péremptions</b>", styles["Heading2"]))
    story.append(Paragraph(
        f"{len(summary.expiring)} lot(s) concerné(s)", styles["Normal"]))
    story.append(Spacer(1, 2 * mm))
    if summary.expiring:
        data = [["Lot", "Code", "Nom", "Expiration", "Jours", "Qté", "Valeur", "Statut"]]
        for l in summary.expiring:
            data.append([
                l.get("lot_number") or "—",
                l.get("code") or "—",
                l.get("name") or "—",
                l.get("expiry_date") or "—",
                str(l.get("days_to_expiry", "")),
                f"{l.get('quantity_remaining', 0):g}",
                f"${l.get('value_at_cost', 0):,.2f}" if l.get('value_at_cost') is not None else "—",
                l.get("bucket") or "—",
            ])
        story.append(_table(data, [22*mm, 22*mm, 45*mm, 22*mm, 12*mm, 14*mm, 22*mm, 20*mm]))
    else:
        story.append(Paragraph("Aucun lot concerné.", styles["Italic"]))

    # --- Pied de page totaux ---
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        f"<b>Total valeur au coût en péremption :</b> ${summary.kpi.expiring_value_at_cost:,.2f}",
        styles["Normal"]))

    doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return buf.getvalue()
