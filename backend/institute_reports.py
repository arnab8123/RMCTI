"""Monthly management narrative and report file rendering for the admin portal."""
import csv
import io
import json
import re
import time
from collections import defaultdict
from datetime import date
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
    if "admissions" in facts:
        admissions = "admission" if facts["admissions"] == 1 else "admissions"
        completions = "course completion" if facts["course_completions"] == 1 else "course completions"
        operations = (f"The institute recorded {facts['admissions']} {admissions} and "
                      f"{facts['course_completions']} {completions}.")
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


def leadership_summary(payload):
    """Aggregate the workbook's submission figures from recorded activity."""
    totals = payload["totals"]
    period = payload["month"] + "-"
    admissions = sum((row.get("admission_date") or "").startswith(period) for row in payload["students"])
    balances = payload.get("fee_balances", ())
    marks = totals["attendance_present"] + totals["attendance_absent"]

    coursework = {}
    for mark in payload["attendance_records"]:
        labels = (mark["course"], mark["batch"], mark["subject"])
        row = coursework.setdefault(mark.get("class_id", labels), [labels, set(), set(), 0, 0])
        row[1].add(mark["date"])
        row[2].add(mark["student_id"])
        row[3] += mark["status"] == "present"
        row[4] += mark["status"] == "absent"
    return {
        "admissions": admissions,
        "completions": payload.get("course_completions", 0),
        "attendance_rate": totals["attendance_present"] / marks if marks else None,
        "marks": marks,
        "coursework": sorted(coursework.values(), key=lambda row: row[0]),
        "outstanding": sum((row["balance"] for row in balances), Decimal("0.00")),
        "owing": sum(row["balance"] > 0 for row in balances),
        "billed": sum((row["due"] for row in balances), Decimal("0.00")),
        "applied": sum((row["credited"] for row in balances), Decimal("0.00")),
    }


