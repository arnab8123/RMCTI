import io
import re
from datetime import datetime, timezone
from hashlib import sha256

from flask import Blueprint, current_app, request, send_file
from PIL import Image
from sqlalchemy import tuple_
from sqlalchemy.orm import defer
from werkzeug.utils import secure_filename

from .auth import current_user, roles
from .database import db
from .extensions import limiter
from .models import OfficialDocument, R2PendingDeletion
from .storage import _r2_client, _r2_delete, _r2_upload, read_r2
from .utils import audit, err, iso_ist, ok


official_documents = Blueprint("official_documents", __name__)
DOCUMENT_TYPES = {
    "result": "result",
    "registration_certificate": "registration-certificate",
    "admit_card": "admit-card",
}
FILE_EXTENSIONS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}
MAX_DOCUMENT_SIZE = 10 * 1024 * 1024
MAX_DELETE_BATCH = 100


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


def _document_name(document_type, registration_number, mime):
    return f"{DOCUMENT_TYPES[document_type]}-{secure_filename(registration_number)}.{FILE_EXTENSIONS[mime]}"


def _revision(key):
    return sha256(key.encode()).hexdigest() if key else "legacy"


def _queue_deletion(key):
    if key:
        db.session.add(R2PendingDeletion(digest=_revision(key), storage_key=key))


def _flush_deletions(keys):
    """Remove retired objects after their document rows are committed."""
    if not keys:
        return 0
    try:
        client, bucket = _r2_client()
        response = client.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True})
        failed = {error["Key"] for error in response.get("Errors", [])}
        digests = [_revision(key) for key in keys if key not in failed]
        if digests:
            R2PendingDeletion.query.filter(R2PendingDeletion.digest.in_(digests)).delete(synchronize_session=False)
            db.session.commit()
        return len(failed)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not finish removing retired objects from R2")
        return len(keys)


@official_documents.get("/admin/official-documents")
@roles("admin")
def list_official_documents():
    rows = (OfficialDocument.query.options(defer(OfficialDocument.payload))
            .order_by(OfficialDocument.uploaded_at.desc(), OfficialDocument.registration_number, OfficialDocument.document_type))
    return ok([{
        "registration_number": row.registration_number,
        "document_type": row.document_type,
        "filename": row.original_filename or _document_name(row.document_type, row.registration_number, row.mime_type),
        "file_size": row.file_size,
        "uploaded_at": iso_ist(row.uploaded_at),
        "revision": _revision(row.storage_key),
    } for row in rows])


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

    name = secure_filename(upload.filename)[:255] or _document_name(document_type, registration_number, mime)
    key = None
    try:
        _, key, _ = _r2_upload(payload, name, folder="rmcti/official-documents", content_type=mime)
        document = (OfficialDocument.query.options(defer(OfficialDocument.payload))
                    .filter_by(registration_number=registration_number, document_type=document_type)
                    .with_for_update().one_or_none())
        retired_key = document.storage_key if document else None
        if document is None:
            document = OfficialDocument(registration_number=registration_number, document_type=document_type)
            db.session.add(document)
        document.mime_type = mime
        document.storage_key = key
        document.payload = None
        document.original_filename = name
        document.file_size = len(payload)
        document.uploaded_at = datetime.now(timezone.utc).replace(tzinfo=None)
        _queue_deletion(retired_key)
        audit(current_user().id, "upload", "official_document", desc=f"{document_type}: {registration_number}")
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not save official document to R2")
        if key:
            try:
                # A lost commit response can leave the new key referenced by MySQL.
                if not db.session.query(OfficialDocument.storage_key).filter_by(storage_key=key).first():
                    _r2_delete(key)
            except Exception:
                current_app.logger.exception("Could not check or remove the uncommitted official document upload")
        return err("Could not upload the official document. The existing document is still available if the replacement failed.", 502)
    if retired_key:
        _flush_deletions([retired_key])
    return ok({"document_type": document_type, "registration_number": registration_number}, "Official document saved.")


@official_documents.post("/admin/official-documents/delete")
@roles("admin")
def delete_official_documents():
    body = request.get_json(silent=True)
    documents = body.get("documents") if isinstance(body, dict) else None
    if not isinstance(documents, list) or not 1 <= len(documents) <= MAX_DELETE_BATCH:
        return err(f"Select between 1 and {MAX_DELETE_BATCH} documents per request.")
    selected = {}
    for item in documents:
        if not isinstance(item, dict):
            return err("Invalid document selection.")
        number = _registration_number(item.get("registration_number"))
        kind, revision = item.get("document_type"), item.get("revision")
        if (not number or not isinstance(kind, str) or kind not in DOCUMENT_TYPES or
                not isinstance(revision, str) or not re.fullmatch(r"legacy|[0-9a-f]{64}", revision)):
            return err("Invalid document selection.")
        selected[number, kind] = revision

    retired_keys = []
    deleted = 0
    rows = (OfficialDocument.query.options(defer(OfficialDocument.payload))
            .filter(tuple_(OfficialDocument.registration_number, OfficialDocument.document_type).in_(selected))
            .order_by(OfficialDocument.registration_number, OfficialDocument.document_type).with_for_update().all())
    for row in rows:
        if selected[row.registration_number, row.document_type] != _revision(row.storage_key):
            continue
        if row.storage_key:
            _queue_deletion(row.storage_key)
            retired_keys.append(row.storage_key)
        audit(current_user().id, "delete", "official_document", desc=f"{row.document_type}: {row.registration_number}")
        db.session.delete(row)
        deleted += 1
    db.session.commit()
    return ok({"deleted": deleted, "skipped": len(selected) - deleted,
               "cleanup_pending": _flush_deletions(retired_keys)})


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

    document = db.session.get(OfficialDocument, (registration_number, document_type), options=[defer(OfficialDocument.payload)])
    if not document:
        return err("No document was found. Check the registration number with the institute.", 404)

    try:
        payload = read_r2(document.storage_key, MAX_DOCUMENT_SIZE) if document.storage_key else document.payload
    except Exception:
        current_app.logger.exception("Could not read official document from R2")
        return err("Document storage is temporarily unavailable. Please try again.", 502)
    if not payload or len(payload) > MAX_DOCUMENT_SIZE:
        return err("Document storage is temporarily unavailable. Please contact the institute.", 502)

    response = send_file(
        io.BytesIO(payload),
        mimetype=document.mime_type,
        as_attachment=True,
        download_name=_document_name(document_type, registration_number, document.mime_type),
        conditional=False,
        etag=False,
    )
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response
