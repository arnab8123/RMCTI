"""Idempotent database bootstrap/migration for RMCTI.
Run from the project root: python scripts/migrate.py
"""
import os
import sys
from pathlib import Path
from sqlalchemy import inspect, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import app
from backend.database import db

ENQUIRY_COLUMNS={
    "name":"VARCHAR(150) NOT NULL",
    "phone":"VARCHAR(30) NOT NULL",
    "message":"TEXT NOT NULL",
    "status":"ENUM('new','read','resolved') NOT NULL DEFAULT 'new'",
    "admin_note":"TEXT NULL",
    "created_at":"DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP",
    "updated_at":"DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP",
}

def ensure_token_blocklist():
    """Create the JWT revocation table and discard expired revocations."""
    inspector=inspect(db.engine)
    if "token_blocklist" not in inspector.get_table_names():
        db.session.execute(text("""CREATE TABLE token_blocklist (
            jti VARCHAR(36) PRIMARY KEY,
            user_id BIGINT UNSIGNED NOT NULL,
            revoked_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at DATETIME NULL,
            INDEX idx_token_blocklist_user(user_id),
            CONSTRAINT fk_token_blocklist_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB"""))
    else:
        db.session.execute(text("DELETE FROM token_blocklist WHERE expires_at IS NOT NULL AND expires_at < UTC_TIMESTAMP()"))


def ensure_ai_action_nonces():
    """Persist single-use AI confirmation tokens across workers and restarts."""
    db.session.execute(text("""CREATE TABLE IF NOT EXISTS ai_action_nonces (
        nonce VARCHAR(64) PRIMARY KEY,
        expires_at DATETIME NOT NULL,
        INDEX idx_ai_action_nonces_expires(expires_at)
    ) ENGINE=InnoDB"""))


def ensure_private_r2_photo_urls():
    """Replace old public R2 photo links with authenticated app photo paths."""
    tables=set(inspect(db.engine).get_table_names())
    if {"photo_assets", "teachers", "students"}.issubset(tables):
        db.session.execute(text("""UPDATE teachers t JOIN photo_assets p ON t.photo=p.cloudinary_url
            SET t.photo=CONCAT('/api/uploads/photos/',p.id) WHERE p.cloudinary_resource_type='r2'"""))
        db.session.execute(text("""UPDATE students s JOIN photo_assets p ON s.photo=p.cloudinary_url
            SET s.photo=CONCAT('/api/uploads/photos/',p.id) WHERE p.cloudinary_resource_type='r2'"""))
        db.session.execute(text("UPDATE photo_assets SET cloudinary_url=NULL WHERE cloudinary_resource_type='r2'"))
    for table in ("notice_attachments", "classwork_attachments"):
        if table in tables:
            db.session.execute(text(f"UPDATE {table} SET cloudinary_url=NULL WHERE cloudinary_resource_type='r2'"))


def ensure_enquiries():
    inspector=inspect(db.engine)
    if "enquiries" not in inspector.get_table_names():
        db.session.execute(text("""CREATE TABLE enquiries (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(150) NOT NULL,
            phone VARCHAR(30) NOT NULL,
            message TEXT NOT NULL,
            status ENUM('new','read','resolved') NOT NULL DEFAULT 'new',
            admin_note TEXT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_enquiries_status_created(status,created_at)
        ) ENGINE=InnoDB"""))
        return

    existing={c["name"] for c in inspector.get_columns("enquiries")}
    for name,definition in ENQUIRY_COLUMNS.items():
        if name not in existing:
            db.session.execute(text(f"ALTER TABLE enquiries ADD COLUMN {name} {definition}"))

    # Ensure the admin inbox query remains fast on larger deployments.
    try:
        indexes=inspector.get_indexes("enquiries")
        have={ix.get("name") for ix in indexes}
        if "idx_enquiries_status_created" not in have:
            db.session.execute(text("CREATE INDEX idx_enquiries_status_created ON enquiries(status,created_at)"))
    except Exception:
        # A pre-existing equivalent index is fine; do not make migration fail.
        pass


