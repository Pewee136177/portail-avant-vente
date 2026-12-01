from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer


def eur(value):
    if value is None:
        return "À compléter"
    return f"{Decimal(value):,.2f}".replace(",", " ").replace(".", ",") + " €"


def render_offer(case, quote, day):
    s = quote.snapshot
    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=24 * mm,
        bottomMargin=20 * mm,
        title=f"Proposition {case.ref} V{quote.number}",
        author="Portail avant-vente",
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "courant", parent=styles["BodyText"], fontName="Helvetica", fontSize=10.5, leading=15
    )
    small = ParagraphStyle("tableau", parent=body, fontSize=9.5, leading=13)

    def para(text, style=body):
        return Paragraph(escape(str(text)), style)

    content = [
        para("PROPOSITION COMMERCIALE", styles["Heading3"]),
        para(case.title, styles["Title"]),
        para(case.client, styles["Heading2"]),
        para(f"{case.ref}  /  Version {quote.number}  /  {day:%d/%m/%Y}"),
        Spacer(1, 9 * mm),
        para(s["service"], styles["Heading2"]),
    ]
    if s["demo"]:
        content.append(para("Simulation établie avec des tarifs de démonstration."))
    rows = [["Prestation", "Quantité", "Prix unitaire HT", "Total HT"]]
    for row in s["sales"]:
        rows.append(
            [
                para(row["label"], small),
                f"{row['qty']} {row['unit']}",
                eur(row["price"]),
                eur(row["amount"]),
            ]
        )
    rows.append(["Total HT", "", "", eur(s["price"])])
    table = Table(rows, colWidths=[67 * mm, 26 * mm, 36 * mm, 34 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#143e3b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e7f2ee")),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    content.extend(
        [
            Spacer(1, 3 * mm),
            table,
            Spacer(1, 6 * mm),
            para("Périmètre et hypothèses", styles["Heading2"]),
        ]
    )
    content.extend(para(note) for note in s["notes"])
    doc.build(content)
    return output.getvalue()
