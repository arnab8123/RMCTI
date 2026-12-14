"""Monthly management narrative and report file rendering for the admin portal."""
import csv
import io
import json
import re
import time
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from textwrap import wrap

INSTITUTE = "Ratna's Modern Computer Training Institute"
TITLE = "Monthly Institute Report"
SCOPE = (
    "Fees cover the selected fee month, including payments posted on other dates.",
    "Attendance, complaints and enquiries cover the selected month. Registers show current records.",
)
TOPICS = {
    "finance": "Fees and collections",
    "attendance": "Attendance",
    "operations": "Institute activity",
    "follow_up": "Management priorities",
}
ATTRIBUTION = re.compile(
    r"\b(?:AI|Gemini|LLM|artificial intelligence|language model|automated analysis)\b", re.I
)
CURRENCY = {"fee_collected", "fee_discounts", "fee_credited", "pending_fees", "partial_balance", "late_fines"}
MONEY_FORMAT = '"₹"#,##0.00;[Red]-"₹"#,##0.00'
METRICS = (
    ("fee_collected", "Fees received"), ("fee_discounts", "Discounts and waivers"),
    ("fee_credited", "Total credited"), ("pending_fees", "Outstanding fees"),
    ("partial_balance", "Partial payment balance"), ("late_fines", "Late fines on pending balances"),
    ("payments_count", "Fee transactions"), ("paid_students", "Students paid in full"),
    ("pending_students", "Students with outstanding fees"),
    ("attendance_present", "Present marks"), ("attendance_absent", "Absent marks"),
    ("attendance_percent", "Attendance rate"),
    ("complaints", "Complaints received"), ("open_complaints", "Unresolved complaints received"),
    ("enquiries", "Website enquiries received"), ("new_enquiries", "New enquiries to review"),
    ("active_students", "Currently active students"), ("active_teachers", "Currently active teachers"),
    ("active_classes", "Currently active classes"),
)
KEY_FIGURES = ("fee_collected", "pending_fees", "attendance_percent", "active_students")
# Each column describes the database field, label and preferred workbook width.
REGISTERS = (
    ("Fee Transactions", "payments", (("date", "Payment date (IST)", 22), ("receipt", "Receipt no.", 20),
        ("student", "Student", 26), ("student_id", "Student ID", 16), ("amount", "Amount (INR)", 18),
        ("discount", "Waiver (INR)", 17), ("method", "Method", 16))),
    ("Attendance", "attendance_records", (("date", "Attendance date", 18), ("student", "Student", 26),
        ("student_id", "Student ID", 16), ("course", "Course", 30), ("batch", "Batch", 14),
        ("subject", "Subject", 24), ("status", "Status", 13))),
    ("Complaints", "complaints", (("date", "Complaint date", 18), ("student", "Student", 25),
        ("student_id", "Student ID", 16), ("subject", "Subject", 24), ("description", "Details", 55),
        ("status", "Status", 14))),
    ("Website Enquiries", "enquiries", (("date", "Received at (IST)", 22), ("name", "Name", 24),
        ("phone", "Phone", 20), ("status", "Status", 14), ("message", "Message", 58))),
    ("Student Register", "students", (("student_id", "Student ID", 16), ("name", "Student", 26),
        ("status", "Status", 14), ("admission_date", "Admission date", 18), ("courses", "Current courses", 54))),
    ("Teacher Register", "teachers", (("teacher_id", "Teacher ID", 16), ("name", "Teacher", 26),
        ("status", "Status", 14), ("qualification", "Qualification", 34), ("weekly_classes", "Class allocations", 20))),
    ("Class Register", "classes", (("course", "Course", 26), ("batch", "Batch", 15), ("subject", "Subject", 24),
        ("status", "Status", 14), ("course_type", "Course type", 17), ("active_students", "Active students", 17),
        ("active_teachers", "Active teachers", 17))),
)
SNAPSHOTS = {"students", "teachers", "classes"}


