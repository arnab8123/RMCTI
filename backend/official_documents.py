import io
import re

from flask import Blueprint, request, send_file
from PIL import Image
from sqlalchemy.dialects.mysql import insert
from werkzeug.utils import secure_filename

from .auth import current_user, roles
from .database import db
from .extensions import limiter
from .models import OfficialDocument
from .utils import audit, err, ok


official_documents = Blueprint("official_documents", __name__)
DOCUMENT_TYPES = {
    "result": "result",
    "registration_certificate": "registration-certificate",
    "admit_card": "admit-card",
}
FILE_EXTENSIONS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}
MAX_DOCUMENT_SIZE = 10 * 1024 * 1024


def _registration_number(value):
    number = value.strip() if isinstance(value, str) else ""
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,79}", number):
        return number.upper()
    return None


def _document_mime(payload):
    if payload.startswith(b"%PDF-") and payload.rstrip().endswith(b"%%EOF"):
        return "application/pdf"
    try:
        with Image.open(io.BytesIO(payload), formats=("JPEG", "PNG")) as image:
            image.verify()
            return Image.MIME[image.format]
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return None


@official_documents.post("/admin/official-documents")
@roles("admin")
def upload_official_document():
    document_type = request.form.get("document_type")
    if document_type not in DOCUMENT_TYPES:
        return err("Choose Result, Registration Certificate, or Admit Card.")
    registration_number = _registration_number(request.form.get("registration_number"))
    if not registration_number:
        return err("Enter a valid registration number (up to 80 characters).")
    upload = request.files.get("file")
    if not upload:
        return err("Choose a PDF, JPG, or PNG file.")

    payload = upload.stream.read(MAX_DOCUMENT_SIZE + 1)
    if len(payload) > MAX_DOCUMENT_SIZE:
        return err("The document must be 10 MB or smaller.", 413)
    mime = _document_mime(payload)
    if not mime:
        return err("Choose a valid PDF, JPG, or PNG file.", 415)

    document = insert(OfficialDocument).values(
        document_type=document_type,
        registration_number=registration_number,
        mime_type=mime,
        payload=payload,
    )
    db.session.execute(document.on_duplicate_key_update(
        mime_type=document.inserted.mime_type,
        payload=document.inserted.payload,
    ))
    audit(current_user().id, "upload", "official_document", desc=f"{document_type}: {registration_number}")
    db.session.commit()
    return ok({"document_type": document_type, "registration_number": registration_number}, "Official document saved.")


@official_documents.post("/public/official-documents/download")
@limiter.limit("10 per minute; 40 per hour")
def download_official_document():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return err("Enter a document type and registration number.")
    document_type = body.get("document_type")
    if not isinstance(document_type, str) or document_type not in DOCUMENT_TYPES:
        return err("Choose Result, Registration Certificate, or Admit Card.")
    registration_number = _registration_number(body.get("registration_number"))
    if not registration_number:
        return err("Enter a valid registration number (up to 80 characters).")

    document = db.session.get(OfficialDocument, (registration_number, document_type))
    if not document:
        return err("No document was found. Check the registration number with the institute.", 404)

    name = f"{DOCUMENT_TYPES[document_type]}-{secure_filename(registration_number)}"
    response = send_file(
        io.BytesIO(document.payload),
        mimetype=document.mime_type,
        as_attachment=True,
        download_name=f"{name}.{FILE_EXTENSIONS[document.mime_type]}",
        conditional=False,
        etag=False,
    )
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response