def ensure_attendance_marker():
    inspector=inspect(db.engine)
    if "attendance" not in inspector.get_table_names():
        return
    existing={c["name"] for c in inspector.get_columns("attendance")}
    if "marked_by" not in existing:
        # Add nullable first so existing attendance rows can be backfilled safely.
        db.session.execute(text("ALTER TABLE attendance ADD COLUMN marked_by BIGINT UNSIGNED NULL AFTER status"))
        inspector=inspect(db.engine)
        existing={c["name"] for c in inspector.get_columns("attendance")}
    if "marked_by" in existing:
        missing=int(db.session.execute(text("SELECT COUNT(*) FROM attendance WHERE marked_by IS NULL")).scalar() or 0)
        if missing:
            marker=db.session.execute(text("SELECT id FROM users WHERE role IN ('admin','teacher') ORDER BY id LIMIT 1")).scalar()
            if marker is not None:
                db.session.execute(text("UPDATE attendance SET marked_by=:marker WHERE marked_by IS NULL"),{"marker":marker})
        try:
            db.session.execute(text("ALTER TABLE attendance MODIFY COLUMN marked_by BIGINT UNSIGNED NOT NULL"))
        except Exception:
            # It may already be NOT NULL on an existing deployment.
            db.session.rollback()
        # Add the FK only when one is not already present.
        try:
            fk_rows=db.session.execute(text("""SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME='attendance'
                  AND COLUMN_NAME='marked_by' AND REFERENCED_TABLE_NAME='users'""")).all()
            if not fk_rows:
                db.session.execute(text("ALTER TABLE attendance ADD CONSTRAINT fk_attendance_marker FOREIGN KEY (marked_by) REFERENCES users(id)"))
        except Exception:
            # Existing equivalent constraint/index should not fail the migration.
            db.session.rollback()


def ensure_attendance_sessions():
    """Make attendance records session-specific for multiple classes per day."""
    inspector=inspect(db.engine)
    if "attendance" not in inspector.get_table_names():
        return
    existing={c["name"] for c in inspector.get_columns("attendance")}
    if "session_start_time" not in existing:
        db.session.execute(text("ALTER TABLE attendance ADD COLUMN session_start_time TIME NULL AFTER attendance_date"))
    if "session_end_time" not in existing:
        db.session.execute(text("ALTER TABLE attendance ADD COLUMN session_end_time TIME NULL AFTER session_start_time"))
    # Replace the legacy one-record-per-student/class/day constraint.
    indexes={ix.get("name") for ix in inspect(db.engine).get_indexes("attendance")}
    if "uq_attendance_student_class_date" in indexes:
        try: db.session.execute(text("ALTER TABLE attendance DROP INDEX uq_attendance_student_class_date"))
        except Exception: db.session.rollback()
    indexes={ix.get("name") for ix in inspect(db.engine).get_indexes("attendance")}
    if "uq_attendance_student_class_session" not in indexes:
        try:
            db.session.execute(text("ALTER TABLE attendance ADD UNIQUE KEY uq_attendance_student_class_session (student_id,class_id,attendance_date,session_start_time,session_end_time)"))
        except Exception:
            db.session.rollback()


def ensure_complaint_class():
    inspector=inspect(db.engine)
    if "complaints" not in inspector.get_table_names() or "classes" not in inspector.get_table_names():
        return
    existing={c["name"] for c in inspector.get_columns("complaints")}
    if "class_id" not in existing:
        db.session.execute(text("ALTER TABLE complaints ADD COLUMN class_id BIGINT UNSIGNED NULL AFTER student_id"))
    try:
        fks=db.session.execute(text("""SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME='complaints'
              AND COLUMN_NAME='class_id' AND REFERENCED_TABLE_NAME='classes'""")).all()
        if not fks:
            db.session.execute(text("ALTER TABLE complaints ADD CONSTRAINT fk_complaints_class FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE SET NULL"))
    except Exception:
        db.session.rollback()
    try:
        indexes={ix.get("name") for ix in inspect(db.engine).get_indexes("complaints")}
        if "idx_complaints_class_id" not in indexes:
            db.session.execute(text("CREATE INDEX idx_complaints_class_id ON complaints(class_id)"))
    except Exception:
        db.session.rollback()



