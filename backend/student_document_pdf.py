from contextlib import contextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from PIL import Image, ImageOps
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from .utils import iso_ist


REPO_ROOT = Path(__file__).resolve().parents[1]
LOGO = REPO_ROOT / "frontend" / "asset" / "image.png"
INSTITUTE = "Ratna's Modern Computer Training Institute"
NAVY = HexColor("#0f3d5e")
INK = HexColor("#172d42")
MUTED = HexColor("#4d6274")
PALE = HexColor("#eef3f7")
FONT = "NotoSansBengali"
pdfmetrics.registerFont(TTFont(FONT, str(Path(__file__).with_name("fonts") / "NotoSansBengali.ttf")))
PDF_LOCK = Lock()


@contextmanager
def _use_pdf_font():
    # ReportLab's shaped TrueType font keeps mutable glyph information.
    with PDF_LOCK:
        yield


def _paragraph(value, size, color=INK):
    text = escape(" ".join(str(value or "-").split()))
    return Paragraph(text, ParagraphStyle("value", fontName=FONT, fontSize=size,
                                          leading=size * 1.35, textColor=color, shaping=1))


def _label(pdf, value, x, y, color=MUTED):
    pdf.setFillColor(color)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x, y, value.upper())


def _draw_value(pdf, value, x, top, width, size=12):
    paragraph = _paragraph(value, size)
    _, height = paragraph.wrap(width, 1000)
    paragraph.drawOn(pdf, x, top - height)


def _brand(pdf, width, height, color, document_title):
    pdf.setFillColor(color)
    pdf.roundRect(12, height - 80, width - 24, 68, 10, fill=1, stroke=0)
    pdf.setFillColor(white)
    pdf.roundRect(25, height - 66, 40, 40, 6, fill=1, stroke=0)
    pdf.drawImage(str(LOGO), 28, height - 63, 34, 34, mask="auto", preserveAspectRatio=True)
    pdf.setFont("Helvetica-Bold", 19)
    pdf.drawString(76, height - 48, "RMCTI")
    pdf.setFont("Helvetica", 9)
    pdf.drawString(76, height - 62, INSTITUTE)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawRightString(width - 25, height - 49, document_title)


def _finish(pdf, output):
    pdf.save()
    output.seek(0)
    return output


@_use_pdf_font()
def student_id_pdf(student, photo):
    width = 480
    details = [
        ("Name", student.name, 15),
        ("Student ID", student.student_id, 13),
        ("Phone", student.phone, 11),
        ("Date of birth", student.dob.strftime("%d/%m/%Y") if student.dob else None, 11),
        ("Address", student.address, 11),
    ]
    paragraphs = [(label, _paragraph(value, size)) for label, value, size in details]
    measured = [(label, paragraph, paragraph.wrap(315, 1000)[1]) for label, paragraph in paragraphs]
    height = max(270, 112 + sum(20 + row_height for _, _, row_height in measured))
    output = BytesIO()
    pdf = Canvas(output, pagesize=(width, height))
    pdf.setTitle("RMCTI Student ID Card")
    pdf.setStrokeColor(HexColor("#e2d6c8"))
    pdf.roundRect(4, 4, width - 8, height - 8, 13, fill=0, stroke=1)
    _brand(pdf, width, height, HexColor("#92500f"), "STUDENT ID CARD")
    photo_bottom = height - 224
    pdf.setFillColor(PALE)
    pdf.roundRect(25, photo_bottom - 3, 99, 133, 7, fill=1, stroke=0)
    if photo:
        with Image.open(BytesIO(photo)) as source:
            image = ImageOps.fit(source.convert("RGB"), (186, 254), method=Image.Resampling.LANCZOS)
        pdf.drawImage(ImageReader(image), 28, photo_bottom, 93, 127)
    else:
        pdf.drawImage(str(LOGO), 40, photo_bottom + 29, 68, 68, mask="auto", preserveAspectRatio=True)

    top = height - 96
    for label, paragraph, row_height in measured:
        _label(pdf, label, 145, top - 7)
        paragraph.drawOn(pdf, 145, top - 11 - row_height)
        top -= row_height + 20
    pdf.showPage()
    return _finish(pdf, output)


@_use_pdf_font()
def fee_receipts_pdf(student, month, receipts, month_balance, course_name):
    width = 560
    student_details = _paragraph(f"{student.name} ({student.student_id})", 12)
    student_height = student_details.wrap(252, 1000)[1]
    course_details = _paragraph(course_name, 10)
    course_height = course_details.wrap(252, 1000)[1]
    course_top = max(213, 174 + course_height)
    student_top = course_top + max(63, 28 + student_height)
    height = student_top + 156
    output = BytesIO()
    pdf = Canvas(output, pagesize=(width, height))
    pdf.setTitle("RMCTI Official Fee Receipt")
    for receipt, payment, collector in receipts:
        _brand(pdf, width, height, NAVY, "OFFICIAL FEE RECEIPT")
        _label(pdf, "Receipt number", 28, height - 99)
        _draw_value(pdf, receipt.receipt_number, 28, height - 104, width - 56, 16)
        _label(pdf, "Student", 28, student_top + 7)
        student_details.drawOn(pdf, 28, student_top - student_height)
        _label(pdf, "Fee month", 302, student_top + 7)
        _draw_value(pdf, month.strftime("%B %Y"), 302, student_top, 230)
        _label(pdf, "Course", 28, course_top + 6)
        course_details.drawOn(pdf, 28, course_top - course_height)
        _label(pdf, "Payment received", 302, course_top + 6)
        payment_date = iso_ist(payment.payment_date)
        date_line = datetime.fromisoformat(payment_date).strftime("%d/%m/%Y %I:%M %p IST") if payment_date else "-"
        method = payment.payment_method.replace("_", " ").title()
        _draw_value(pdf, f"{date_line} / {method}", 302, course_top, 230, 11)

        pdf.setFillColor(PALE)
        pdf.roundRect(25, 53, width - 50, 105, 8, fill=1, stroke=0)
        _label(pdf, "Payment amount", 40, 136)
        _draw_value(pdf, f"INR {payment.amount:,.2f}", 40, 129, 234, 18)
        _label(pdf, "Remaining for month", 302, 136)
        _draw_value(pdf, "INR 0.00", 302, 129, 227, 18)
        _draw_value(pdf, f"Discount / waiver: INR {payment.discount_amount or 0:,.2f}", 40, 89, 234, 10)
        if month_balance is not None:
            _draw_value(pdf, f"Total fee for month: INR {month_balance['due']:,.2f}", 302, 89, 227, 10)

        _draw_value(pdf, f"Collected by: {collector or 'Admin'}", 27, 39, 310, 9)
        _label(pdf, "System-generated receipt", 392, 28)
        pdf.showPage()
    return _finish(pdf, output)
