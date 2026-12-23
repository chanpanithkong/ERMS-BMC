import io
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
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