def ensure_schedule_exceptions():
    inspector=inspect(db.engine)
    if "schedule_exceptions" not in inspector.get_table_names():
        db.session.execute(text("""CREATE TABLE schedule_exceptions (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            class_id BIGINT UNSIGNED NOT NULL,
            allocation_id BIGINT UNSIGNED NULL,
            week_start DATE NOT NULL,
            schedule_date DATE NULL,
            target_date DATE NULL,
            kind ENUM('delete','reschedule','extra','weekly_time') NOT NULL,
            start_time TIME NULL,
            end_time TIME NULL,
            teacher_id BIGINT UNSIGNED NULL,
            created_by BIGINT UNSIGNED NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_schedule_exceptions_class_week(class_id,week_start),
            INDEX idx_schedule_exceptions_date(class_id,schedule_date),
            CONSTRAINT fk_schedule_exceptions_class FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE,
            CONSTRAINT fk_schedule_exceptions_allocation FOREIGN KEY (allocation_id) REFERENCES teacher_classes(id) ON DELETE CASCADE,
            CONSTRAINT fk_schedule_exceptions_teacher FOREIGN KEY (teacher_id) REFERENCES teachers(id) ON DELETE SET NULL,
            CONSTRAINT fk_schedule_exceptions_creator FOREIGN KEY (created_by) REFERENCES users(id)
        ) ENGINE=InnoDB"""))
        return


def ensure_course_type_and_classwork_attachments():
    inspector=inspect(db.engine)
    if "classes" in inspector.get_table_names():
        existing={c["name"] for c in inspector.get_columns("classes")}
        if "course_type" not in existing:
            db.session.execute(text("ALTER TABLE classes ADD COLUMN course_type ENUM('paid','free') NOT NULL DEFAULT 'paid' AFTER max_students"))
    if "classwork_attachments" not in inspector.get_table_names():
        db.session.execute(text("""CREATE TABLE classwork_attachments (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            classwork_id BIGINT UNSIGNED NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            mime_type VARCHAR(255) NOT NULL DEFAULT 'application/octet-stream',
            file_size BIGINT UNSIGNED NOT NULL,
            data MEDIUMBLOB NOT NULL,
            uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_classwork_attachments_work(classwork_id),
            CONSTRAINT fk_classwork_attachments_work FOREIGN KEY (classwork_id) REFERENCES classwork(id) ON DELETE CASCADE
        ) ENGINE=InnoDB"""))


def ensure_personal_fields():
    """Add admin-only personal detail fields without disturbing existing data."""
    inspector=inspect(db.engine)
    for table in ("teachers","students"):
        if table not in inspector.get_table_names():
            continue
        existing={c["name"] for c in inspector.get_columns(table)}
        if "aadhaar_number" not in existing:
            db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN aadhaar_number VARCHAR(20) NULL"))

def ensure_attachment_targets():
    inspector=inspect(db.engine)
    if "notice_attachments" not in inspector.get_table_names():
        return
    existing={c["name"] for c in inspector.get_columns("notice_attachments")}
    if "target_type" not in existing:
        db.session.execute(text("ALTER TABLE notice_attachments ADD COLUMN target_type ENUM('all','student','class') NOT NULL DEFAULT 'all' AFTER uploaded_by"))
    if "target_student_id" not in existing:
        db.session.execute(text("ALTER TABLE notice_attachments ADD COLUMN target_student_id BIGINT UNSIGNED NULL AFTER target_type"))
    if "target_class_id" not in existing:
        db.session.execute(text("ALTER TABLE notice_attachments ADD COLUMN target_class_id BIGINT UNSIGNED NULL AFTER target_student_id"))
    # Indexes make recipient filtering cheap.
    try:
        indexes={ix.get("name") for ix in inspect(db.engine).get_indexes("notice_attachments")}
        if "idx_notice_attachments_target_student" not in indexes:
            db.session.execute(text("CREATE INDEX idx_notice_attachments_target_student ON notice_attachments(target_student_id)"))
        if "idx_notice_attachments_target_class" not in indexes:
            db.session.execute(text("CREATE INDEX idx_notice_attachments_target_class ON notice_attachments(target_class_id)"))
    except Exception:
        db.session.rollback()

