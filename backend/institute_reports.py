"""Monthly management narrative and report file rendering for the admin portal."""
import csv
import io
import json
import re
import time
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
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
EXCEL_REGISTER_COLUMNS = {
    "students": (("course_count", "Active course count", 20),),
    "teachers": (("joining_date", "Joining date", 19), ("experience", "Experience", 24)),
    "classes": (("room", "Room", 17), ("capacity", "Student capacity", 20)),
}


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
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    workbook = Workbook()
    workbook.properties.creator = INSTITUTE
    workbook.properties.title = f"{TITLE} | {period_label(payload['month'])}"
    navy = "004B87"
    band = PatternFill("solid", fgColor="F0F4F8")
    body_font = Font(name="Aptos", size=11, color="202124")
    month = date.fromisoformat(f"{payload['month']}-01")

    def write_table(sheet, headers, widths, rows, name, formats):
        for column, (header, width) in enumerate(zip(headers, widths), 1):
            cell = sheet.cell(1, column, header)
            cell.font = Font(name="Aptos", size=11, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=navy)
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1)
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 31
        sheet.freeze_panes = "A2"
        sheet.sheet_view.showGridLines = False

        for row_index, values in enumerate(rows, 2):
            lines = 1
            for column, value in enumerate(values, 1):
                if isinstance(value, str):
                    value = _spreadsheet_text(ILLEGAL_CHARACTERS_RE.sub("", value))[:32767]
                    width = max(8, int(widths[column - 1] * .87))
                    lines = max(lines, sum(max(1, len(wrap(line, width))) for line in value.splitlines()))
                cell = sheet.cell(row_index, column, value)
                cell.font = body_font
                cell.alignment = Alignment(
                    horizontal="right" if isinstance(value, (int, float, Decimal)) else "left",
                    wrap_text=True, vertical="top", indent=1,
                )
                if row_index % 2 == 0:
                    cell.fill = band
                if column in formats:
                    cell.number_format = formats[column]
                elif isinstance(value, datetime):
                    cell.number_format = "dd mmm yyyy, hh:mm"
                elif isinstance(value, date):
                    cell.number_format = "dd mmm yyyy"
            sheet.row_dimensions[row_index].height = min(400, 15 * lines + 4)

        if sheet.max_row == 1:
            sheet.auto_filter.ref = sheet.dimensions
        else:
            table = Table(displayName=name, ref=sheet.dimensions)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            sheet.add_table(table)

    summary = workbook.active
    summary.title = "Monthly Summary"
    summary.sheet_properties.tabColor = navy
    metrics = figures(payload)
    write_table(summary, ("Report month", "Metric", "Value", "Unit", "Scope", "Notes"),
                (17, 42, 19, 12, 21, 24), (
        (month, label, value / 100 if key == "attendance_percent" and value is not None else value,
         _metric_unit(key),
         "Current snapshot" if key in {"active_students", "active_teachers", "active_classes"} else "Selected month",
         "Not recorded" if value is None else None)
        for key, label, value in metrics
    ), "MonthlySummary", {1: "mmm yyyy"})
    for row_number, (key, _, _) in enumerate(metrics, 2):
        if key in CURRENCY:
            summary.cell(row_number, 3).number_format = MONEY_FORMAT
        elif key == "attendance_percent":
            summary.cell(row_number, 3).number_format = "0.0%"

    overview = workbook.create_sheet("Management Notes")
    workbook_notes = [
        *_management_notes(payload),
        ("Fee balance scope", "Student Fee Balances includes billed students with any current status. "
         "Outstanding fees in Monthly Summary cover currently active students."),
        ("Attendance coverage", "The attendance tables show recorded marks for the selected month. "
         "They exclude classes and students with no recorded marks."),
    ]
    write_table(overview, ("Report month", "Topic", "Finding or action"), (17, 28, 86),
                ((month, topic, finding) for topic, finding in workbook_notes),
                "ManagementNotes", {1: "mmm yyyy"})

    def detail_sheet(title, table_name, headers, widths, rows, *, period_heading="Report month", formats=None):
        sheet = workbook.create_sheet(title)
        write_table(sheet, (period_heading, *headers), (17, *widths),
                    ((month, *row) for row in rows), table_name, {1: "mmm yyyy", **(formats or {})})
        return sheet

    fee_status = {"PAID": "Paid", "PARTIAL": "Part paid", "DUE": "Due"}
    balances = sorted(payload.get("fee_balances", ()), key=lambda row: (-row["balance"], row["name"].casefold()))
    balance_sheet = detail_sheet(
        "Student Fee Balances", "StudentFeeBalances",
        ("Student ID", "Student", "Student status", "Base fee", "Late fines", "Total billed",
         "Cash applied", "Waiver applied", "Total credited", "Outstanding", "Payment status"),
        (17, 29, 17, 16, 16, 17, 17, 17, 18, 18, 18),
        ((row["student_id"], row["name"], row["student_status"].title(), row["base"], row["fines"],
          row["due"], row["cash_paid"], row["waiver"], row["credited"], row["balance"],
          fee_status.get(row["status"], row["status"])) for row in balances),
        period_heading="Fee month", formats=dict.fromkeys(range(5, 12), MONEY_FORMAT),
    )
    if balance_sheet.max_row > 1:
        balance_sheet.conditional_formatting.add(f"K2:K{balance_sheet.max_row}", CellIsRule(
            operator="greaterThan", formula=["0"],
            font=Font(color="9C2020", bold=True), fill=PatternFill("solid", fgColor="FFF0EF"),
        ))

    payments_by_method = defaultdict(lambda: [0, Decimal("0.00"), Decimal("0.00")])
    for payment in payload["payments"]:
        item = payments_by_method[payment.get("method") or "Unknown"]
        item[0] += 1
        item[1] += Decimal(str(payment.get("amount") or 0))
        item[2] += Decimal(str(payment.get("discount") or 0))
    detail_sheet(
        "Payments by Method", "PaymentsByMethod",
        ("Payment method", "Transactions", "Money received", "Discounts and waivers", "Total posted"),
        (24, 16, 21, 24, 20),
        (("UPI" if method == "upi" else method.replace("_", " ").title(),
          count, received, waived, received + waived)
         for method, (count, received, waived) in sorted(payments_by_method.items())),
        period_heading="Fee month", formats=dict.fromkeys((4, 5, 6), MONEY_FORMAT),
    )

    course_attendance = {}
    student_attendance = {}
    for mark in payload["attendance_records"]:
        course = (mark["course"], mark["batch"], mark["subject"])
        class_key = mark.get("class_id", course)
        course_row = course_attendance.setdefault(class_key, [course, set(), set(), 0, 0])
        student_key = (class_key, mark["student_id"])
        student_row = student_attendance.setdefault(student_key, [
            (mark["student_id"], mark["student"], *course), set(), set(), 0, 0,
        ])
        for row in (course_row, student_row):
            row[1].add(mark["date"])
            row[2].add(mark["student_id"])
            row[3] += mark["status"] == "present"
            row[4] += mark["status"] == "absent"

    def attendance_totals(rows, *, by_course):
        for labels, dates, students_marked, present, absent in sorted(rows, key=lambda row: row[0]):
            total = present + absent
            counts = (len(dates), len(students_marked)) if by_course else (len(dates),)
            yield (*labels, *counts, present, absent, total, present / total if total else None)

    detail_sheet(
        "Attendance by Course", "CourseAttendance",
        ("Course", "Batch", "Subject", "Days recorded", "Students marked", "Present", "Absent", "Total marks", "Attendance rate"),
        (29, 16, 23, 18, 19, 14, 14, 16, 19),
        attendance_totals(course_attendance.values(), by_course=True), formats={10: "0.0%"},
    )
    detail_sheet(
        "Attendance by Student", "StudentAttendance",
        ("Student ID", "Student", "Course", "Batch", "Subject", "Days recorded", "Present", "Absent", "Total marks", "Attendance rate"),
        (17, 27, 29, 15, 23, 18, 14, 14, 16, 19),
        attendance_totals(student_attendance.values(), by_course=False), formats={11: "0.0%"},
    )
    admission_rows = [
        (date.fromisoformat(row["admission_date"]), row["student_id"], row["name"], row["status"], row["courses"])
        for row in payload["students"] if (row.get("admission_date") or "").startswith(payload["month"] + "-")
    ]
    detail_sheet(
        "New Admissions", "NewAdmissions",
        ("Admission date", "Student ID", "Student", "Current status", "Current courses"),
        (20, 18, 29, 18, 54), sorted(admission_rows),
    )

    for index, (title, source, columns) in enumerate(REGISTERS, 1):
        columns += EXCEL_REGISTER_COLUMNS.get(source, ())
        sheet = workbook.create_sheet(title)
        period_heading = "Fee month" if source == "payments" else "Report month"
        headers = (period_heading, *(label for _, label, _ in columns))
        widths = (17, *(width for _, _, width in columns))
        formats = {1: "mmm yyyy"}
        for col, (key, _, _) in enumerate(columns, 2):
            if key in {"amount", "discount"}:
                formats[col] = MONEY_FORMAT

        def values():
            for record in payload[source]:
                row = [month]
                for key, _, _ in columns:
                    value = record.get(key)
                    if key in {"date", "admission_date", "joining_date"} and value:
                        value = datetime.fromisoformat(value) if len(value) > 10 else date.fromisoformat(value)
                    row.append(value)
                yield row

        write_table(sheet, headers, widths, values(), f"Register{index}", formats)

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
