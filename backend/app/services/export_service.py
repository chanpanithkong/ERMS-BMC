import io
import os
import re
from datetime import datetime
from html import escape
from typing import Any, List, Optional
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _safe_ascii(text: Any) -> str:
    s = "" if text is None else str(text)
    return s


def _create_fpdf(orientation: str = "P", format_spec: Any = "A4") -> tuple[FPDF, str]:
    pdf = FPDF(orientation=orientation, unit="mm", format=format_spec)
    pdf.set_auto_page_break(auto=True, margin=12)
    font_name = "Helvetica"

    # Attempt to register Khmer/Unicode TrueType font if bundled or present on OS
    candidate_fonts = [
        os.path.join(os.path.dirname(__file__), "..", "assets", "NotoSansKhmer-Regular.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansKhmer-Regular.ttf",
        "C:/Windows/Fonts/LeelawUI.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for fpath in candidate_fonts:
        if os.path.exists(fpath):
            try:
                pdf.add_font("UniFont", "", fpath, uni=True)
                pdf.add_font("UniFont", "B", fpath, uni=True)
                font_name = "UniFont"
                break
            except Exception:
                continue
    return pdf, font_name


def _write_text(pdf: FPDF, font_name: str, text: str) -> str:
    if font_name == "Helvetica":
        return text.encode("latin-1", "replace").decode("latin-1")
    return text


def render_document_pdf(
    *,
    title: str,
    subtitle: str,
    org_name: str,
    org_info: str,
    meta_lines: List[tuple[str, str]],
    headers: List[str],
    rows: List[List[str]],
    totals: List[tuple[str, str]],
    footer_note: str = "Thank you.",
    paper_size: str = "A4",
) -> bytes:
    """Render A4 or 80mm thermal PDF using WeasyPrint when available, else FPDF2 Unicode engine."""
    try:
        import weasyprint  # type: ignore

        rows_html = "".join(
            "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows
        )
        headers_html = "".join(f"<th>{h}</th>" for h in headers)
        meta_html = "".join(f"<div><strong>{k}:</strong> {v}</div>" for k, v in meta_lines)
        totals_html = "".join(f"<div class='tot'><span>{k}</span><span>{v}</span></div>" for k, v in totals)
        width_css = "80mm" if paper_size.upper() == "80MM" else ("148mm" if paper_size.upper() == "A5" else "210mm")
        html = f"""
        <html><head><meta charset="utf-8"><style>
        @page {{ size: {width_css} auto; margin: 10mm; }}
        body {{ font-family: 'Noto Sans Khmer', 'Inter', sans-serif; font-size: 11px; color: #1e293b; }}
        h1 {{ font-size: 16px; margin: 0; color: #0f172a; }}
        .sub {{ color: #475569; margin-bottom: 10px; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
        th, td {{ border: 1px solid #cbd5e1; padding: 5px; text-align: left; }}
        th {{ background: #f1f5f9; }}
        .tot {{ display: flex; justify-content: space-between; font-weight: bold; margin-top: 4px; }}
        </style></head><body>
        <h1>{org_name}</h1>
        <div class="sub">{org_info}</div>
        <h2>{title} — {subtitle}</h2>
        {meta_html}
        <table><thead><tr>{headers_html}</tr></thead><tbody>{rows_html}</tbody></table>
        <div style="margin-top:12px">{totals_html}</div>
        <p style="margin-top:18px;font-size:10px;color:#64748b">{footer_note}</p>
        </body></html>
        """
        return weasyprint.HTML(string=html).write_pdf()
    except Exception:
        pass

    fmt = (80, 220) if paper_size.upper() == "80MM" else ("A5" if paper_size.upper() == "A5" else "A4")
    pdf, font_name = _create_fpdf("P", fmt)
    pdf.add_page()
    usable_w = 64 if paper_size.upper() == "80MM" else (128 if paper_size.upper() == "A5" else 186)

    pdf.set_font(font_name, "B", 12 if paper_size.upper() == "80MM" else 15)
    pdf.cell(usable_w, 7, _write_text(pdf, font_name, org_name), ln=True)
    pdf.set_font(font_name, "", 8 if paper_size.upper() == "80MM" else 9)
    pdf.multi_cell(usable_w, 4.5, _write_text(pdf, font_name, org_info))
    pdf.ln(2)

    pdf.set_font(font_name, "B", 10 if paper_size.upper() == "80MM" else 12)
    pdf.cell(usable_w, 6, _write_text(pdf, font_name, f"{title} ({subtitle})"), ln=True)
    pdf.set_font(font_name, "", 8.5 if paper_size.upper() == "80MM" else 9.5)
    for k, v in meta_lines:
        pdf.cell(usable_w, 5, _write_text(pdf, font_name, f"{k}: {v}"), ln=True)
    pdf.ln(2)

    col_count = max(len(headers), 1)
    col_w = usable_w / col_count
    pdf.set_fill_color(241, 245, 249)
    pdf.set_font(font_name, "B", 7.5 if paper_size.upper() == "80MM" else 9)
    for h in headers:
        pdf.cell(col_w, 6, _write_text(pdf, font_name, str(h)[:24]), border=1, fill=True)
    pdf.ln()

    pdf.set_font(font_name, "", 7.5 if paper_size.upper() == "80MM" else 8.5)
    for r in rows:
        for cell_val in r:
            pdf.cell(col_w, 6, _write_text(pdf, font_name, str(cell_val)[:26]), border=1)
        pdf.ln()

    pdf.ln(3)
    pdf.set_font(font_name, "B", 8.5 if paper_size.upper() == "80MM" else 10)
    for k, v in totals:
        pdf.cell(usable_w, 5.5, _write_text(pdf, font_name, f"{k}: {v}"), ln=True, align="R")

    pdf.ln(4)
    pdf.set_font(font_name, "", 8)
    pdf.multi_cell(usable_w, 4.5, _write_text(pdf, font_name, f"{footer_note} | Generated: {datetime.now().strftime('%d/%m/%Y %H:%M')}"))
    out = pdf.output(dest="S")
    if isinstance(out, str):
        return out.encode("latin-1")
    return bytes(out)


def render_excel_workbook(
    *,
    sheet_title: str,
    headers: List[str],
    rows: List[List[Any]],
    currency_cols: Optional[List[int]] = None,
    khr_cols: Optional[List[int]] = None,
) -> bytes:
    """INT-002: Styled OpenPyXL workbook export with USD/KHR number formats."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    c_cols = set(currency_cols or [])
    k_cols = set(khr_cols or [])
    for r_idx, row in enumerate(rows, start=2):
        ws.append(row)
        for c_idx in range(1, len(row) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            if (c_idx - 1) in c_cols:
                cell.number_format = "$#,##0.00"
            elif (c_idx - 1) in k_cols:
                cell.number_format = "#,##0"

    for col_idx in range(1, len(headers) + 1):
        col_letter = get_column_letter(col_idx)
        max_len = max([len(str(ws.cell(row=r, column=col_idx).value or "")) for r in range(1, len(rows) + 2)], default=12)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


# A document is a list of blocks: ("title"|"heading"|"text", str), ("table", headers, rows, {widths, right}),
# ("facts"|"totals", [(label, value)]), ("signatures", [labels])
Block = tuple
PAGES = {"A4": "A4", "A4L": "A4 landscape", "80MM": "80mm 297mm"}


def _blocks_html(blocks: List[Block], footer: str, watermark: str, size: str = "A4") -> str:
    parts = []
    for b in blocks:
        if b[0] == "table":
            style = b[3] if len(b) > 3 else {}
            side = [" class='r'" if i in style.get("right", ()) else "" for i in range(len(b[1]))]
            cols = "<colgroup>" + "".join(f"<col style='width:{w}%'>" for w in style["widths"]) + "</colgroup>" if style.get("widths") else ""
            head = "".join(f"<th{side[i]}>{escape(str(h))}</th>" for i, h in enumerate(b[1]))
            body = "".join("<tr>" + "".join(f"<td{side[i]}>{escape(str(c))}</td>" for i, c in enumerate(r)) + "</tr>" for r in b[2])
            parts.append(f"<table>{cols}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
        elif b[0] == "facts":
            parts.append("<div class='facts'>" + "".join(f"<div><b>{escape(k)}:</b> {escape(v)}</div>" for k, v in b[1]) + "</div>")
        elif b[0] == "totals":
            parts.append("<div class='totals'>" + "".join(f"<div><span>{escape(k)}</span><span>{escape(v)}</span></div>" for k, v in b[1]) + "</div>")
        elif b[0] == "signatures":
            parts.append("<div class='signs'>" + "".join(f"<div><div class='line'></div>{escape(x)}</div>" for x in b[1]) + "</div>")
        else:
            tag = {"title": "h1", "heading": "h2"}.get(b[0], "p")
            parts.append(f"<{tag}>{escape(b[1])}</{tag}>")
    mark = f"<div class='mark'>{escape(watermark)}</div>" if watermark else ""
    footer_css = re.sub(r'[<>\\]', '', footer).replace('"', "").replace("\n", " ")
    return f"""<html><head><meta charset="utf-8"><style>
    @page {{ size: {PAGES[size]}; margin: {'4mm' if size == '80MM' else '18mm 16mm 20mm'}; @bottom-left {{ content: "{footer_css}"; font: 8px 'Noto Sans Khmer', sans-serif; color: #64748b; }} @bottom-right {{ content: counter(page) " / " counter(pages); font-size: 8px; color: #64748b; }} }}
    body {{ font-family: 'Noto Sans Khmer', 'Inter', sans-serif; font-size: 10.5px; line-height: 1.7; color: #1e293b; }}
    h1 {{ font-size: 17px; text-align: center; margin: 0 0 10px; }} h2 {{ font-size: 12px; margin: 12px 0 2px; break-after: avoid; }} p {{ margin: 3px 0; white-space: pre-wrap; }}
    table {{ width: 100%; border-collapse: collapse; margin: 6px 0; }} th, td {{ border: 1px solid #cbd5e1; padding: 4px 6px; text-align: left; }} th {{ background: #f1f5f9; }} tr {{ break-inside: avoid; }}
    .r {{ text-align: right; }} .facts {{ columns: {1 if size == '80MM' else 2}; margin: 6px 0; }} .totals {{ margin: 6px 0 6px auto; width: {'100%' if size == '80MM' else '60%'}; }} .totals > div {{ display: flex; justify-content: space-between; padding: 2px 0; border-bottom: 1px solid #e2e8f0; }}
    .signs {{ display: flex; gap: 40px; margin-top: 60px; break-inside: avoid; }} .signs > div {{ flex: 1; text-align: center; }} .line {{ border-top: 1px solid #334155; margin-bottom: 4px; }}
    .mark {{ position: fixed; top: 45%; left: 0; right: 0; text-align: center; font-size: 60px; color: #e2e8f0; transform: rotate(-30deg); z-index: -1; }}
    </style></head><body>{mark}{''.join(parts)}</body></html>"""


def render_blocks_pdf(blocks: List[Block], footer: str = "", watermark: str = "", size: str = "A4") -> bytes:
    """A4 (A4L: landscape) text document (agreements, inspection reports, reports). WeasyPrint when installed, else fpdf2 with text shaping for Khmer."""
    try:
        import weasyprint  # type: ignore
    except Exception:  # not installed, or its system libraries are missing
        weasyprint = None
    if weasyprint:
        return weasyprint.HTML(string=_blocks_html(blocks, footer, watermark, size)).write_pdf()

    narrow = size == "80MM"
    pdf, font = _create_fpdf("L" if size == "A4L" else "P", (80, 297) if narrow else "A4")

    def shape(*values: str) -> None:
        """Name the script: a line that starts with Latin text or a digit would otherwise lose its Khmer subscripts."""
        if font != "Helvetica":
            khmer = any("\u1780" <= ch <= "\u17ff" for v in values for ch in str(v))
            try:
                pdf.set_text_shaping(True, script="Khmr" if khmer else "Latn", direction="ltr")
            except Exception:  # uharfbuzz missing: Latin text stays correct
                pass

    def text(value: str) -> str:
        shape(value)
        return _write_text(pdf, font, str(value))

    pdf.set_margins(4, 5, 4) if narrow else pdf.set_margins(16, 16, 16)
    pdf.add_page()
    if watermark:
        pdf.set_font(font, "B", 11)
        pdf.set_text_color(190, 60, 60)
        pdf.multi_cell(0, 7, text(watermark), align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(30, 41, 59)
    for b in blocks:
        if b[0] == "title":
            pdf.set_font(font, "B", 15)
            pdf.multi_cell(0, 9, text(b[1]), align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        elif b[0] == "heading":
            pdf.ln(1.5)
            pdf.set_font(font, "B", 11)
            pdf.multi_cell(0, 6.5, text(b[1]), new_x="LMARGIN", new_y="NEXT")
        elif b[0] == "text":
            pdf.set_font(font, "", 9.5)
            pdf.multi_cell(0, 5.6, text(b[1]), new_x="LMARGIN", new_y="NEXT")
        elif b[0] == "table":
            pdf.set_font(font, "", 7 if narrow else 8.5)
            pdf.ln(1)
            style = b[3] if len(b) > 3 else {}
            align = tuple("RIGHT" if i in style.get("right", ()) else "LEFT" for i in range(len(b[1])))
            with pdf.table(line_height=4.2 if narrow else 5.2, text_align=align, col_widths=style.get("widths")) as table:
                for r in [b[1], *b[2]]:
                    cells = table.row()
                    for c in r:
                        cells.cell(text(c))
                shape(*(c for r in [b[1], *b[2]] for c in r))  # the cells are drawn when the table closes
            pdf.ln(2)
        elif b[0] in ("facts", "totals"):
            pdf.set_font(font, "", 7.5 if narrow else 9.5)
            height, half = (4.4 if narrow else 5.6), pdf.epw / 2
            if b[0] == "totals":
                left = 0 if narrow else pdf.epw * 0.35
                for k, v in b[1]:
                    y = pdf.get_y()
                    pdf.set_x(pdf.l_margin + left)
                    pdf.multi_cell((pdf.epw - left) * 0.68, height, text(k), new_x="LMARGIN", new_y="NEXT")
                    end = pdf.get_y()
                    pdf.set_xy(pdf.l_margin + left + (pdf.epw - left) * 0.68, y if end > y else end - height)
                    pdf.cell((pdf.epw - left) * 0.32, height, text(v), align="R")
                    pdf.set_y(end)
                pdf.ln(1.5)
            elif narrow:
                for k, v in b[1]:
                    pdf.multi_cell(0, height, text(f"{k}: {v}"), new_x="LMARGIN", new_y="NEXT")
            else:  # two columns
                for i in range(0, len(b[1]), 2):
                    y, low = pdf.get_y(), 0.0
                    for n, (k, v) in enumerate(b[1][i:i + 2]):
                        pdf.set_xy(pdf.l_margin + n * half, y)
                        pdf.multi_cell(half - 3, height, text(f"{k}: {v}"), align="L", new_x="LMARGIN", new_y="NEXT")
                        low = max(low, pdf.get_y())
                    pdf.set_y(low)
        elif b[0] == "signatures":
            if pdf.will_page_break(45):
                pdf.add_page()
            pdf.ln(26)
            pdf.set_font(font, "", 9.5)
            y, width = pdf.get_y(), pdf.epw / max(len(b[1]), 1)
            for i, label in enumerate(b[1]):
                x = pdf.l_margin + i * width
                pdf.line(x + 6, y, x + width - 6, y)
                pdf.set_xy(x, y + 1)
                pdf.multi_cell(width, 5.5, text(label), align="C")
            pdf.set_x(pdf.l_margin)
    if footer:
        pdf.ln(4)
        pdf.set_font(font, "", 7.5)
        pdf.multi_cell(0, 4.5, text(footer), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
