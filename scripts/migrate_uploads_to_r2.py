"""Copy legacy uploaded files to the configured private R2 bucket after the app update."""
import argparse
import sys
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from sqlalchemy import or_
from werkzeug.utils import secure_filename

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import app
from backend.database import db
from backend.models import ClassworkAttachment, NoticeAttachment, OfficialDocument, PhotoAsset, R2PendingDeletion, Student, Teacher
from backend.official_documents import MAX_DOCUMENT_SIZE, _document_name, _flush_deletions
from backend.storage import _r2_client, read_r2

MAX_ATTACHMENT_SIZE = 15 * 1024 * 1024
SOURCES = (
    (OfficialDocument, (OfficialDocument.registration_number, OfficialDocument.document_type, OfficialDocument.course_id), "rmcti/official-documents"),
    (PhotoAsset, (PhotoAsset.id,), "rmcti/photos"),
    (NoticeAttachment, (NoticeAttachment.id,), "rmcti/notice-board"),
    (ClassworkAttachment, (ClassworkAttachment.id,), "rmcti/classwork"),
)


class CloudinaryRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        ensure_legacy_origin(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def ensure_legacy_origin(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "res.cloudinary.com" or parsed.username is not None:
        raise ValueError("Legacy URL does not point to the supported Cloudinary file origin.")


def legacy_bytes(row, limit):
    if row.data:
        return bytes(row.data)
    if row.cloudinary_resource_type == "r2" and row.cloudinary_public_id:
        return read_r2(row.cloudinary_public_id, limit)
    ensure_legacy_origin(row.cloudinary_url or "")
    with build_opener(CloudinaryRedirects()).open(row.cloudinary_url, timeout=15) as response:
        return response.read(limit + 1)


def legacy_rows(model):
    if model is OfficialDocument:
        return model.query.filter(model.payload.is_not(None))
    return model.query.filter(or_(model.data.is_not(None),
        model.storage_key.is_(None) & or_(model.cloudinary_url.is_not(None),
            (model.cloudinary_resource_type == "r2") & model.cloudinary_public_id.is_not(None))))


def transfer(row, folder):
    official = isinstance(row, OfficialDocument)
    if official:
        limit = MAX_DOCUMENT_SIZE
        name = _document_name(row.document_type, row.registration_number, row.mime_type)
        payload = bytes(row.payload or b"")
    else:
        limit = MAX_ATTACHMENT_SIZE
        name = row.id if isinstance(row, PhotoAsset) else row.original_filename
        payload = legacy_bytes(row, limit)
    if not payload or len(payload) > limit:
        raise ValueError("Legacy file is empty or exceeds its download limit.")

    key = row.storage_key or (row.cloudinary_public_id if not official and row.cloudinary_resource_type == "r2" else None)
    if not key:
        identity = (row.registration_number, row.document_type, row.course_id) if official else row.id
        digest = sha256(repr(identity).encode() + b"\0" + payload).hexdigest()
        key = f"{folder}/legacy/{digest}-{secure_filename(name) or 'upload'}"
        client, bucket = _r2_client()
        client.put_object(Bucket=bucket, Key=key, Body=payload, ContentType=row.mime_type or "application/octet-stream")
    if read_r2(key, limit) != payload:
        raise ValueError("Transferred content did not match the source.")

    row.storage_key = key
    if official:
        row.original_filename = name
        row.file_size = len(payload)
        row.payload = None
    else:
        if isinstance(row, PhotoAsset) and row.cloudinary_url:
            for person in (Student, Teacher):
                person.query.filter_by(photo=row.cloudinary_url).update(
                    {person.photo: f"/api/uploads/photos/{row.id}"}, synchronize_session=False)
        row.cloudinary_url = None
        row.cloudinary_public_id = key
        row.cloudinary_resource_type = "r2"
        row.data = None
    # Clear database bytes only after the object has been read back and verified.
    db.session.commit()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write to the configured database and R2.")
    parser.add_argument("--limit", type=int, default=100, help="Maximum records to attempt per file category.")
    parser.add_argument("--all", action="store_true", help="Process all pending records in batches before enabling R2-only reads.")
    options = parser.parse_args(argv)
    if options.limit < 1:
        parser.error("--limit must be positive")
    failures = 0
    with app.app_context():
        for model, identity, folder in SOURCES:
            query = legacy_rows(model)
            print(f"{model.__tablename__}: {query.count()} remaining")
            if not options.apply:
                continue
            while True:
                keys = query.with_entities(*identity).order_by(*identity).limit(options.limit).all()
                if not keys:
                    break
                batch_failed = False
                for key in keys:
                    try:
                        row = db.session.get(model, tuple(key), with_for_update=True)
                        if row:
                            transfer(row, folder)
                        else:
                            db.session.rollback()
                    except Exception as exc:
                        db.session.rollback()
                        failures += 1
                        batch_failed = True
                        print(f"Could not copy a {model.__tablename__} file ({type(exc).__name__}).", file=sys.stderr)
                if batch_failed or not options.all:
                    break
            print(f"{model.__tablename__}: {legacy_rows(model).count()} remaining after this batch")
        if options.apply:
            queued = R2PendingDeletion.query.limit(options.limit).all()
            if queued and _flush_deletions([row.storage_key for row in queued]):
                failures += 1
                print("Some retired objects are still queued for cleanup.", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
