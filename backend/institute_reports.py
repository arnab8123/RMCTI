"""Monthly management narrative and report file rendering for the admin portal."""
import csv
import io
import json
import re
import time
from datetime import date
from functools import lru_cache
from pathlib import Path

INSTITUTE = "Ratna's Modern Computer Training Institute"
TITLE = "Monthly Institute Report"
SCOPE = (
    "Fees cover the selected fee month, including payments posted on other dates.",
    "Attendance, complaints and enquiries cover the selected month. Registers show current records.",
    "Unmarked attendance for ended scheduled classes counts as absent.",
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
    ("attendance_present", "Present"), ("attendance_absent", "Absent"),
    ("attendance_percent", "Attendance rate"),
    ("complaints", "Complaints received"), ("open_complaints", "Unresolved complaints received"),
    ("enquiries", "Website enquiries received"), ("new_enquiries", "New enquiries to review"),
    ("active_students", "Currently active students"), ("active_teachers", "Currently active teachers"),
    ("active_classes", "Currently active classes"),
)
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
        "Absences include unmarked attendance for ended scheduled classes. A missing rate means there is no attendance to count. "
        "Mention no tools, provider, or generation method. "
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
        "There was no attendance to count for this period." if attendance is None else
        f"Attendance was {attendance:g}%, with {facts['attendance_present']} present "
        f"and {facts['attendance_absent']} absent."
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


def _metric_unit(key):
    if key in CURRENCY:
        return "INR"
    return "%" if key == "attendance_percent" else "Count"


def _management_notes(payload):
    yield from payload["overview_sections"]
    yield ("Fee reporting period", SCOPE[0])
    yield ("Register scope", SCOPE[1])


def export_csv(payload):
    """Write a single importable table; the register column is the primary filter."""
    output = io.StringIO(newline="")
    fields = (
        "Register", "Report month", "Scope", "Date (IST)", "ID", "Name", "Reference",
        "Course", "Batch", "Subject", "Status", "Payment method",
        "Amount (INR)", "Waiver (INR)", "Phone", "Class allocations",
        "Active students", "Active teachers", "Metric or topic", "Value", "Unit", "Notes",
    )
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()

    def row(register, values, scope="Selected month"):
        writer.writerow({
            "Register": register, "Report month": payload["month"], "Scope": scope,
            **{key: _spreadsheet_text(value) for key, value in values.items()},
        })

    for key, label, value in figures(payload):
        row("Monthly Summary", {
            "Metric or topic": label, "Value": value, "Unit": _metric_unit(key),
            "Notes": "Not recorded" if value is None else "",
        }, scope="Current snapshot" if key in {"active_students", "active_teachers", "active_classes"} else "Selected month")
    for topic, finding in _management_notes(payload):
        row("Management Notes", {"Metric or topic": topic, "Notes": finding})
    column_map = {
        "date": "Date (IST)", "admission_date": "Date (IST)",
        "student_id": "ID", "teacher_id": "ID", "student": "Name", "name": "Name",
        "receipt": "Reference", "course": "Course", "batch": "Batch", "subject": "Subject",
        "status": "Status", "method": "Payment method", "amount": "Amount (INR)",
        "discount": "Waiver (INR)", "phone": "Phone", "weekly_classes": "Class allocations",
        "active_students": "Active students", "active_teachers": "Active teachers",
        "courses": "Course", "description": "Notes", "message": "Notes",
        "course_type": "Notes", "qualification": "Notes",
    }
    for title, source, columns in REGISTERS:
        if source in SNAPSHOTS:
            scope = "Current register"
        elif source == "payments":
            scope = "Selected fee month"
        else:
            scope = "Selected month"
        for record in payload[source]:
            row(title, {column_map[key]: record.get(key) for key, _, _ in columns}, scope)
    return io.BytesIO(output.getvalue().encode("utf-8-sig"))