def ensure_fee_discount():
    inspector=inspect(db.engine)
    if "fee_payments" not in inspector.get_table_names():
        return
    existing={c["name"] for c in inspector.get_columns("fee_payments")}
    if "discount_amount" not in existing:
        db.session.execute(text("ALTER TABLE fee_payments ADD COLUMN discount_amount DECIMAL(10,2) NOT NULL DEFAULT 0 AFTER amount"))


def ensure_cloudinary_file_storage():
    inspector=inspect(db.engine)
    if "photo_assets" in inspector.get_table_names():
        existing={c["name"] for c in inspector.get_columns("photo_assets")}
        for name,definition in (("cloudinary_url","VARCHAR(1000) NULL"),("cloudinary_public_id","VARCHAR(500) NULL"),("cloudinary_resource_type","VARCHAR(20) NULL"),("storage_key","VARCHAR(1000) NULL")):
            if name not in existing:
                db.session.execute(text(f"ALTER TABLE photo_assets ADD COLUMN {name} {definition}"))
        try:
            db.session.execute(text("ALTER TABLE photo_assets MODIFY COLUMN data MEDIUMBLOB NULL"))
        except Exception:
            db.session.rollback()

    for table in ("notice_attachments","classwork_attachments"):
        if table not in inspector.get_table_names():
            continue
        existing={c["name"] for c in inspector.get_columns(table)}
        additions=[
            ("cloudinary_url","VARCHAR(1000) NULL"),
            ("cloudinary_public_id","VARCHAR(500) NULL"),
            ("cloudinary_resource_type","VARCHAR(20) NULL"),
            ("storage_key","VARCHAR(1000) NULL"),
        ]
        for name,definition in additions:
            if name not in existing:
                db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))
        # Keep data nullable while the one-time migration script transfers
        # existing BLOBs to Cloudinary. New uploads never write BLOB bytes.
        try:
            db.session.execute(text(f"ALTER TABLE {table} MODIFY COLUMN data MEDIUMBLOB NULL"))
        except Exception:
            db.session.rollback()


def ensure_performance_indexes():
    """Add indexes used by the high-traffic list/dashboard endpoints.
    Safe to run repeatedly; existing indexes are left untouched.
    """
    inspector=inspect(db.engine)
    tables=set(inspector.get_table_names())
    wanted={
        "teacher_classes": [
            ("idx_teacher_classes_teacher_status", "teacher_id,status"),
            ("idx_teacher_classes_class_status", "class_id,status"),
        ],
        "schedule_exceptions": [
            ("idx_schedule_exceptions_week_kind_date_teacher", "week_start,kind,schedule_date,teacher_id"),
            ("idx_schedule_exceptions_date_kind", "schedule_date,kind"),
        ],
        "student_classes": [
            ("idx_student_classes_student_status", "student_id,status"),
            ("idx_student_classes_class_status", "class_id,status"),
        ],
        "fee_payments": [
            ("idx_fee_payments_student_month", "student_id,fee_month"),
            ("idx_fee_payments_student_payment_date", "student_id,payment_date,id"),
        ],
        "fee_structures": [
            ("idx_fee_structures_class_status_effective", "class_id,status,effective_from"),
        ],
        "attendance": [
            ("idx_attendance_class_date", "class_id,attendance_date"),
        ],
        "homework": [
            ("idx_homework_teacher_date", "teacher_id,homework_date"),
            ("idx_homework_class_due", "class_id,due_date"),
        ],
        "classwork": [
            ("idx_classwork_teacher_date", "teacher_id,work_date"),
            ("idx_classwork_class_date", "class_id,work_date"),
        ],
        "complaints": [
            ("idx_complaints_student_status", "student_id,status"),
        ],
        "students": [
            ("idx_students_status_name", "status,name"),
        ],
        "teachers": [
            ("idx_teachers_status_name", "status,name"),
        ],
        "notice_attachments": [
            ("idx_notice_attachments_page", "created_at,id"),
        ],
        "classwork_attachments": [
            ("idx_classwork_attachments_page", "uploaded_at,id"),
        ],
        "photo_assets": [
            ("idx_photo_assets_page", "created_at,id"),
        ],
        "student_saved_work": [
            ("idx_student_saved_work_page", "created_at,id"),
        ],
        "classes": [
            ("idx_classes_status", "status"),
        ],
    }
    for table, indexes in wanted.items():
        if table not in tables:
            continue
        existing={ix.get("name") for ix in inspect(db.engine).get_indexes(table)}
        for name, columns in indexes:
            if name in existing:
                continue
            try:
                db.session.execute(text(f"CREATE INDEX {name} ON {table} ({columns})"))
            except Exception:
                db.session.rollback()