@lru_cache(maxsize=48)
def generate_narrative(facts_json):
    """Cache successful results by their complete input. Provider failures can be retried."""
    from .assistant import gemini_generate

    schema = {
        "type": "OBJECT",
        "properties": {key: {"type": "STRING"} for key in TOPICS},
        "required": list(TOPICS),
    }
    response = gemini_generate(
        [{"role": "user", "parts": [{"text": facts_json}]}],
        "Write four sections for an institute's monthly management report: finance, attendance, "
        "operations and follow-up. Each value is one plain-text paragraph of at most 45 words. "
        "Use only the supplied figures and make the follow-up specific to the actual figures. "
        "Cash received and total credited are different. Current active counts are a snapshot. "
        "A missing attendance rate means there are no marks. Mention no tools, provider, or generation method. "
        "Use English, with no markdown, headings or invented trends, names or targets.",
        deadline=time.monotonic() + 15,
        generation_options={"responseMimeType": "application/json", "responseSchema": schema, "maxOutputTokens": 900},
    )
    candidates = response.get("candidates") or []
    parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
    result = json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))
    narratives = []
    for key, title in TOPICS.items():
        value = " ".join(result[key].split())
        if not value or len(value) > 520 or ATTRIBUTION.search(value):
            raise ValueError("Invalid management narrative")
        narratives.append((title, value))
    return tuple(narratives)


def factual_narrative(facts):
    attendance = facts["attendance_percent"]
    finance = (
        f"Fees received totalled ₹{facts['fee_collected']:,.2f} across {facts['payments_count']} transactions. "
        f"Outstanding fees are ₹{facts['pending_fees']:,.2f} across {facts['pending_students']} students."
    )
    attendance_note = (
        "No attendance marks were recorded for this period." if attendance is None else
        f"Attendance was {attendance:g}%, with {facts['attendance_present']} present "
        f"and {facts['attendance_absent']} absent marks."
    )
    operations = (
        f"The month recorded {facts['complaints']} complaints and {facts['enquiries']} website enquiries. "
        f"The current register has {facts['active_students']} active students and {facts['active_classes']} active classes."
    )
    priorities = []
    if facts["pending_students"]:
        priorities.append("Review outstanding student balances.")
    if facts["open_complaints"] or facts["new_enquiries"]:
        priorities.append(f"Review {facts['open_complaints']} unresolved complaints and {facts['new_enquiries']} new enquiries.")
    if attendance is None:
        priorities.append("Check whether attendance registers have been entered for this month.")
    follow_up = " ".join(priorities) or "Reconcile the fee and attendance registers at the next monthly review."
    return tuple(zip(TOPICS.values(), (finance, attendance_note, operations, follow_up)))


def period_label(month):
    return date.fromisoformat(f"{month}-01").strftime("%B %Y")


def figures(payload):
    totals = payload["totals"]
    return [(key, label, totals[key]) for key, label in METRICS if key in totals]


def display_metric(key, value):
    if value is None:
        return "Not recorded"
    if key in CURRENCY:
        return f"₹{value:,.2f}"
    if key == "attendance_percent":
        return f"{value:g}%"
    return f"{value:,}"