def export_excel(payload):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.utils import get_column_letter

    worksheets = (
        ("Courses", "courses", ("Course ID", "Course", "Batch", "Subject", "Room", "Fee type", "Monthly fee (INR)",
                                 "Student capacity", "Current status", "Students recorded", "Teachers assigned",
                                 "Sessions marked", "Present marks", "Absent marks")),
        ("Students", "students", ("Student ID", "Student name", "Admission date", "School", "Current status",
                                   "Courses recorded", "Present marks", "Absent marks")),
        ("Teachers", "teachers", ("Teacher ID", "Teacher name", "Joining date", "Qualification", "Experience",
                                   "Current status", "Courses assigned", "Attendance entries marked")),
        ("Attendance", "attendance", ("Student name", "Student ID", "Attendance percentage")),
        ("Course Enrolments", "enrolments", ("Course ID", "Course", "Batch", "Subject", "Student ID", "Student name",
                                             "Enrolment date", "Completion date", "Enrolment status")),
        ("Teaching Assignments", "teaching_assignments", ("Course ID", "Course", "Batch", "Subject", "Teacher ID",
                                                           "Teacher name", "Scheduled weekday", "Start time", "End time",
                                                           "Room", "Assignment created", "Current status")),
        ("Payments", "payments", ("Payment date (IST)", "Payment time (IST)", "Fee month", "Student ID",
                                  "Student name", "Amount received (INR)", "Waiver (INR)", "Method",
                                  "Receipt number", "Receipt issued at (IST)")),
        ("Admissions", "admissions", ("Admission date", "Student ID", "Student name")),
        ("Course Completions", "completions", ("Completion date", "Student ID", "Student name",
                                                "Course ID", "Course", "Batch", "Subject")),
        ("Teacher Joinings", "teacher_joinings", ("Joining date", "Teacher ID", "Teacher name", "Qualification")),
        ("Complaints", "complaints", ("Complaint date", "Complaint ID", "Student ID", "Course", "Batch", "Current status")),
        ("Website Enquiries", "enquiries", ("Received date and time (IST)", "Enquiry ID", "Current status")),
    )
    workbook = Workbook(write_only=True, iso_dates=True)
    workbook.properties.creator = INSTITUTE
    workbook.properties.title = f"{TITLE} | {period_label(payload['month'])}"

    def plain_row(sheet, key, row):
        values = [_spreadsheet_text(ILLEGAL_CHARACTERS_RE.sub("", value)) if isinstance(value, str) else value
                  for value in row]
        if key == "attendance" and isinstance(values[2], (int, float)):
            percentage = WriteOnlyCell(sheet, value=values[2])
            percentage.number_format = "0.0%"
            values[2] = percentage
        return values

    def column_widths(headers, sample):
        for column, header in enumerate(headers, 1):
            longest = max((len(str(row[column - 1])) for row in sample if row[column - 1] is not None), default=0)
            yield column, max(13, min(45, max(len(header), longest) + 3))

    all_records = workbook.create_sheet("All Monthly Records")
    widths = {}
    for _, key, headers in worksheets:
        for column, width in column_widths(headers, payload[key][:150]):
            widths[column] = max(widths.get(column, 0), width)
    for column, width in widths.items():
        all_records.column_dimensions[get_column_letter(column)].width = width
    all_records.append(("Reporting month", payload["month"]))
    all_records.append(("Section", "Records", "Section begins at row"))
    section_row = len(worksheets) + 4
    for title, key, _ in worksheets:
        count = len(payload[key])
        all_records.append((title, count, section_row))
        section_row += max(count, 1) + 3
    all_records.append(())
    for title, key, headers in worksheets:
        all_records.append((title,))
        all_records.append(headers)
        if payload[key]:
            for row in payload[key]:
                all_records.append(plain_row(all_records, key, row))
        else:
            all_records.append(("No records for this month",))
        all_records.append(())

    for title, key, headers in worksheets:
        sheet = workbook.create_sheet(title)
        for column, width in column_widths(headers, payload[key][:150]):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.append(headers)
        for row in payload[key]:
            sheet.append(plain_row(sheet, key, row))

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
    from reportlab.platypus import Image, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    navy, blue, gold, soft, ink = map(colors.HexColor, ("#0B1A30", "#004B87", "#9E6429", "#F0F4F8", "#202124"))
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
    subtitle = ParagraphStyle("ReportSubtitle", parent=base, fontSize=10, textColor=blue)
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
            ("BACKGROUND", (0, header_row), (-1, header_row), blue),
            ("ROWBACKGROUNDS", (0, header_row + 1), (-1, -1), [colors.white, soft]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, header_row), (-1, header_row), 0.5, blue),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        if caption is not None:
            table.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("TOPPADDING", (0, 0), (-1, 0), 10)]))
        return table

    logo_file = Path(__file__).resolve().parents[1] / "frontend" / "asset" / "rmcti-logo-128.webp"
    brand_header = Table([[
        Image(str(logo_file), width=20 * mm, height=20 * mm, kind="proportional"),
        [paragraph(INSTITUTE, subtitle), paragraph(TITLE, title), paragraph(month, subtitle)],
    ]], colWidths=(26 * mm, width - 26 * mm), hAlign="LEFT")
    brand_header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story = [brand_header,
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
        edge = 15 * mm
        page_width, page_height = doc.pagesize
        canvas.setFillColor(navy)
        canvas.rect(edge, page_height - 11 * mm, page_width - 2 * edge, 1.5, fill=1, stroke=0)
        canvas.setFillColor(gold)
        canvas.rect(edge, page_height - 11 * mm, 23 * mm, 1.5, fill=1, stroke=0)
        canvas.setFillColor(blue)
        canvas.setFont(font, 8)
        canvas.drawString(edge, 8 * mm, f"RMCTI  |  {month}")
        canvas.drawRightString(page_width - edge, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    output.seek(0)
    return output