def ensure_student_course_completion():
    columns = {column["name"] for column in inspect(db.engine).get_columns("student_classes")}
    if "completed_at" not in columns:
        db.session.execute(text("ALTER TABLE student_classes ADD COLUMN completed_at DATETIME NULL"))
    if "completed_fee_periods" not in columns:
        db.session.execute(text("ALTER TABLE student_classes ADD COLUMN completed_fee_periods JSON NULL"))


def ensure_official_document_storage():
    columns = {column["name"]: column for column in inspect(db.engine).get_columns("official_documents")}
    additions = {
        "storage_key": "VARCHAR(1000) NULL",
        "original_filename": "VARCHAR(255) NULL",
        "file_size": "INT NULL",
        "uploaded_at": "DATETIME NULL",
    }
    for name, definition in additions.items():
        if name not in columns:
            db.session.execute(text(f"ALTER TABLE official_documents ADD COLUMN {name} {definition}"))
    if not columns["payload"]["nullable"]:
        db.session.execute(text("ALTER TABLE official_documents MODIFY COLUMN payload MEDIUMBLOB NULL"))
    if "course_id" not in columns:
        db.session.execute(text("ALTER TABLE official_documents ADD COLUMN course_id BIGINT NOT NULL DEFAULT 0, ADD COLUMN course_name VARCHAR(255) NULL, DROP PRIMARY KEY, ADD PRIMARY KEY (registration_number, document_type, course_id)"))
    if "certificate" not in getattr(columns["document_type"]["type"], "enums", []):
        db.session.execute(text("ALTER TABLE official_documents MODIFY COLUMN document_type ENUM('result','registration_certificate','admit_card','certificate') NOT NULL"))


with app.app_context():
    db.create_all()
    ensure_student_course_completion()
    ensure_course_type_and_classwork_attachments()
    ensure_token_blocklist()
    ensure_ai_action_nonces()
    ensure_enquiries()
    ensure_attendance_marker()
    ensure_attendance_sessions()
    ensure_complaint_class()
    ensure_schedule_exceptions()
    ensure_personal_fields()
    ensure_attachment_targets()
    ensure_fee_discount()
    ensure_cloudinary_file_storage()
    ensure_official_document_storage()
    ensure_private_r2_photo_urls()
    ensure_performance_indexes()
    db.session.commit()
    print("RMCTI database schema is ready. Schedule controls, Aadhaar fields, targeted attachments, attendance marker, and performance indexes are ready. Existing data is preserved.")

# During Render builds, finish the verified legacy-file transfer before the
# new release starts serving downloads exclusively from R2.
if os.getenv("RENDER"):
    from scripts.migrate_uploads_to_r2 import main as migrate_uploads
    if migrate_uploads(["--apply", "--all"]):
        raise SystemExit("R2 file migration was incomplete; check storage configuration and retry the deploy.")