def export_excel(payload):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins
    from openpyxl.worksheet.table import Table, TableStyleInfo

    totals = payload["totals"]
    data = leadership_summary(payload)
    date_label = period_label(payload["month"])
    as_of = payload["prepared_on"]
    snapshot = date.strftime(as_of, "%d %B %Y")
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.creator = INSTITUTE
    workbook.properties.title = f"Monthly performance report | {date_label}"
    navy, blue, gold, ink, pale = "0B1A30", "004B87", "9E6429", "202124", "F0F4F8"
    percentage = "0.0%"

    def write_row(sheet, row, values, *, header=False, formats=None):
        line_count = 1
        for column, value in enumerate(values, 1):
            if isinstance(value, str):
                value = _spreadsheet_text(ILLEGAL_CHARACTERS_RE.sub("", value))
                width = max(10, int(sheet.column_dimensions[get_column_letter(column)].width * .78))
                line_count = max(line_count, sum(max(1, len(wrap(line, width))) for line in value.splitlines()))
            cell = sheet.cell(row, column, value)
            cell.font = Font(name="Aptos", size=11, bold=header, color="FFFFFF" if header else ink)
            cell.alignment = Alignment(horizontal="right" if isinstance(value, (int, float, Decimal)) else "left",
                                       vertical="center", wrap_text=True, indent=1)
            if header or row % 2 == 0:
                cell.fill = PatternFill("solid", fgColor=blue if header else pale)
            if formats and column in formats:
                cell.number_format = formats[column]
        sheet.row_dimensions[row].height = max(22, 14 * line_count + 7)

    def banner(sheet, row, text, size, fg, bg=None):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=sheet.max_column)
        cell = sheet.cell(row, 1, text)
        cell.font = Font(name="Aptos", size=size, bold=True, color=fg)
        cell.alignment = Alignment(vertical="center", indent=1)
        if bg:
            for col in range(1, sheet.max_column + 1):
                sheet.cell(row, col).fill = PatternFill("solid", fgColor=bg)
        sheet.row_dimensions[row].height = size + 12

    def sheet_for(name, widths):
        sheet = workbook.create_sheet(name)
        # Materialize the last cell so the title spans the same width as the data.
        sheet.cell(1, len(widths))
        for index, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        banner(sheet, 1, INSTITUTE, 11, gold)
        banner(sheet, 2, name, 20, "FFFFFF", navy)
        banner(sheet, 3, f"{date_label}  |  Records as of {snapshot}", 10, blue, pale)
        sheet.freeze_panes = "A5"
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.tabColor = blue
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0 if name == "Academic Activity" else 1
        sheet.page_margins = PageMargins(left=.28, right=.28, top=.34, bottom=.4, header=.1, footer=.16)
        sheet.print_title_rows = "1:3"
        sheet.oddFooter.left.text = f"RMCTI | {date_label}"
        sheet.oddFooter.right.text = "Page &P"
        return sheet

    def block(sheet, start, title, headers, rows, *, name=None):
        banner(sheet, start, title, 12, blue)
        write_row(sheet, start + 1, headers, header=True)
        end = start + 1
        for end, values in enumerate(rows, start + 2):
            write_row(sheet, end, values)
        if name and end > start + 1:
            table = Table(displayName=name, ref=f"A{start + 1}:{get_column_letter(len(headers))}{end}")
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            sheet.add_table(table)
        return end + 2

    def metric_block(sheet, start, title, rows):
        end = block(sheet, start, title, ("Indicator", "Result", "Basis or follow-up"),
                    ((label, value, note) for label, value, _, note in rows))
        for row, (_, _, fmt, _) in enumerate(rows, start + 2):
            if fmt:
                sheet.cell(row, 2).number_format = fmt
        if sheet.max_column > 3:
            note_width = sum(sheet.column_dimensions[get_column_letter(col)].width
                             for col in range(3, sheet.max_column + 1))
            for row in range(start + 1, end - 1):
                sheet.merge_cells(start_row=row, start_column=3, end_row=row, end_column=sheet.max_column)
                sheet.row_dimensions[row].height = max(22, 14 * len(wrap(sheet.cell(row, 3).value, int(note_width * .78))) + 7)
        return end

    summary = sheet_for("Monthly Performance Report", (34, 22, 65))
    class_count = len(data["coursework"])
    attendance_note = (f"{data['marks']:,} attendance marks across {class_count:,} "
                       f"{'class' if class_count == 1 else 'classes'}.")
    outstanding_note = (f"{data['owing']:,} {'student has' if data['owing'] == 1 else 'students have'} "
                        "a balance for this fee month.")
    next_row = metric_block(summary, 5, "Key results", [
        ("New admissions", data["admissions"], None, "Admission dates within the reporting month."),
        ("Course completions", data["completions"], None, "Recorded course completions during the month."),
        ("Attendance rate", data["attendance_rate"] if data["marks"] else "Not recorded", percentage,
         attendance_note),
        ("Fees received", totals["fee_collected"], MONEY_FORMAT, "Payments allocated to the selected fee month."),
        ("Outstanding fees", data["outstanding"], MONEY_FORMAT, outstanding_note),
        ("Unresolved complaints", totals["open_complaints"], None, "Complaints received in the reporting month and still open or in progress."),
        ("New enquiries to review", totals["new_enquiries"], None, "Enquiries received in the reporting month and still marked new."),
    ])
    banner(summary, next_row, "Management assessment and priorities", 12, blue)
    for row_num, (topic, finding) in enumerate(payload["overview_sections"], next_row + 1):
        if ATTRIBUTION.search(finding):
            continue
        summary.merge_cells(start_row=row_num, start_column=2, end_row=row_num, end_column=3)
        write_row(summary, row_num, (topic, finding))
        summary.row_dimensions[row_num].height = max(28, 14 * len(wrap(finding, 75)) + 11)

    finance = sheet_for("Finance", (35, 23, 65, 20))
    balances = payload.get("fee_balances", ())
    next_row = metric_block(finance, 5, "Fee balances for the reporting month", [
        ("Total billed", data["billed"], MONEY_FORMAT, "Base fees and assessed late fines for billed students."),
        ("Credits applied", data["applied"], MONEY_FORMAT, "Receipts and waivers applied against those bills."),
        ("Outstanding fees", data["outstanding"], MONEY_FORMAT, "Remaining balance across all billed students."),
        ("Students billed", len(balances), None, "Includes students whose current status is inactive."),
        ("Paid in full", sum(row["status"] == "PAID" for row in balances), None, "Billed students with a zero balance."),
        ("Part paid", sum(row["status"] == "PARTIAL" for row in balances), None, "Billed students with some credit and an outstanding balance."),
        ("Unpaid", sum(row["status"] == "DUE" for row in balances), None, "Billed students with no credit applied."),
    ])
    next_row = metric_block(finance, next_row, "Payments and waivers posted", [
        ("Money received", totals["fee_collected"], MONEY_FORMAT, "Fees received against this fee month, including payments posted on other dates."),
        ("Waivers recorded", totals["fee_discounts"], MONEY_FORMAT, "Concessions recorded against this fee month."),
        ("Total received and waived", totals["fee_credited"], MONEY_FORMAT, "Receipts plus waivers recorded. Applied credits are capped at each bill."),
    ])
    payments_by_method = defaultdict(lambda: [0, Decimal("0.00"), Decimal("0.00")])
    for payment in payload["payments"]:
        item = payments_by_method[payment.get("method") or "Unknown"]
        item[0] += 1
        item[1] += Decimal(str(payment.get("amount") or 0))
        item[2] += Decimal(str(payment.get("discount") or 0))
    end = block(finance, next_row, "Collections by payment method",
                ("Payment method", "Transactions", "Money received", "Waivers"),
                (("UPI" if method == "upi" else method.replace("_", " ").title(), *values)
                 for method, values in sorted(payments_by_method.items())), name="PaymentMethods")
    for row_index in range(next_row + 2, end - 1):
        for col in (3, 4):
            finance.cell(row_index, col).number_format = MONEY_FORMAT
    if not payments_by_method:
        write_row(finance, end - 1, ("No payments posted against this fee month",))

    academic = sheet_for("Academic Activity", (30, 16, 22, 15, 15, 14, 14, 16))
    next_row = metric_block(academic, 5, "Attendance coverage", [
        ("Classes with recorded marks", len(data["coursework"]), None, "Includes classes with at least one attendance entry in the month."),
        ("Present marks", totals["attendance_present"], None, "Present marks recorded during the month."),
        ("Absent marks", totals["attendance_absent"], None, "Absent marks recorded during the month."),
        ("Overall attendance", data["attendance_rate"] if data["marks"] else "Not recorded", percentage, "Present marks divided by all present and absent marks."),
    ])
    end = block(academic, next_row, "Attendance by course and batch",
                ("Course", "Batch", "Subject", "Days marked", "Students marked", "Present", "Absent", "Attendance"),
                ((*labels, len(days), len(students), present, absent, present / (present + absent) if present + absent else None)
                 for labels, days, students, present, absent in data["coursework"]), name="CourseAttendance")
    for row_index in range(next_row + 2, end - 1):
        academic.cell(row_index, 8).number_format = percentage
    if not data["coursework"]:
        write_row(academic, end - 1, ("No attendance recorded for the month",))

    operations = sheet_for("Admissions and Operations", (36, 20, 68))
    next_row = metric_block(operations, 5, "Admissions and course outcomes", [
        ("New admissions", data["admissions"], None, "Students whose admission date falls in the reporting month."),
        ("Course completions", data["completions"], None, "A student may complete more than one course in the month."),
    ])
    next_row = metric_block(operations, next_row, "Service requests received this month", [
        ("Complaints received", totals["complaints"], None, "All complaints lodged during the reporting month."),
        ("Complaints resolved", totals["complaints"] - totals["open_complaints"], None, "From this month's complaints, resolved as of the report date."),
        ("Complaints still open", totals["open_complaints"], None, "From this month's complaints, open or in progress as of the report date."),
        ("Enquiries received", totals["enquiries"], None, "All enquiries submitted through the website in the reporting month."),
        ("Enquiries awaiting review", totals["new_enquiries"], None, "From this month's enquiries, still marked new as of the report date."),
    ])
    metric_block(operations, next_row, "Current institute size", [
        ("Active students", totals["active_students"], None, f"Current register as of {snapshot}."),
        ("Active teachers", totals["active_teachers"], None, f"Current register as of {snapshot}."),
        ("Active classes", totals["active_classes"], None, f"Current register as of {snapshot}."),
    ])

    for sheet in workbook:
        sheet.print_area = sheet.dimensions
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
