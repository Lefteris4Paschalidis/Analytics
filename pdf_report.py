"""PDF report generation."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def make_pdf(data, product_column, sales_column, date_column, summary, advice,
             product_summary, comparison_table=None, comparison_label=None,
             comparison_metric=None, *, ranking_label=None, monthly_trend=None):
    buffer = BytesIO()
    font_candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/Library/Fonts/Arial.ttf"),
    ]
    font_path = next((path for path in font_candidates if path.exists()), None)
    font_name = "Helvetica"
    if font_path:
        try:
            pdfmetrics.registerFont(TTFont("AnalyticsGreek", str(font_path)))
        except Exception:
            pass
        else:
            font_name = "AnalyticsGreek"

    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm,
                            topMargin=17*mm, bottomMargin=17*mm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], fontName=font_name,
                              alignment=TA_CENTER, fontSize=18, leading=23,
                              textColor=colors.HexColor("#15324b")))
    styles.add(ParagraphStyle(name="ReportBody", parent=styles["BodyText"], fontName=font_name,
                              fontSize=9.5, leading=14, spaceAfter=5))
    styles.add(ParagraphStyle(name="ReportHeading", parent=styles["Heading2"], fontName=font_name,
                              fontSize=13, leading=17, textColor=colors.HexColor("#15324b"),
                              spaceBefore=10))

    story = [
        Paragraph("Αναφορά Ανάλυσης Επιχειρηματικών Δεδομένων", styles["ReportTitle"]),
        Spacer(1, 4*mm),
        Paragraph(f"Ημερομηνία δημιουργίας: {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles["ReportBody"]),
        Paragraph(f"Εγγραφές μετά τα φίλτρα: {len(data):,} · Στήλες: {len(data.columns)}", styles["ReportBody"]),
        Paragraph("Βασικοί δείκτες", styles["ReportHeading"]),
    ]
    rows = [["Δείκτης", "Τιμή"], *[[str(key), str(value)] for key, value in summary.items()]]
    table = Table(rows, colWidths=[85*mm, 80*mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#15324b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_name), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#d5dee5")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f6f8")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([table, Paragraph("Ευρήματα και προτάσεις", styles["ReportHeading"])])
    story.extend(Paragraph("• " + escape(item), styles["ReportBody"]) for item in advice)

    if product_column and not product_summary.empty:
        top = product_summary.head(8).sort_values("value")
        fig, ax = plt.subplots(figsize=(8, 4.4))
        ax.barh(range(len(top)), top["value"], color="#2385a5")
        ax.set_yticks(range(len(top)), labels=[chart_label(value) for value in top["product"]], parse_math=False)
        ax.set_title("Κορυφαία προϊόντα ή ομάδες")
        ax.set_xlabel(str(ranking_label or sales_column or "Επιλεγμένη μέτρηση"), parse_math=False)
        fig.tight_layout()
        chart = BytesIO()
        fig.savefig(chart, format="png", dpi=150, bbox_inches="tight")
        plt.close(fig)
        chart.seek(0)
        story.extend([Paragraph("Επίδοση ανά προϊόν", styles["ReportHeading"]),
                      Image(chart, width=165*mm, height=90*mm)])

    if comparison_table is not None and not comparison_table.empty and comparison_label:
        metric = comparison_metric if comparison_metric in comparison_table.columns else None
        if metric:
            top = comparison_table.dropna(subset=[metric]).nlargest(8, metric).sort_values(metric)
            fig, ax = plt.subplots(figsize=(8, 4.0))
            ax.barh(range(len(top)), top[metric], color="#5a8f62")
            ax.set_yticks(range(len(top)), labels=[chart_label(value) for value in top[comparison_label]], parse_math=False)
            ax.set_title("Σύγκριση ομάδων")
            ax.set_xlabel(str(ranking_label or metric), parse_math=False)
            fig.tight_layout()
            chart = BytesIO()
            fig.savefig(chart, format="png", dpi=150, bbox_inches="tight")
            plt.close(fig)
            chart.seek(0)
            story.extend([Paragraph(f"Σύγκριση ανά {escape(str(comparison_label))}", styles["ReportHeading"]),
                          Image(chart, width=165*mm, height=82*mm)])

    trend = None
    if monthly_trend is not None:
        trend = monthly_trend.set_index("month")["value"] if not monthly_trend.empty else None
    elif date_column and sales_column:
        trend = data[[date_column, sales_column]].copy()
        trend[date_column] = pd.to_datetime(trend[date_column], errors="coerce")
        trend[sales_column] = pd.to_numeric(trend[sales_column], errors="coerce")
        trend = trend.dropna().set_index(date_column).resample("MS")[sales_column].sum()
    if trend is not None and not trend.empty:
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.plot(trend.index, trend.values, marker="o", color="#2385a5")
        ax.set_title("Μηνιαία τάση")
        ax.set_ylabel(ranking_label or "Πωλήσεις", parse_math=False)
        ax.tick_params(axis="x", rotation=35)
        fig.tight_layout()
        chart = BytesIO()
        fig.savefig(chart, format="png", dpi=150, bbox_inches="tight")
        plt.close(fig)
        chart.seek(0)
        story.extend([Paragraph("Μηνιαία τάση", styles["ReportHeading"]),
                      Image(chart, width=165*mm, height=75*mm)])

    story.extend([
        Spacer(1, 3*mm),
        Paragraph("Η αναφορά περιγράφει τα δεδομένα και τα φίλτρα που επιλέχθηκαν. Οι προτάσεις είναι ενδείξεις για περαιτέρω διερεύνηση, όχι αυτόματες επιχειρηματικές αποφάσεις.", styles["ReportBody"]),
    ])
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def chart_label(value, limit=34):
    label = " ".join(str(value).split())
    return label if len(label) <= limit else label[:limit - 1] + "…"