def _spreadsheet_text(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def export_csv(payload):
    """Use section-specific headings so the report opens like a register, with rectangular rows."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    width = max(len(columns) for _, _, columns in REGISTERS)

    def row(*values):
        writer.writerow([_spreadsheet_text(value) for value in values] + [""] * (width - len(values)))

    row(INSTITUTE)
    row(TITLE, period_label(payload["month"]))
    row()
    row("Management overview")
    row("Topic", "Findings")
    for title, finding in payload["overview_sections"]:
        row(title, finding)
    row()
    row("Monthly figures")
    row("Metric", "Value", "Unit")
    for key, label, value in figures(payload):
        unit = "INR" if key in CURRENCY else "%" if key == "attendance_percent" else "Count"
        row(label, "Not recorded" if value is None else value, unit)
    row()
    for note in SCOPE:
        row("Scope", note)
    for title, source, columns in REGISTERS:
        row()
        row(title, "Current register" if source in SNAPSHOTS else period_label(payload["month"]))
        row(*(label for _, label, _ in columns))
        for record in payload[source]:
            row(*(record.get(key) for key, _, _ in columns))
        if not payload[source]:
            row("No records")
    return io.BytesIO(output.getvalue().encode("utf-8-sig"))


def export_excel(payload):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    navy, teal, soft, ink = "18354A", "16696B", "EFF6F6", "213646"
    workbook = Workbook()
    workbook.properties.creator = INSTITUTE
    workbook.properties.title = f"{TITLE} | {period_label(payload['month'])}"

    def text_value(value):
        if isinstance(value, str):
            return _spreadsheet_text(ILLEGAL_CHARACTERS_RE.sub("", value))[:32767]
        return value

    def merged(ws, row, first, last, value, size=11, bold=False, color=ink, fill=None):
        ws.merge_cells(start_row=row, start_column=first, end_row=row, end_column=last)
        cell = ws.cell(row, first, text_value(value))
        cell.font = Font(name="Aptos", size=size, color=color, bold=bold)
        cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
        if fill:
            for column in range(first, last + 1):
                ws.cell(row, column).fill = PatternFill("solid", fgColor=fill)
        return cell

    def setup(ws, heading, widths, subtitle):
        for index, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(index)].width = width
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.oddFooter.right.text = "Page &P"
        merged(ws, 2, 1, len(widths), heading, 19, True, "FFFFFF", navy)
        ws.row_dimensions[2].height = 32
        merged(ws, 3, 1, len(widths), subtitle, 10, False, teal, soft)
        ws.row_dimensions[3].height = 24

    def section(ws, row, end, label):
        merged(ws, row, 1, end, label, bold=True, color="FFFFFF", fill=teal)
        ws.row_dimensions[row].height = 23

    def table(ws, headers, rows, name, widths):
        for index, label in enumerate(headers, 1):
            cell = ws.cell(5, index, label)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=teal)
        ws.row_dimensions[5].height = 22
        ws.freeze_panes = "A6"
        ws.print_title_rows = "1:5"
        for row_index, values in enumerate(rows, 6):
            lines = 1
            for col, value in enumerate(values, 1):
                cell = ws.cell(row_index, col, text_value(value))
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if isinstance(value, str):
                    lines = max(lines, sum(max(1, len(wrap(line, max(8, int(widths[col - 1] * .86)))))
                                           for line in value.splitlines()))
            ws.row_dimensions[row_index].height = min(400, 16 * lines + 3)
        if ws.max_row >= 6:
            excel_table = Table(displayName=name, ref=f"A5:{get_column_letter(len(headers))}{ws.max_row}")
            excel_table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            ws.add_table(excel_table)
        else:
            merged(ws, 6, 1, len(widths), "No records", color=teal)

    month = period_label(payload["month"])
    overview = workbook.active
    overview.title = "Management Overview"
    setup(overview, TITLE, (25, 25, 25, 25), f"{INSTITUTE}  |  {month}")
    overview.sheet_properties.tabColor = teal
    section(overview, 5, 4, "Key figures")
    for idx, key in enumerate(KEY_FIGURES, 1):
        value = payload["totals"][key]
        metric = "Not recorded" if value is None else value / 100 if key == "attendance_percent" else value
        for rn, value, size in ((6, dict(METRICS)[key], 10), (7, metric, 16)):
            cell = overview.cell(rn, idx, value)
            cell.font = Font(name="Aptos", size=size, bold=True, color=navy)
            cell.fill = PatternFill("solid", fgColor=soft)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if key in CURRENCY:
            cell.number_format = MONEY_FORMAT
        elif key == "attendance_percent":
            cell.number_format = "0.0%"
    overview.row_dimensions[6].height = 28
    overview.row_dimensions[7].height = 30
    section(overview, 9, 4, "Management findings")
    for row_number, (topic, finding) in enumerate(payload["overview_sections"], 10):
        label = overview.cell(row_number, 1, topic)
        label.font = Font(name="Aptos", size=11, bold=True, color=teal)
        label.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
        merged(overview, row_number, 2, 4, finding, fill=soft)
        overview.row_dimensions[row_number].height = max(31, 16 * len(wrap(finding, 62)) + 9)
    section(overview, 15, 4, "Report scope")
    for row_number, note in enumerate(SCOPE, 16):
        merged(overview, row_number, 1, 4, note, size=10)
        overview.row_dimensions[row_number].height = 28
    overview.print_area = "A1:D17"
    overview.page_setup.fitToHeight = 1

    widths = (45, 23, 16)
    summary = workbook.create_sheet("Monthly Figures")
    setup(summary, "Monthly Figures", widths, month)
    metrics = figures(payload)
    table(summary, ("Metric", "Value", "Unit"), (
        (label, value if value is not None else "Not recorded",
         "INR" if key in CURRENCY else "%" if key == "attendance_percent" else "Count")
        for key, label, value in metrics
    ), "MonthlyFigures", widths)
    for row_number, (key, _, value) in enumerate(metrics, 6):
        if key in CURRENCY:
            summary.cell(row_number, 2).number_format = MONEY_FORMAT
        elif key == "attendance_percent" and value is not None:
            summary.cell(row_number, 2, value / 100).number_format = "0.0%"

    date_fields = {"date", "admission_date"}
    for index, (title, source, columns) in enumerate(REGISTERS, 1):
        sheet = workbook.create_sheet(title)
        widths = tuple(width for _, _, width in columns)
        setup(sheet, title, widths, "Current register" if source in SNAPSHOTS else month)

        def values():
            for record in payload[source]:
                row = []
                for key, _, _ in columns:
                    value = record.get(key)
                    if key in date_fields and value:
                        value = datetime.fromisoformat(value) if len(value) > 10 else date.fromisoformat(value)
                    row.append(value)
                yield row

        table(sheet, [label for _, label, _ in columns], values(), f"Register{index}", widths)
        for col, (key, _, _) in enumerate(columns, 1):
            for row_number in range(6, 6 + len(payload[source])):
                cell = sheet.cell(row_number, col)
                if isinstance(cell.value, datetime):
                    cell.number_format = "dd mmm yyyy, hh:mm"
                elif isinstance(cell.value, date):
                    cell.number_format = "dd mmm yyyy"
                elif key in {"amount", "discount"}:
                    cell.number_format = MONEY_FORMAT

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def export_pdf(payload):
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    navy, teal, soft, ink = map(colors.HexColor, ("#18354A", "#16696B", "#EFF6F6", "#213646"))
    font = "RMCTIReport"
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font, str(Path(__file__).parent / "fonts" / "NotoSansBengali.ttf")))
    month = period_label(payload["month"])
    output = io.BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=landscape(A4), leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=17 * mm, bottomMargin=15 * mm, title=f"{TITLE} | {month}", author=INSTITUTE,
    )
    width = document.width - 12  # Allow for both frame paddings.
    base = ParagraphStyle("ReportText", fontName=font, fontSize=9, leading=13, textColor=ink, shaping=True)
    title = ParagraphStyle("ReportTitle", parent=base, fontSize=25, leading=32, textColor=navy)
    subtitle = ParagraphStyle("ReportSubtitle", parent=base, fontSize=10, textColor=teal)
    heading = ParagraphStyle("ReportHeading", parent=base, fontSize=13, leading=18, textColor=navy,
                             spaceBefore=14, spaceAfter=6, keepWithNext=True)
    cell = ParagraphStyle("ReportCell", parent=base, fontSize=8.5, leading=12)
    numeric = ParagraphStyle("ReportNumeric", parent=cell, alignment=TA_RIGHT)
    header = ParagraphStyle("ReportHeader", parent=cell, textColor=colors.white)

    def paragraph(value, style=base):
        clean = str(value if value is not None else "")
        clean = "".join(char for char in clean if char >= " " or char in "\n\t")
        return Paragraph(escape(clean).replace("\n", "<br/>"), style)

    def report_table(headers, rows, proportions, numeric_columns=(), caption=None):
        cells = [[paragraph(value, header) for value in headers]]
        cells += [[paragraph(value, numeric if index in numeric_columns else cell)
                   for index, value in enumerate(row)] for row in rows]
        header_row = int(caption is not None)
        if caption is not None:
            cells.insert(0, [paragraph(caption, subtitle)] + [""] * (len(headers) - 1))
        table = LongTable(cells, colWidths=[width * part / sum(proportions) for part in proportions],
                          repeatRows=header_row + 1, splitInRow=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, header_row), (-1, header_row), teal),
            ("ROWBACKGROUNDS", (0, header_row + 1), (-1, -1), [colors.white, soft]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, header_row), (-1, header_row), 0.5, teal),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        if caption is not None:
            table.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("TOPPADDING", (0, 0), (-1, 0), 10)]))
        return table

    story = [paragraph(INSTITUTE, subtitle), paragraph(TITLE, title), paragraph(month, subtitle),
             paragraph("Management overview", heading),
             report_table(("Area", "Findings and priorities"), payload["overview_sections"], (20, 80)),
             paragraph("Monthly figures", heading)]
    metrics = figures(payload)
    halves = (len(metrics) + 1) // 2
    summary_rows = []
    for index, (key, label, value) in enumerate(metrics[:halves]):
        record = [label, display_metric(key, value)]
        if index + halves < len(metrics):
            second_key, second_label, second_value = metrics[index + halves]
            record.extend((second_label, display_metric(second_key, second_value)))
        else:
            record.extend(("", ""))
        summary_rows.append(record)
    story.append(report_table(("Metric", "Value", "Metric", "Value"), summary_rows, (34, 16, 34, 16), (1, 3)))
    story.extend([Spacer(1, 9), *(paragraph(note, subtitle) for note in SCOPE)])

    for title_text, sections in (
        ("Monthly Activity", [reg for reg in REGISTERS if reg[1] not in SNAPSHOTS]),
        ("Current Institute Registers", [reg for reg in REGISTERS if reg[1] in SNAPSHOTS]),
    ):
        story.extend([PageBreak(), paragraph(title_text, title)])
        for name, source, columns in sections:
            records = payload[source]
            if not records:
                story.append(paragraph(name, heading))
                story.append(paragraph("No records", subtitle))
                continue
            rows = [
                [f"₹{record[key]:,.2f}" if key in {"amount", "discount"} and record.get(key) is not None
                 else record.get(key) for key, _, _ in columns]
                for record in records
            ]
            story.append(report_table(
                [label for _, label, _ in columns], rows, [w for _, _, w in columns],
                tuple(index for index, (key, _, _) in enumerate(columns)
                      if key in {"amount", "discount", "weekly_classes", "active_students", "active_teachers"}),
                caption=f"{name}  |  {len(records):,} {'record' if len(records) == 1 else 'records'}",
            ))

    def decorate(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(teal)
        canvas.setLineWidth(1)
        edge = 15 * mm
        page_width, page_height = doc.pagesize
        canvas.line(edge, page_height - 11 * mm, page_width - edge, page_height - 11 * mm)
        canvas.setFillColor(teal)
        canvas.setFont(font, 8)
        canvas.drawString(edge, 8 * mm, f"RMCTI  |  {month}")
        canvas.drawRightString(page_width - edge, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    output.seek(0)
    return output
