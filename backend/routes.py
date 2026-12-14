Warning: fs was declared with const; use let for reassignable variables.
from flask import Blueprint,request,current_app,g
from flask_jwt_extended import create_access_token,jwt_required,get_jwt,get_jwt_identity,set_access_cookies,unset_jwt_cookies
from sqlalchemy import and_, case, or_, func, select, true
from sqlalchemy.orm import joinedload, load_only
from sqlalchemy.exc import IntegrityError
from datetime import date,datetime,timedelta,time,timezone
from decimal import Decimal
from collections import defaultdict
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import os,uuid,json,csv,re,time as time_module
from werkzeug.utils import secure_filename
from PIL import Image, ImageOps, UnidentifiedImageError
import warnings
import io
from flask import Response,send_file,send_from_directory
from .database import db
from .dashboard_reads import read_admin_dashboard
from .extensions import limiter
from .models import *
from .auth import roles,current_user
from .official_documents import official_documents
from .utils import *

api=Blueprint("api",__name__,url_prefix="/api")
api.register_blueprint(official_documents)
_REPORT_OVERVIEW_CACHE = {}


@api.get("/uploads/photos/<path:filename>")
@roles("admin", "teacher", "student")
def uploaded_photo(filename):
    """Serve profile images only to signed-in portal users."""
    asset = PhotoAsset.query.filter_by(id=filename).first()
    if not asset:
        # Legacy local uploads are still supported, but only behind the same
        # authenticated endpoint. send_from_directory constrains traversal.
        legacy_dir=os.path.join(os.path.dirname(__file__),"uploads","photos")
        if os.path.isfile(os.path.join(legacy_dir,os.path.basename(filename))):
            response=send_from_directory(legacy_dir,os.path.basename(filename),conditional=True)
            response.headers["Cache-Control"]="private, max-age=3600"
            response.headers["Vary"]="Cookie"
            return response
        return err("Photo not found", 404)
    mime = asset.mime_type if asset.mime_type in {"image/jpeg", "image/png", "image/webp"} else "application/octet-stream"
    try:
        payload = _stored_photo_bytes(asset)
        if not payload:
            return err("Photo not found", 404)
        return Response(payload, mimetype=mime, headers={"Cache-Control": "private, max-age=3600", "Vary": "Cookie"})
    except Exception:
        current_app.logger.exception("Profile photo could not be retrieved")
        return err("Could not retrieve photo", 502)

def _request_limit(rule, scope=None):
    return limiter.limit(rule, scope=scope)


def _r2_client():
    """S3-compatible Cloudflare R2 client. Configure credentials in deployment env."""
    import boto3
    account_id=os.getenv("R2_ACCOUNT_ID", "").strip()
    access_key=os.getenv("R2_ACCESS_KEY_ID", "").strip()
    secret_key=os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket=os.getenv("R2_BUCKET_NAME", "").strip()
    if not all((account_id, access_key, secret_key, bucket)):
        raise RuntimeError("Cloudflare R2 is not configured. Set R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and R2_BUCKET_NAME.")
    client=boto3.client("s3", endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com", aws_access_key_id=access_key, aws_secret_access_key=secret_key, region_name="auto")
    return client,bucket


def _stored_photo_bytes(asset):
    if asset.cloudinary_resource_type != "r2" or not asset.storage_key:
        return asset.data
    client, bucket = _r2_client()
    body = client.get_object(Bucket=bucket, Key=asset.storage_key)["Body"]
    try:
        return body.read()
    finally:
        body.close()


def _r2_upload(data, filename, folder="rmcti/files", resource_type="auto", content_type=None):
    client,bucket=_r2_client()
    stem=secure_filename(os.path.basename(filename or "file")) or "file"
    key=f"{folder.strip('/').replace('..','')}/{uuid.uuid4().hex}-{stem}"
    client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type or "application/octet-stream")
    # Keep the bucket private: object keys are exposed only to authenticated
    # download endpoints, never as directly accessible public URLs.
    return None, key, "r2"

def _r2_delete(key, resource_type=None):
    if not key:return
    client,bucket=_r2_client()
    client.delete_object(Bucket=bucket, Key=key)


def _bounded_limit(default=100, maximum=500):
    """Read an optional API limit while keeping every collection endpoint bounded."""
    try:
        value = int(request.args.get("limit", default))
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


def _classwork_attachment_mime(filename):
    """Allow common school document/media/source files, excluding active web files and executables."""
    ext=os.path.splitext(secure_filename(filename or ""))[1].lower()
    return {
        ".pdf":"application/pdf", ".txt":"text/plain", ".md":"text/markdown", ".csv":"text/csv",
        ".doc":"application/msword", ".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xls":"application/vnd.ms-excel", ".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".ppt":"application/vnd.ms-powerpoint", ".pptx":"application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".png":"image/png", ".webp":"image/webp", ".gif":"image/gif",
        ".py":"text/x-python", ".c":"text/x-c", ".h":"text/x-c", ".cpp":"text/x-c++", ".hpp":"text/x-c++",
        ".java":"text/x-java-source", ".zip":"application/zip", ".mp3":"audio/mpeg", ".wav":"audio/wav",
        ".mp4":"video/mp4", ".webm":"video/webm",
    }.get(ext)

def user_profile(u, profile=None):
    x={"id":u.id,"username":u.username,"role":u.role}
    if u.role=="admin":
        if "dashboard_admin_name" in g:
            x["name"] = g.dashboard_admin_name if g.dashboard_admin_name is not None else u.username
        else:
            a=Admin.query.filter_by(user_id=u.id).first(); x["name"]=a.name if a else u.username
    elif u.role=="teacher":
        t=profile if profile is not None else Teacher.query.filter_by(user_id=u.id).first()
        x.update({"name":t.name,"teacher_id":t.teacher_id} if t else {})
    else:
        s=profile if profile is not None else Student.query.filter_by(user_id=u.id).first()
        x.update({"name":s.name,"student_id":s.student_id} if s else {})
    return x


def _dashboard_response(data, profile=None):
    if request.args.get("include_session") == "1":
        data["session_user"] = user_profile(current_user(), profile)
    response, status = ok(data)
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response, status

def _enquiry_row(e):
    return {
        "id": e.id,
        "name": e.name,
        "phone": e.phone,
        "message": e.message,
        "status": e.status,
        "admin_note": e.admin_note,
        "created_at": iso_ist(e.created_at),
        "updated_at": iso_ist(e.updated_at),
    }


def _save_enquiry():
    b = request.get_json(silent=True)
    if not isinstance(b, dict):
        return err("Enter your name, phone number, and message")
    name, phone, message = (b.get(field) for field in ("name", "phone", "message"))
    if not all(isinstance(value, str) for value in (name, phone, message)):
        return err("Enter your name, phone number, and message")
    name, phone, message = (value.strip() for value in (name, phone, message))

    if not name:
        return err("Name is required")
    if not phone:
        return err("Phone number is required")
    if not message:
        return err("Message is required")
    if len(name) > 150 or len(phone) > 30 or len(message) > 5000:
        return err("Please keep the enquiry within the allowed length")

    e = Enquiry(name=name, phone=phone, message=message, status="new")
    try:
        db.session.add(e)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return ok(_enquiry_row(e), "Enquiry submitted successfully", 201)


# Public endpoint used by the landing-page Contact form.
# Keep /enquiries as a compatibility alias for older deployed frontends.
@api.post("/public/enquiries")
@_request_limit("5 per hour", scope="public_enquiry")
def create_public_enquiry():
    return _save_enquiry()


@api.post("/enquiries")
@_request_limit("5 per hour", scope="public_enquiry")
def create_enquiry_legacy():
    return _save_enquiry()


def _list_enquiries():
    status = request.args.get("status", "").strip()
    q = request.args.get("q", "").strip().lower()
    query = Enquiry.query
    if status in ("new", "read", "resolved"):
        query = query.filter_by(status=status)

    if q:
        term=f"%{q}%"
        query=query.filter(or_(Enquiry.name.ilike(term),Enquiry.phone.ilike(term),Enquiry.message.ilike(term)))
    rows=query.order_by(Enquiry.created_at.desc(),Enquiry.id.desc()).limit(_bounded_limit(100,500)).all()
    return ok([_enquiry_row(e) for e in rows])


# Admin-only endpoint. This is the canonical endpoint used by the admin UI.
@api.get("/admin/enquiries")
@roles("admin")
def admin_enquiries():
    return _list_enquiries()


# Compatibility alias for older admin pages.
@api.get("/enquiries")
@roles("admin")
def enquiries():
    return _list_enquiries()


def _update_enquiry(id):
    e = Enquiry.query.get(id)
    if not e:
        return err("Enquiry not found", 404)

    b = request.get_json(silent=True) or {}
    status = b.get("status")
    if status is not None:
        if status not in ("new", "read", "resolved"):
            return err("Invalid enquiry status")
        e.status = status
    if "admin_note" in b:
        e.admin_note = str(b.get("admin_note") or "").strip() or None

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return ok(_enquiry_row(e), "Enquiry updated")


@api.delete("/admin/enquiries/<int:id>")
@roles("admin")
def delete_admin_enquiry(id):
    item = Enquiry.query.get(id)
    if not item: return err("Enquiry not found", 404)
    db.session.delete(item); db.session.commit()
    return ok(message="Enquiry deleted")


@api.put("/admin/enquiries/<int:id>")
@roles("admin")
def update_admin_enquiry(id):
    return _update_enquiry(id)


@api.put("/enquiries/<int:id>")
@roles("admin")
def update_enquiry(id):
    return _update_enquiry(id)

@api.post("/auth/login")
@_request_limit("5 per minute")
def login():
    b=request.get_json(silent=True)
    if not isinstance(b, dict) or not all(isinstance(b.get(field), str) for field in ("username", "password")):
        return err("Enter your username and password")
    username=b["username"].strip()
    password=b["password"]
    if not username or not password:
        return err("Enter your username and password")
    u=User.query.filter_by(username=username).first()
    if not u or not u.is_active or not cp(password,u.password_hash):
        return err("Invalid username or password",401)
    # Keep authorization state in the database. The JWT is sent only as an
    # HttpOnly cookie; browser JavaScript never receives the token value.
    remember = b.get("remember") is True
    expires = timedelta(days=current_app.config.get("JWT_REMEMBER_ME_DAYS", 30)) if remember else current_app.config["JWT_ACCESS_TOKEN_EXPIRES"]
    token=create_access_token(identity=str(u.id), expires_delta=expires)
    response,status=ok({"user":user_profile(u),"remember":remember},"Login successful")
    set_access_cookies(response, token, max_age=int(expires.total_seconds()) if remember else None)
    return response,status

@api.post("/auth/logout")
@jwt_required()
def logout():
    claims=get_jwt()
    from .models import TokenBlocklist
    jti=claims.get("jti")
    if jti and not TokenBlocklist.query.filter_by(jti=jti).first():
        expires_at=None
        try:
            expires_at=datetime.fromtimestamp(claims.get("exp"), tz=ZoneInfo("UTC")).replace(tzinfo=None) if claims.get("exp") else None
        except Exception:
            pass
        db.session.add(TokenBlocklist(jti=jti,user_id=int(claims["sub"]),expires_at=expires_at))
        db.session.commit()
    response,status=ok(message="Logged out successfully")
    unset_jwt_cookies(response)
    return response,status

@api.get("/auth/me")
@jwt_required()
def me():
    u=current_user()
    if not u or not u.is_active:
        return err("Unauthorized",403)
    return ok(user_profile(u))

@api.get("/notifications")
@roles("admin","teacher","student")
def notifications():
    u=current_user();out={"role":u.role}
    if u.role=="admin":
        totals = db.session.execute(select(_admin_notification_totals())).one()
        out.update(_admin_notification_data(totals))
    elif u.role=="student":
        s=Student.query.filter_by(user_id=u.id).first()
        class_ids=[x.class_id for x in StudentClass.query.filter_by(student_id=s.id,status="active").all()] if s else []
        latest_hw=Homework.query.filter(Homework.class_id.in_(class_ids or [-1])).order_by(Homework.created_at.desc(),Homework.id.desc()).first()
        latest_complaint=None
        if s:
            latest_complaint=(Complaint.query.filter(Complaint.student_id==s.id)
                .filter(or_(Complaint.status!="open",Complaint.updated_at>Complaint.created_at))
                .order_by(Complaint.updated_at.desc(),Complaint.id.desc()).first())
        out["homework"]={"latest":iso_ist(latest_hw.created_at) if latest_hw and latest_hw.created_at else None}
        out["complaints"]={"latest":iso_ist(latest_complaint.updated_at) if latest_complaint and latest_complaint.updated_at else None}
    return ok(out)


def _admin_notification_totals():
    complaints = select(
        func.max(Complaint.created_at).label("latest_complaint"),
        func.count(case((Complaint.status != "resolved", 1))).label("open_complaints"),
    ).subquery()
    enquiries = select(
        func.max(Enquiry.created_at).label("latest_enquiry"),
        func.count(case((Enquiry.status == "new", 1))).label("new_enquiries"),
    ).subquery()
    return select(complaints, enquiries).select_from(complaints.join(enquiries, true())).subquery()


def _admin_notification_data(totals):
    return {
        "complaints": {"latest": iso_ist(totals.latest_complaint), "count": totals.open_complaints},
        "enquiries": {"latest": iso_ist(totals.latest_enquiry), "count": totals.new_enquiries},
    }

@api.post("/uploads/photo")
@roles("admin")
def upload_photo():
    f=request.files.get("photo")
    if not f or not f.filename:return err("Photo is required")
    allowed={"JPEG":"jpg","PNG":"png","WEBP":"webp"}
    ext=None
    declared=(f.mimetype or "").lower()
    declared_to_format={"image/jpeg":"JPEG","image/png":"PNG","image/webp":"WEBP"}
    declared_format=declared_to_format.get(declared)
    if not declared_format:return err("Only JPG, PNG or WEBP images are allowed")
    f.seek(0,2); size=f.tell(); f.seek(0)
    if size>2*1024*1024:return err("Photo must be 2 MB or smaller")
    raw=f.read()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe=Image.open(io.BytesIO(raw))
            if probe.format not in allowed or probe.format != declared_format:
                return err("The file content must match a JPG, PNG or WEBP image")
            probe.verify()
        image=Image.open(io.BytesIO(raw))
        if image.format not in allowed or image.format != declared_format:
            return err("The file content must match a JPG, PNG or WEBP image")
        image=ImageOps.exif_transpose(image)
        if image.width<1 or image.height<1 or image.width>10000 or image.height>10000 or image.width*image.height>40_000_000:
            return err("Invalid image dimensions")
        # Normalize uploads before storage: strips arbitrary metadata and keeps
        # giant camera originals from travelling through the application.
        image.thumbnail((1600,1600),Image.Resampling.LANCZOS)
        if image.mode not in ("RGB","RGBA"):
            image=image.convert("RGBA" if "A" in image.getbands() else "RGB")
        out=io.BytesIO()
        if image.mode=="RGBA":
            image.save(out,format="WEBP",quality=88,method=6)
            ext="webp"
        else:
            image.convert("RGB").save(out,format="JPEG",quality=88,optimize=True)
            ext="jpg"
        data=out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return err("The uploaded file is not a valid image")
    name=f"{uuid.uuid4().hex}.{ext}"

    # Store optimized photos in Cloudflare R2; keep the database as metadata only.
    try:
        _, object_key, _ = _r2_upload(data, name, folder=os.getenv("R2_PHOTO_FOLDER", "rmcti/photos"), content_type=("image/jpeg" if ext == "jpg" else "image/webp"))
        asset=PhotoAsset(id=name,mime_type=("image/jpeg" if ext == "jpg" else "image/webp"),cloudinary_url=None,cloudinary_public_id=object_key,cloudinary_resource_type="r2",storage_key=object_key,data=None)
        db.session.add(asset);db.session.commit()
        return ok({"photo": f"/api/uploads/photos/{name}"},"Photo uploaded",201)
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception("Cloudflare R2 photo upload failed: %s", exc)
        return err("Photo storage is not configured or the Cloudflare R2 upload failed. Check R2 environment variables.",500)

    # Local-development fallback. Set PHOTO_STORAGE=mysql only if Cloudinary
    # is intentionally unavailable for a local test.
    asset=PhotoAsset(id=name,mime_type=("image/jpeg" if ext == "jpg" else "image/webp"),data=data)
    try:
        db.session.add(asset)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return err("Could not save photo. Please try again.",500)
    return ok({"photo":f"/api/uploads/photos/{name}"},"Photo uploaded",201)

def subject_obj(id):
    return Subject.query.get(id)


def _student_classes_bulk(student_ids):
    """Load the active schedule rows for all requested students in one query."""
    if not student_ids:
        return {}
    rows = (db.session.query(StudentClass.student_id, Class, Subject.name, TeacherClass,
                             Teacher.teacher_id, Teacher.name)
        .select_from(StudentClass)
        .join(Class, Class.id == StudentClass.class_id)
        .join(TeacherClass, TeacherClass.class_id == Class.id)
        .outerjoin(Subject, Subject.id == Class.subject_id)
        .outerjoin(Teacher, Teacher.id == TeacherClass.teacher_id)
        .filter(StudentClass.student_id.in_(student_ids), StudentClass.status == "active",
                TeacherClass.status == "active")
        .order_by(StudentClass.id, TeacherClass.id))
    schedules = {student_id: [] for student_id in student_ids}
    for student_id, course, subject, allocation, teacher_id, teacher_name in rows:
        schedules[student_id].append({
            "class_id": course.id, "class_name": course.class_name, "batch": course.batch,
            "subject": subject or "", "teacher_id": teacher_id, "teacher_name": teacher_name,
            "day": DAYS[allocation.day_of_week], "day_of_week": allocation.day_of_week,
            "start_time": allocation.start_time.strftime("%H:%M"),
            "end_time": allocation.end_time.strftime("%H:%M"), "room": course.room,
        })
    return schedules


def _student_objs_bulk(students, private=True, include_fee_status=False):
    students=list(students)
    if not students: return []
    ids=[s.id for s in students]
    classes_by_student=_student_classes_bulk(ids)
    parent_ids={s.parent_id for s in students if s.parent_id} if private else set()
    parents={x.id:x for x in Parent.query.filter(Parent.id.in_(parent_ids)).all()} if parent_ids else {}
    # Only the admin student list needs the fee-status badge. Student
    # dashboards/profiles already calculate fees in their dedicated endpoints;
    # doing the full historical fee engine here as well was duplicate work.
    month=today_ist().replace(day=1) if include_fee_status else None
    balance_by_student=_fee_month_balances_bulk(ids) if include_fee_status else {}
    out=[]
    for s in students:
        p=parents.get(s.parent_id) if s.parent_id else None
        if include_fee_status:
            # Use the already-computed bulk fee result for this row.
            balance_rows=balance_by_student.get(s.id, [])
            current_row=next((x for x in balance_rows if x["month"]==month),None)
        x={"id":s.id,"student_id":s.student_id,"name":s.name,"photo":s.photo,"gender":s.gender,"dob":s.dob.isoformat() if s.dob else None,"phone":s.phone,"school_name":s.school_name,"admission_date":s.admission_date.isoformat() if s.admission_date else None,"status":s.status,"classes":classes_by_student.get(s.id,[])}
        if include_fee_status:
            x["current_month_status"] = current_row["status"] if current_row else "N/A"
            open_rows = [row for row in balance_rows if row["balance"] > 0]
            if open_rows:
                x["fee_status"] = "PARTIAL" if any(row["status"] == "PARTIAL" for row in open_rows) else "DUE"
            else:
                x["fee_status"] = "PAID" if any(row["status"] == "PAID" for row in balance_rows) else "N/A"
        if private:
            x["aadhaar_number"]=s.aadhaar_number
            x["address"]=s.address
            x["parent"]={"name":p.name,"relationship":p.relationship,"phone":p.phone,"email":p.email,"address":p.address} if p else None
        out.append(x)
    return out



def _clean_aadhaar(value):
    value=str(value or "").strip().replace(" ","")
    if not value:return None
    if not value.isdigit() or len(value)!=12:
        raise ValueError("Aadhaar number must contain exactly 12 digits")
    return value

def _week_start(d):
    return d - timedelta(days=d.weekday())

def _schedule_overrides(class_id, week_start):
    return ScheduleException.query.filter_by(class_id=class_id, week_start=week_start).all()

def _effective_class_schedule(c, start_date, days=7):
    """Resolve recurring schedules and one-off exceptions across arbitrary weeks."""
    end_date=start_date+timedelta(days=days)
    week_starts={_week_start(start_date+timedelta(days=i)) for i in range(days)}
    overrides=[]
    for ws in week_starts: overrides.extend(_schedule_overrides(c.id,ws))
    cross=ScheduleException.query.filter(ScheduleException.class_id==c.id,ScheduleException.kind=="reschedule",ScheduleException.target_date>=start_date,ScheduleException.target_date<end_date).all()
    seen_ids={x.id for x in overrides}; overrides.extend(x for x in cross if x.id not in seen_ids)
    allocations=TeacherClass.query.filter_by(class_id=c.id,status="active").all()
    teacher_ids={a.teacher_id for a in allocations}|{e.teacher_id for e in overrides if e.teacher_id}
    teachers={t.id:t for t in Teacher.query.filter(Teacher.id.in_(teacher_ids or [-1])).all()}
    out=[]
    for off in range(days):
        d=start_date+timedelta(days=off)
        for tc in allocations:
            rescheduled=next((e for e in overrides if e.kind=="reschedule" and e.allocation_id==tc.id and e.schedule_date==d),None)
            moved_to=next((e for e in overrides if e.kind=="reschedule" and e.allocation_id==tc.id and e.target_date==d),None)
            weekly=next((e for e in overrides if e.kind=="weekly_time" and e.allocation_id==tc.id and e.schedule_date==d),None)
            moved_weekly=next((e for e in overrides if e.kind=="weekly_time" and e.allocation_id==tc.id and e.target_date==d),None)
            deleted=next((e for e in overrides if e.kind=="delete" and e.allocation_id==tc.id and e.schedule_date==d),None)
            if tc.day_of_week==d.weekday() and not rescheduled and not deleted and not weekly and not moved_weekly:
                t=teachers.get(tc.teacher_id)
                out.append({"date":d.isoformat(),"allocation_id":tc.id,"teacher_id":t.id if t else None,"teacher_code":t.teacher_id if t else None,"teacher_name":t.name if t else None,"start_time":tc.start_time.strftime("%H:%M"),"end_time":tc.end_time.strftime("%H:%M"),"day_of_week":d.weekday(),"room":c.room,"kind":"regular"})
            if moved_to:
                t=teachers.get(moved_to.teacher_id or tc.teacher_id)
                out.append({"date":d.isoformat(),"allocation_id":tc.id,"teacher_id":t.id if t else None,"teacher_code":t.teacher_id if t else None,"teacher_name":t.name if t else None,"start_time":moved_to.start_time.strftime("%H:%M"),"end_time":moved_to.end_time.strftime("%H:%M"),"day_of_week":d.weekday(),"room":c.room,"kind":"rescheduled"})
            elif moved_weekly:
                t=teachers.get(moved_weekly.teacher_id or tc.teacher_id)
                out.append({"date":d.isoformat(),"allocation_id":tc.id,"teacher_id":t.id if t else None,"teacher_code":t.teacher_id if t else None,"teacher_name":t.name if t else None,"start_time":moved_weekly.start_time.strftime("%H:%M"),"end_time":moved_weekly.end_time.strftime("%H:%M"),"day_of_week":d.weekday(),"room":c.room,"kind":"changed-this-week"})
    for ex in overrides:
        if ex.kind=="extra" and ex.schedule_date and start_date<=ex.schedule_date<end_date:
            t=teachers.get(ex.teacher_id)
            out.append({"date":ex.schedule_date.isoformat(),"allocation_id":None,"teacher_id":t.id if t else None,"teacher_code":t.teacher_id if t else None,"teacher_name":t.name if t else None,"start_time":ex.start_time.strftime("%H:%M") if ex.start_time else "","end_time":ex.end_time.strftime("%H:%M") if ex.end_time else "","day_of_week":ex.schedule_date.weekday(),"room":c.room,"kind":"extra"})
    unique={};
    for x in out: unique[(x["date"],x["start_time"],x["end_time"],x.get("teacher_id"),x.get("allocation_id"))]=x
    return sorted(unique.values(),key=lambda x:(x["date"],x["start_time"],x["teacher_name"] or ""))

def _effective_class_schedule_bulk(classes, start_date, days=7, *, staff=None):
    """Resolve schedules for many classes with batched database reads.

    The old per-class resolver performed several SQL queries for every class.
    Dashboards and routines often need the schedule for many classes at once,
    so this keeps the same resolution rules while reducing database round trips
    from O(classes) queries per stage to a small fixed number.
    """
    classes = list(classes)
    if not classes:
        return {}

    class_ids = [c.id for c in classes]
    end_date = start_date + timedelta(days=days)
    week_starts = {_week_start(start_date + timedelta(days=i)) for i in range(days)}

    overrides = (ScheduleException.query
        .filter(ScheduleException.class_id.in_(class_ids),
                or_(ScheduleException.week_start.in_(week_starts),
                    and_(ScheduleException.kind == "reschedule",
                         ScheduleException.target_date >= start_date,
                         ScheduleException.target_date < end_date)))
        .order_by(ScheduleException.id).all())
    if staff is None:
        staff = (db.session.query(TeacherClass, Teacher)
            .outerjoin(Teacher, Teacher.id == TeacherClass.teacher_id)
            .filter(TeacherClass.class_id.in_(class_ids), TeacherClass.status == "active")
            .all())
    teachers = {teacher.id: teacher for _, teacher in staff if teacher is not None}
    extra_teacher_ids = {ex.teacher_id for ex in overrides if ex.teacher_id} - teachers.keys()
    if extra_teacher_ids:
        teachers.update({t.id: t for t in Teacher.query.filter(Teacher.id.in_(extra_teacher_ids))})
    return _resolve_class_schedules(classes, start_date, days, week_starts, overrides,
                                    [allocation for allocation, _ in staff], teachers)


def _resolve_class_schedules(classes, start_date, days, week_starts, overrides, allocations, teachers):
    class_ids = [course.id for course in classes]
    end_date = start_date + timedelta(days=days)
    by_class = {cid: [] for cid in class_ids}
    # Prefer overrides recorded for the requested weeks to incoming reschedules.
    for ex in sorted(overrides, key=lambda item: item.week_start not in week_starts):
        by_class[ex.class_id].append(ex)

    alloc_by_class = {cid: [] for cid in class_ids}
    for allocation in allocations:
        alloc_by_class[allocation.class_id].append(allocation)

    result = {}
    for c in classes:
        class_overrides = by_class.get(c.id, [])
        class_allocations = alloc_by_class.get(c.id, [])
        out = []

        for off in range(days):
            d = start_date + timedelta(days=off)
            for tc in class_allocations:
                rescheduled = next(
                    (e for e in class_overrides
                     if e.kind == "reschedule" and e.allocation_id == tc.id and e.schedule_date == d),
                    None)
                moved_to = next(
                    (e for e in class_overrides
                     if e.kind == "reschedule" and e.allocation_id == tc.id and e.target_date == d),
                    None)
                weekly = next(
                    (e for e in class_overrides
                     if e.kind == "weekly_time" and e.allocation_id == tc.id and e.schedule_date == d),
                    None)
                moved_weekly = next(
                    (e for e in class_overrides
                     if e.kind == "weekly_time" and e.allocation_id == tc.id and e.target_date == d),
                    None)
                deleted = next(
                    (e for e in class_overrides
                     if e.kind == "delete" and e.allocation_id == tc.id and e.schedule_date == d),
                    None)

                if tc.day_of_week == d.weekday() and not rescheduled and not deleted and not weekly and not moved_weekly:
                    t = teachers.get(tc.teacher_id)
                    out.append({
                        "date": d.isoformat(), "allocation_id": tc.id,
                        "teacher_id": t.id if t else None,
                        "teacher_code": t.teacher_id if t else None,
                        "teacher_name": t.name if t else None,
                        "start_time": tc.start_time.strftime("%H:%M"),
                        "end_time": tc.end_time.strftime("%H:%M"),
                        "day_of_week": d.weekday(), "room": c.room, "kind": "regular"
                    })

                if moved_to:
                    t = teachers.get(moved_to.teacher_id or tc.teacher_id)
                    out.append({
                        "date": d.isoformat(), "allocation_id": tc.id,
                        "teacher_id": t.id if t else None,
                        "teacher_code": t.teacher_id if t else None,
                        "teacher_name": t.name if t else None,
                        "start_time": moved_to.start_time.strftime("%H:%M"),
                        "end_time": moved_to.end_time.strftime("%H:%M"),
                        "day_of_week": d.weekday(), "room": c.room, "kind": "rescheduled"
                    })
                elif moved_weekly:
                    t = teachers.get(moved_weekly.teacher_id or tc.teacher_id)
                    out.append({
                        "date": d.isoformat(), "allocation_id": tc.id,
                        "teacher_id": t.id if t else None,
                        "teacher_code": t.teacher_id if t else None,
                        "teacher_name": t.name if t else None,
                        "start_time": moved_weekly.start_time.strftime("%H:%M"),
                        "end_time": moved_weekly.end_time.strftime("%H:%M"),
                        "day_of_week": d.weekday(), "room": c.room, "kind": "changed-this-week"
                    })

        for ex in class_overrides:
            if ex.kind == "extra" and ex.schedule_date and start_date <= ex.schedule_date < end_date:
                t = teachers.get(ex.teacher_id)
                out.append({
                    "date": ex.schedule_date.isoformat(), "allocation_id": None,
                    "teacher_id": t.id if t else None,
                    "teacher_code": t.teacher_id if t else None,
                    "teacher_name": t.name if t else None,
                    "start_time": ex.start_time.strftime("%H:%M") if ex.start_time else "",
                    "end_time": ex.end_time.strftime("%H:%M") if ex.end_time else "",
                    "day_of_week": ex.schedule_date.weekday(),
                    "room": c.room, "kind": "extra"
                })

        unique = {}
        for row in out:
            key = (row["date"], row["start_time"], row["end_time"],
                   row.get("teacher_id"), row.get("allocation_id"))
            unique[key] = row
        result[c.id] = sorted(
            unique.values(),
            key=lambda x: (x["date"], x["start_time"], x["teacher_name"] or "")
        )

    return result

def class_obj(c):
    subjects={s.id:s for s in Subject.query.filter(Subject.id==c.subject_id).all()}
    alloc_rows=TeacherClass.query.filter_by(class_id=c.id,status="active").all()
    tids={x.teacher_id for x in alloc_rows}
    teachers={t.id:t for t in Teacher.query.filter(Teacher.id.in_(tids)).all()} if tids else {}
    s=subjects.get(c.subject_id)
    return {"id":c.id,"class_name":c.class_name,"batch":c.batch,"subject_id":c.subject_id,"subject":s.name if s else "","room":c.room,"max_students":c.max_students,"course_type":c.course_type,"status":c.status,"student_count":StudentClass.query.filter_by(class_id=c.id,status="active").count(),"allocations":[{"allocation_id":tc.id,"teacher_pk":tc.teacher_id,"teacher_id":teachers.get(tc.teacher_id).teacher_id if teachers.get(tc.teacher_id) else None,"teacher_name":teachers.get(tc.teacher_id).name if teachers.get(tc.teacher_id) else None,"day":DAYS[tc.day_of_week],"day_of_week":tc.day_of_week,"start_time":tc.start_time.strftime("%H:%M"),"end_time":tc.end_time.strftime("%H:%M"),"room":c.room} for tc in alloc_rows]}


def _class_objs_bulk(classes):
    classes=list(classes)
    if not classes:return []
    ids=[c.id for c in classes]; subject_ids={c.subject_id for c in classes}
    subjects={x.id:x for x in Subject.query.filter(Subject.id.in_(subject_ids)).all()} if subject_ids else {}
    tc_rows=TeacherClass.query.filter(TeacherClass.class_id.in_(ids),TeacherClass.status=="active").all()
    teacher_ids={x.teacher_id for x in tc_rows}
    teachers={x.id:x for x in Teacher.query.filter(Teacher.id.in_(teacher_ids)).all()} if teacher_ids else {}
    counts=dict(db.session.query(StudentClass.class_id,func.count(StudentClass.id)).filter(StudentClass.class_id.in_(ids),StudentClass.status=="active").group_by(StudentClass.class_id).all())
    alloc_by_class={}
    for tc in tc_rows:alloc_by_class.setdefault(tc.class_id,[]).append(tc)
    out=[]
    for c in classes:
        sub=subjects.get(c.subject_id)
        out.append({"id":c.id,"class_name":c.class_name,"batch":c.batch,"subject_id":c.subject_id,"subject":sub.name if sub else "","room":c.room,"max_students":c.max_students,"course_type":c.course_type,"status":c.status,"student_count":int(counts.get(c.id,0)),"allocations":[{"allocation_id":tc.id,"teacher_pk":tc.teacher_id,"teacher_id":teachers.get(tc.teacher_id).teacher_id if teachers.get(tc.teacher_id) else None,"teacher_name":teachers.get(tc.teacher_id).name if teachers.get(tc.teacher_id) else None,"day":DAYS[tc.day_of_week],"day_of_week":tc.day_of_week,"start_time":tc.start_time.strftime("%H:%M"),"end_time":tc.end_time.strftime("%H:%M"),"room":c.room} for tc in alloc_by_class.get(c.id,[])]})
    return out


def teacher_obj(t):
    return _teacher_objs_bulk([t])[0]


def _teacher_objs_bulk(teachers):
    teachers=list(teachers)
    if not teachers:return []
    ids=[t.id for t in teachers]
    tc_rows=TeacherClass.query.filter(TeacherClass.teacher_id.in_(ids),TeacherClass.status=="active").all()
    class_ids={x.class_id for x in tc_rows}
    classes={c.id:c for c in Class.query.filter(Class.id.in_(class_ids)).all()} if class_ids else {}
    subject_ids={c.subject_id for c in classes.values()}
    subjects={x.id:x for x in Subject.query.filter(Subject.id.in_(subject_ids)).all()} if subject_ids else {}
    by_teacher={tid:[] for tid in ids}
    for tc in tc_rows:
        c=classes.get(tc.class_id)
        if not c:continue
        sub=subjects.get(c.subject_id)
        by_teacher[tc.teacher_id].append({"class_id":c.id,"class_name":c.class_name,"batch":c.batch,"subject":sub.name if sub else "","day":DAYS[tc.day_of_week],"start_time":tc.start_time.strftime("%H:%M"),"end_time":tc.end_time.strftime("%H:%M"),"room":c.room})
    return [{"id":t.id,"teacher_id":t.teacher_id,"name":t.name,"photo":t.photo,"gender":t.gender,"dob":t.dob.isoformat() if t.dob else None,"phone":t.phone,"email":t.email,"address":t.address,"aadhaar_number":t.aadhaar_number,"qualification":t.qualification,"experience":t.experience,"joining_date":t.joining_date.isoformat() if t.joining_date else None,"status":t.status,"classes":by_teacher.get(t.id,[])} for t in teachers]


def student_obj(s,private=True):
    return _student_objs_bulk([s],private=private)[0]


def _homework_objs_bulk(rows):
    rows=list(rows)
    if not rows:return []
    cids={x.class_id for x in rows}; sids={x.subject_id for x in rows}; tids={x.teacher_id for x in rows}
    classes={x.id:x for x in Class.query.filter(Class.id.in_(cids)).all()} if cids else {}
    subjects={x.id:x for x in Subject.query.filter(Subject.id.in_(sids)).all()} if sids else {}
    teachers={x.id:x for x in Teacher.query.filter(Teacher.id.in_(tids)).all()} if tids else {}
    return [{"id":h.id,"class_id":h.class_id,"class_name":classes[h.class_id].class_name if h.class_id in classes else "","batch":classes[h.class_id].batch if h.class_id in classes else "","teacher_name":teachers[h.teacher_id].name if h.teacher_id in teachers else "","subject_id":h.subject_id,"subject":subjects[h.subject_id].name if h.subject_id in subjects else "","homework_date":h.homework_date.isoformat(),"due_date":h.due_date.isoformat(),"title":h.title,"description":h.description} for h in rows]


def homework_obj(h): return _homework_objs_bulk([h])[0]


def _classwork_objs_bulk(rows):
    rows=list(rows)
    if not rows:return []
    cids={x.class_id for x in rows}; sids={x.subject_id for x in rows}; tids={x.teacher_id for x in rows}; wids={x.id for x in rows}
    classes={x.id:x for x in Class.query.filter(Class.id.in_(cids)).all()} if cids else {}
    subjects={x.id:x for x in Subject.query.filter(Subject.id.in_(sids)).all()} if sids else {}
    teachers={x.id:x for x in Teacher.query.filter(Teacher.id.in_(tids)).all()} if tids else {}
    attachments_by_work={wid:[] for wid in wids}
    # Only attachment metadata is loaded here. File bytes live on Cloudinary.
    attachment_rows=(ClassworkAttachment.query
        .options(load_only(
            ClassworkAttachment.id,
            ClassworkAttachment.classwork_id,
            ClassworkAttachment.original_filename,
            ClassworkAttachment.mime_type,
            ClassworkAttachment.file_size,
        ))
        .filter(ClassworkAttachment.classwork_id.in_(wids))
        .order_by(ClassworkAttachment.id.asc())
        .all())
    for a in attachment_rows:
        attachments_by_work.setdefault(a.classwork_id,[]).append({
            "id":a.id,
            "filename":a.original_filename,
            "mime_type":a.mime_type,
            "file_size":a.file_size,
            "download_url":f"/api/classwork/attachments/{a.id}/download"
        })
    return [{"id":w.id,"class_id":w.class_id,"class_name":classes[w.class_id].class_name if w.class_id in classes else "","batch":classes[w.class_id].batch if w.class_id in classes else "","teacher_name":teachers[w.teacher_id].name if w.teacher_id in teachers else "","subject_id":w.subject_id,"subject":subjects[w.subject_id].name if w.subject_id in subjects else "","work_date":w.work_date.isoformat(),"topic":w.topic,"description":w.description,"notes":w.notes,"attachments":attachments_by_work.get(w.id,[])} for w in rows]


def classwork_obj(w): return _classwork_objs_bulk([w])[0]

def _attachment_visible_to_current_user(row):
    role=current_user().role
    if role=="admin" or row.target_type=="all":
        return True
    if role=="student":
        s=student_for_user()
        if not s:return False
        if row.target_type=="student":
            return row.target_student_id==s.id
        if row.target_type=="class":
            return bool(row.target_class_id and StudentClass.query.filter_by(
                student_id=s.id,class_id=row.target_class_id,status="active").first())
    if role=="teacher":
        t=teacher_for_user()
        if not t:return False
        if row.target_type=="student":
            # A student-targeted file is private to that student (and admins).
            return False
        if row.target_type=="class":
            return bool(row.target_class_id and TeacherClass.query.filter_by(
                teacher_id=t.id,class_id=row.target_class_id,status="active").first())
    return False

def _attachment_obj(x):
    return {"id":x.id,"title":x.title,"filename":x.original_filename,"mime_type":x.mime_type,
            "file_size":x.file_size,"target_type":x.target_type,
            "target_student_id":x.target_student_id,"target_class_id":x.target_class_id,
            "created_at":iso_ist(x.created_at)}

@api.get("/attachments")
@roles("admin","teacher","student")
def attachments():
    rows=NoticeAttachment.query.order_by(NoticeAttachment.created_at.desc(),NoticeAttachment.id.desc()).limit(_bounded_limit(200,500)).all()
    return ok([_attachment_obj(x) for x in rows if _attachment_visible_to_current_user(x)])

@api.get("/admin/all-files")
@roles("admin")
def admin_all_files():
    """Admin-only file inventory across shared uploads, photos and student work."""
    page_size=_bounded_limit(100,200)
    try:
        raw_cursor=json.loads(request.args.get("cursor") or "{}")
        if not isinstance(raw_cursor,dict):raw_cursor={}
        offsets={k:max(0,min(int(raw_cursor.get(k,0)),10_000_000)) for k in ("notices","classwork","photos","student_work")}
    except (TypeError,ValueError,json.JSONDecodeError):
        offsets={k:0 for k in ("notices","classwork","photos","student_work")}
    batch=page_size+1
    notice_rows=db.session.query(NoticeAttachment.id,NoticeAttachment.original_filename,NoticeAttachment.title,NoticeAttachment.mime_type,NoticeAttachment.file_size,NoticeAttachment.storage_key,NoticeAttachment.cloudinary_resource_type,NoticeAttachment.data.isnot(None),NoticeAttachment.created_at).order_by(NoticeAttachment.created_at.desc(),NoticeAttachment.id.desc()).offset(offsets["notices"]).limit(batch).all()
    classwork_rows=db.session.query(ClassworkAttachment.id,ClassworkAttachment.original_filename,ClassworkAttachment.mime_type,ClassworkAttachment.file_size,ClassworkAttachment.storage_key,ClassworkAttachment.cloudinary_resource_type,ClassworkAttachment.data.isnot(None),ClassworkAttachment.uploaded_at).order_by(ClassworkAttachment.uploaded_at.desc(),ClassworkAttachment.id.desc()).offset(offsets["classwork"]).limit(batch).all()
    photo_rows=db.session.query(PhotoAsset.id,PhotoAsset.mime_type,PhotoAsset.cloudinary_resource_type,PhotoAsset.storage_key,PhotoAsset.data.isnot(None),func.octet_length(PhotoAsset.data),PhotoAsset.created_at).order_by(PhotoAsset.created_at.desc(),PhotoAsset.id.desc()).offset(offsets["photos"]).limit(batch).all()
    work_rows=db.session.query(StudentSavedWork.id,StudentSavedWork.student_id,StudentSavedWork.title,StudentSavedWork.original_filename,StudentSavedWork.mime_type,StudentSavedWork.file_size,StudentSavedWork.created_at,Student.name).join(Student,Student.id==StudentSavedWork.student_id).filter(StudentSavedWork.storage_key.isnot(None)).order_by(StudentSavedWork.created_at.desc(),StudentSavedWork.id.desc()).offset(offsets["student_work"]).limit(batch).all()
    groups={"notices":[],"classwork":[],"photos":[],"student_work":[]}
    for x in notice_rows:
        groups["notices"].append({"id":f"notice:{x[0]}","name":x[1],"title":x[2],"type":"Notice attachment","mime_type":x[3],"size":x[4],"storage":"Cloudflare R2" if (x[5] or x[6]=="r2") else ("Database" if x[7] else "Legacy storage"),"created_at":iso_ist(x[8]),"download_url":f"/api/attachments/{x[0]}/download"})
    for x in classwork_rows:
        groups["classwork"].append({"id":f"classwork:{x[0]}","name":x[1],"title":"Classwork attachment","type":"Classwork attachment","mime_type":x[2],"size":x[3],"storage":"Cloudflare R2" if (x[4] or x[5]=="r2") else ("Database" if x[6] else "Legacy storage"),"created_at":iso_ist(x[7]),"download_url":f"/api/classwork/attachments/{x[0]}/download"})
    for x in photo_rows:
        groups["photos"].append({"id":f"photo:{x[0]}","name":x[0],"title":"Uploaded image/photo","type":"Photo / image","mime_type":x[1],"size":x[5] or 0,"storage":"Cloudflare R2" if (x[3] or x[2]=="r2") else ("Database" if x[4] else "Legacy storage"),"created_at":iso_ist(x[6]),"download_url":f"/api/uploads/photos/{x[0]}"})
    for x in work_rows:
        groups["student_work"].append({"id":f"student-work:{x[0]}","name":x[3] or x[2],"title":f"Student saved work · {x[7]} · {x[2]}","type":"Student saved work","mime_type":x[4] or "application/octet-stream","size":x[5] or 0,"storage":"Cloudflare R2","created_at":iso_ist(x[6]),"download_url":f"/api/admin/all-files/student-work:{x[0]}/download"})
    merged=[(group,item) for group,items in groups.items() for item in items]
    merged.sort(key=lambda row:(row[1].get("created_at") or "",row[1]["id"]),reverse=True)
    page=merged[:page_size]
    next_offsets=offsets.copy()
    for group,item in page:next_offsets[group]+=1
    has_more=any(len(groups[group])>sum(1 for source,_ in page if source==group) or len(groups[group])==batch for group in groups)
    next_cursor=json.dumps(next_offsets,separators=(",",":")) if has_more else None
    return ok({"items":[item for _,item in page],"next_cursor":next_cursor})

@api.delete("/admin/all-files/<path:file_ref>")
@roles("admin")
def admin_delete_file(file_ref):
    """Delete a file and its metadata from the admin file manager."""
    try:
        kind, raw_id = file_ref.split(":", 1)
        if kind == "photo":
            row=PhotoAsset.query.get(raw_id)
        else:
            item_id=int(raw_id)
            row={"notice":NoticeAttachment,"classwork":ClassworkAttachment,"student-work":StudentSavedWork}.get(kind)
            row=row.query.get(item_id) if row else None
        if not row:return err("File not found",404)
        key=getattr(row,"storage_key",None)
        if not key and getattr(row,"cloudinary_resource_type",None)=="r2":
            key=getattr(row,"cloudinary_public_id",None)
        if key:
            _r2_delete(key)
        if kind=="photo":
            db.session.delete(row)
        elif kind=="notice":
            audit(current_user().id,"delete","notice_attachment",row.id,row.original_filename);db.session.delete(row)
        elif kind=="classwork":
            db.session.delete(row)
        elif kind=="student-work":
            db.session.delete(row)
        else:
            return err("Unsupported file type",400)
        db.session.commit()
        return ok(message="File deleted")
    except ValueError:
        return err("Invalid file reference",400)
    except Exception:
        db.session.rollback();current_app.logger.exception("Admin file deletion failed")
        return err("Could not delete file. Check storage permissions and try again.",500)

@api.get("/admin/all-files/student-work:<int:item_id>/download")
@roles("admin")
def admin_download_student_saved_work(item_id):
    row=StudentSavedWork.query.get(item_id)
    if not row or not row.storage_key:return err("Saved file not found",404)
    try:
        client,bucket=_r2_client();obj=client.get_object(Bucket=bucket,Key=row.storage_key)
        return send_file(io.BytesIO(obj["Body"].read(15*1024*1024+1)),mimetype=row.mime_type or "application/octet-stream",as_attachment=True,download_name=row.original_filename or "saved-work")
    except Exception:
        current_app.logger.exception("Admin could not download student saved work")
        return err("Could not retrieve saved file",502)

@api.post("/admin/attachments")
@roles("admin")
def upload_attachment():
    f=request.files.get("file")
    title=str(request.form.get("title") or "").strip()
    if not f or not f.filename:return err("Please select a file")
    if not title:title=secure_filename(f.filename) or "Notice"
    allowed={
        "application/pdf","text/plain","text/csv","application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-excel","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-powerpoint","application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "image/jpeg","image/png","image/webp"
    }
    mime=(f.mimetype or "application/octet-stream").lower()
    if mime not in allowed:
        ext=os.path.splitext(secure_filename(f.filename or ""))[1].lower()
        ext_mimes={".pdf":"application/pdf",".txt":"text/plain",".csv":"text/csv",".doc":"application/msword",".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",".xls":"application/vnd.ms-excel",".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",".ppt":"application/vnd.ms-powerpoint",".pptx":"application/vnd.openxmlformats-officedocument.presentationml.presentation",".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp"}
        mime=ext_mimes.get(ext,mime)
    if mime not in allowed:return err("Unsupported file type. Use PDF, Office document, image, CSV or text file.")
    data=f.read()
    if not data:return err("The selected file is empty")
    if len(data)>10*1024*1024:return err("File is too large. Maximum size is 10 MB")
    name=secure_filename(f.filename) or f"notice-{uuid.uuid4().hex}"
    target_type=str(request.form.get("target_type") or "all").strip().lower()
    if target_type not in ("all","student","class"):
        return err("Invalid recipient type")
    target_student_id=int(request.form.get("target_student_id")) if request.form.get("target_student_id") else None
    target_class_id=int(request.form.get("target_class_id")) if request.form.get("target_class_id") else None
    if target_type=="student":
        st=Student.query.filter_by(id=target_student_id,status="active").first() if target_student_id else None
        if not st:return err("Select an active student")
        target_class_id=None
    elif target_type=="class":
        # Only classes with at least one active teacher allocation can receive class files.
        cl=Class.query.filter_by(id=target_class_id,status="active").first() if target_class_id else None
        has_teacher=TeacherClass.query.filter_by(class_id=target_class_id,status="active").first() if target_class_id else None
        if not cl or not has_teacher:return err("Select a course with an assigned teacher")
        target_student_id=None
    else:
        target_student_id=target_class_id=None
    try:
        resource_type_hint = "image" if mime.startswith("image/") else "raw"
        cloud_url, public_id, resource_type = _r2_upload(data, name, folder=os.getenv("R2_FILE_FOLDER", "rmcti/notice-board"), resource_type=resource_type_hint, content_type=mime)
        row=NoticeAttachment(title=title[:255],original_filename=name,mime_type=mime,file_size=len(data),
            cloudinary_url=cloud_url,cloudinary_public_id=public_id,cloudinary_resource_type="r2",storage_key=public_id,data=None,
            uploaded_by=current_user().id,target_type=target_type,target_student_id=target_student_id,target_class_id=target_class_id)
        db.session.add(row);db.session.flush();audit(current_user().id,"upload","notice_attachment",row.id,name);db.session.commit()
        return ok({"id":row.id,"title":row.title,"filename":row.original_filename,"mime_type":row.mime_type,"file_size":row.file_size,"download_url":f"/api/attachments/{row.id}/download","created_at":iso_ist(row.created_at)},"File attached to notice board",201)
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception("Cloudflare R2 notice attachment upload failed: %s", exc)
        return err("Could not upload the file. Check Cloudflare R2 configuration and try again.",500)

@api.delete("/admin/attachments/<int:id>")
@roles("admin")
def delete_attachment(id):
    row=NoticeAttachment.query.get(id)
    if not row:return err("Attachment not found",404)
    try:
        if row.cloudinary_public_id:
            try:
                _r2_delete(row.cloudinary_public_id)
            except Exception:
                current_app.logger.exception("Could not delete notice attachment from Cloudflare R2")
        db.session.delete(row);audit(current_user().id,"delete","notice_attachment",id,row.original_filename);db.session.commit();return ok(message="Attachment deleted")
    except Exception:
        db.session.rollback();return err("Could not delete attachment")

@api.get("/attachments/<int:id>/download")
@roles("admin","teacher","student")
def download_attachment(id):
    row=NoticeAttachment.query.get(id)
    if not row:return err("Attachment not found",404)
    if not _attachment_visible_to_current_user(row):
        return err("You do not have access to this file",403)
    if row.cloudinary_resource_type == "r2" and row.cloudinary_public_id:
        try:
            client,bucket=_r2_client(); obj=client.get_object(Bucket=bucket,Key=row.cloudinary_public_id); payload=obj["Body"].read(15*1024*1024+1)
            if len(payload)>15*1024*1024:return err("Stored file exceeds the download limit",413)
            return send_file(io.BytesIO(payload),mimetype=row.mime_type or "application/octet-stream",as_attachment=True,download_name=row.original_filename,max_age=60)
        except Exception:
            current_app.logger.exception("Could not retrieve R2 notice attachment %s", id); return err("Could not retrieve this file from Cloudflare R2.",502)
    if row.cloudinary_url:
        try:
            import urllib.request
            req = urllib.request.Request(row.cloudinary_url, headers={"User-Agent": "RMCTI-file-proxy/1.0"})
            with urllib.request.urlopen(req, timeout=20) as remote:
                payload = remote.read(15 * 1024 * 1024 + 1)
            if len(payload) > 15 * 1024 * 1024:
                return err("Stored file exceeds the download limit", 413)
            return send_file(io.BytesIO(payload), mimetype=row.mime_type or "application/octet-stream",
                             as_attachment=True, download_name=row.original_filename, max_age=60)
        except Exception:
            current_app.logger.exception("Could not proxy notice attachment %s", id)
            return err("Could not retrieve this file from storage. Please contact the administrator.", 502)
    if row.data:
        return send_file(io.BytesIO(bytes(row.data)),mimetype=row.mime_type,as_attachment=True,download_name=row.original_filename,max_age=300)
    return err("Attachment storage is unavailable",410)

@api.get("/subjects")
@roles("admin","teacher","student")
def subjects(): return ok([{"id":s.id,"name":s.name} for s in Subject.query.filter_by(is_active=True).order_by(Subject.name).all()])
@api.post("/subjects")
@roles("admin")
def create_subject():
    n=str((request.get_json() or {}).get("name","")).strip()
    if not n:return err("Subject name is required")
    if Subject.query.filter(func.lower(Subject.name)==n.lower()).first():return err("Subject already exists",409)
    s=Subject(name=n);db.session.add(s);audit(current_user().id,"create","subject",None,n);db.session.commit();return ok({"id":s.id,"name":s.name},"Subject created",201)

@api.get("/public/stats")
def public_stats():
    """Public landing-page counters. Only aggregate active totals are exposed."""
    active_students = select(func.count()).select_from(Student).where(Student.status == "active")
    active_teachers = select(func.count()).select_from(Teacher).where(Teacher.status == "active")
    students, teachers = db.session.execute(select(
        active_students.scalar_subquery(),
        active_teachers.scalar_subquery(),
    )).one()
    response, status = ok({"total_students": students, "total_teachers": teachers})
    response.cache_control.public = True
    response.cache_control.max_age = 30
    return response, status

@api.post("/admin/assistant")
@_request_limit("40 per minute", scope="admin_assistant")
@roles("admin")
def admin_assistant():
    """Admin AI assistant (Gemini function-calling agent, see backend/assistant.py).

    Body: {message, history:[{role,content}]} for a chat turn, or {confirm_token} to
    run an action the admin approved on a Confirm card. The assistant calls this app's
    own /api routes with the admin's JWT, so it can never do more than the admin UI can.
    """
    from .assistant import assistant_chat, assistant_confirm
    b = request.get_json(silent=True) or {}
    user = current_user()
    if b.get("confirm_token"):
        return ok(assistant_confirm(str(b["confirm_token"]), user))
    history = b.get("history") if isinstance(b.get("history"), list) else []
    return ok(assistant_chat(b.get("message"), history, user))

@api.get("/admin/assistant/status")
@roles("admin")
def admin_assistant_status():
    from .assistant import assistant_status
    return ok(assistant_status())

def _dashboard_datetime(value):
    return datetime.fromisoformat(value) if value else None


def _dashboard_date(value):
    return date.fromisoformat(value) if value else None


def _dashboard_time(value):
    return time.fromisoformat(value) if value else None


def _admin_dashboard_fees(records, today):
    # Reuse the same balance rules as the fee collection and student views.
    students = records["student"]
    enrollments = _group_fee_enrollments(
        (student_id, class_id, _dashboard_datetime(assigned), status, _dashboard_datetime(completed),
         json.loads(archived) if archived else None, _dashboard_date(admission))
        for student_id, class_id, assigned, status, completed, archived, admission in records["enrollment"]
    )
    fee_by_class = defaultdict(list)
    for class_id, amount, effective_from, effective_to in records["price"]:
        fee_by_class[class_id].append(SimpleNamespace(
            monthly_fee=Decimal(amount), effective_from=date.fromisoformat(effective_from),
            effective_to=_dashboard_date(effective_to),
        ))
    payments = (
        SimpleNamespace(student_id=student_id, fee_month=date.fromisoformat(month),
                        payment_date=_dashboard_datetime(paid_at), amount=Decimal(amount),
                        discount_amount=Decimal(discount or "0"))
        for student_id, month, paid_at, amount, discount in records["payment"]
    )
    balances_by_student = _calculate_fee_month_balances(
        [student_id for student_id, _, _ in students], enrollments, fee_by_class, payments, today,
    )
    due_count = 0
    pending_amount = Decimal("0.00")
    partial_amount = Decimal("0.00")
    fine_amount = Decimal("0.00")
    pending_students = []
    for student_id, name, student_code in students:
        open_rows = [row for row in balances_by_student.get(student_id, ()) if row["balance"] > 0]
        if not open_rows:
            continue
        outstanding = sum(row["balance"] for row in open_rows)
        partial = sum(row["balance"] for row in open_rows if row["status"] == "PARTIAL")
        due_count += 1
        pending_amount += outstanding
        partial_amount += partial
        fine_amount += sum(max(Decimal("0.00"), row["due"] - row["base"]) for row in open_rows)
        if len(pending_students) < 8:
            pending_students.append({
                "student_id": student_code,
                "name": name,
                "amount": float(outstanding),
                "status": "PARTIAL" if partial else "DUE",
            })

    return {
        "fees_due": due_count,
        "pending_fees": float(pending_amount),
        "partial_fees": float(partial_amount),
        "fine": float(fine_amount),
        "pending_students": pending_students,
    }


@api.get("/admin/dashboard")
@roles("admin")
def admin_dashboard():
    """Return the full dashboard or a section that the dashboard can load independently."""
    section = request.args.get("section")
    if section not in (None, "overview", "fees"):
        return err("Invalid dashboard section")
    identity = get_jwt_identity()
    try:
        identity = int(identity)
    except (TypeError, ValueError):
        identity = -1
    auth_payload = g.dashboard_auth_payload
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    today = now.date()
    week_start = _week_start(today)
    records = read_admin_dashboard(today, week_start, section, _admin_notification_totals(), identity,
                                   auth_payload["jti"])
    auth = records.get("auth", [])
    if not auth or auth[0][5]:
        return err("Authentication required", 401)
    user_id, username, role, is_active, admin_name, _ = auth[0]
    if not is_active or role != "admin":
        return err("Unauthorized", 403)
    g.dashboard_user = SimpleNamespace(id=user_id, username=username, role=role, is_active=is_active)
    g.dashboard_admin_name = admin_name
    if section == "fees":
        return _dashboard_response(_admin_dashboard_fees(records, today))

    total_students, total_teachers, collection, discount, latest_complaint, complaints, latest_enquiry, enquiries = records["totals"][0]
    teachers = {teacher_id: SimpleNamespace(id=teacher_id, teacher_id=code, name=name, status=status)
                for teacher_id, code, name, status in records["teacher"]}
    class_by_id = {class_id: SimpleNamespace(id=class_id, class_name=name, batch=batch, room=room, subject=subject or "")
                   for class_id, name, batch, room, subject in records["class"]}
    allocations = [
        SimpleNamespace(id=allocation_id, class_id=class_id, teacher_id=teacher_id,
                        day_of_week=weekday, start_time=_dashboard_time(start), end_time=_dashboard_time(end))
        for allocation_id, class_id, teacher_id, weekday, start, end in records["allocation"]
    ]
    total_classes = len({allocation.class_id for allocation in allocations
                         if allocation.teacher_id in teachers and teachers[allocation.teacher_id].status == "active"})
    overrides = [
        SimpleNamespace(id=override_id, class_id=class_id, allocation_id=allocation_id, teacher_id=teacher_id,
                        kind=kind, week_start=date.fromisoformat(week), schedule_date=_dashboard_date(scheduled),
                        target_date=_dashboard_date(target), start_time=_dashboard_time(start), end_time=_dashboard_time(end))
        for override_id, class_id, allocation_id, teacher_id, kind, week, scheduled, target, start, end in records["override"]
    ]
    today_rows = []
    seen_today = set()
    schedules_by_class = _resolve_class_schedules(class_by_id.values(), today, 1, {week_start}, overrides, allocations, teachers)
    for c in class_by_id.values():
        for row in schedules_by_class.get(c.id, []):
            start = row.get("start_time") or ""
            end = row.get("end_time") or ""
            status = "UPCOMING"
            if start and end:
                try:
                    st = datetime.strptime(start, "%H:%M").time()
                    et = datetime.strptime(end, "%H:%M").time()
                    if now.time() > et:
                        status = "COMPLETED"
                    elif st <= now.time() <= et:
                        status = "ONGOING"
                except ValueError:
                    pass
            key = (c.id, row.get("allocation_id"), start, end, row.get("kind"))
            if key in seen_today:
                continue
            seen_today.add(key)
            today_rows.append({
                "class_id": c.id,
                "class_name": c.class_name,
                "batch": c.batch,
                "subject": c.subject,
                "room": c.room,
                "teacher_id": row.get("teacher_id"),
                "teacher_name": row.get("teacher_name") or "Unassigned",
                "start_time": start,
                "end_time": end,
                "kind": row.get("kind"),
                "status": status,
            })

    # Deleted occurrences are intentionally added back as CANCELLED cards so the
    # dashboard can explain what changed today instead of simply hiding it.
    for class_id, allocated_teacher_id, teacher_id, teacher_name, start, end in records["cancellation"]:
        c = class_by_id[class_id]
        today_rows.append({
            "class_id": c.id,
            "class_name": c.class_name,
            "batch": c.batch,
            "subject": c.subject,
            "room": c.room,
            "teacher_id": teacher_id if teacher_id is not None else allocated_teacher_id,
            "teacher_name": teacher_name if teacher_id is not None else "Unassigned",
            "start_time": time.fromisoformat(start).strftime("%H:%M") if start else "",
            "end_time": time.fromisoformat(end).strftime("%H:%M") if end else "",
            "kind": "cancelled",
            "status": "CANCELLED",
        })

    status_order = {"ONGOING": 0, "UPCOMING": 1, "COMPLETED": 2, "CANCELLED": 3}
    today_rows.sort(key=lambda x: (x.get("start_time") or "99:99", status_order.get(x.get("status"), 9), x.get("subject") or ""))

    recent_payments = [{
        "receipt_number": receipt,
        "student_name": name,
        "student_id": student_code,
        "month": date.fromisoformat(month).strftime("%B %Y"),
        "amount": float(amount),
        "discount": float(discount or 0),
        "credited": float(Decimal(amount) + Decimal(discount or "0")),
        "method": method,
        "payment_date": iso_ist(_dashboard_datetime(paid_at)),
    } for receipt, name, student_code, month, amount, discount, method, paid_at in records["recent"]]

    data = {
        "total_students": total_students,
        "total_teachers": total_teachers,
        "total_classes": total_classes,
        "complaints": complaints,
        "enquiries": enquiries,
        "notifications": {
            "complaints": {"latest": iso_ist(_dashboard_datetime(latest_complaint)), "count": complaints},
            "enquiries": {"latest": iso_ist(_dashboard_datetime(latest_enquiry)), "count": enquiries},
        },
        "active_teachers": total_teachers,
        "active_classes": total_classes,
        "this_month_collection": float(collection),
        "this_month_discount": float(discount),
        "this_month_credited": float(Decimal(collection) + Decimal(discount)),
        "today_classes_count": len(today_rows),
        "cancelled_classes": sum(1 for x in today_rows if x["status"] == "CANCELLED"),
        "running_classes": sum(1 for x in today_rows if x["status"] == "ONGOING"),
        "todays_classes": today_rows,
        "recent_payments": recent_payments,
    }
    if section != "overview":
        data.update(_admin_dashboard_fees(records, today))
    return _dashboard_response(data)


@api.get("/admin/search")
@roles("admin")
def admin_global_search():
    """Fast, bounded global search for the admin header."""
    q = str(request.args.get("q") or "").strip()
    if not q:
        return ok([])
    q = q[:100]
    term = f"%{q}%"
    results = []

    students = (Student.query.filter(
        Student.student_id.ilike(term) | Student.name.ilike(term) | Student.phone.ilike(term)
    ).order_by(Student.name.asc()).limit(8).all())
    for s in students:
        results.append({
            "type": "student", "id": s.id, "title": s.name,
            "subtitle": f"{s.student_id} · {s.phone or 'No phone'}", "meta": "Student"
        })

    teachers = (Teacher.query.filter(
        Teacher.teacher_id.ilike(term) | Teacher.name.ilike(term)
    ).order_by(Teacher.name.asc()).limit(8).all())
    for t in teachers:
        results.append({
            "type": "teacher", "id": t.id, "title": t.name,
            "subtitle": t.teacher_id, "meta": "Teacher"
        })

    course_query = (db.session.query(Class, Subject)
        .join(Subject, Subject.id == Class.subject_id)
        .filter(
            Class.class_name.ilike(term) |
            Class.batch.ilike(term) |
            Subject.name.ilike(term)
        )
        .filter(Class.status == "active")
        .order_by(Class.class_name.asc()).limit(8).all())
    for c, s in course_query:
        results.append({
            "type": "class", "id": c.id, "title": c.class_name,
            "subtitle": f"{s.name if s else 'Course'} · {c.batch}", "meta": "Course"
        })

    receipt_query = (db.session.query(Receipt, FeePayment, Student)
        .join(FeePayment, FeePayment.id == Receipt.fee_payment_id)
        .join(Student, Student.id == FeePayment.student_id)
        .filter(
            Receipt.receipt_number.ilike(term) |
            Student.student_id.ilike(term) |
            Student.name.ilike(term)
        )
        .order_by(Receipt.generated_at.desc()).limit(8).all())
    for r, p, s in receipt_query:
        results.append({
            "type": "receipt", "id": r.id, "title": r.receipt_number,
            "subtitle": f"{s.name} · ₹{float(p.amount):.0f}", "meta": "Receipt"
        })

    return ok(results[:24])


@api.get("/admin/reports/summary")
@roles("admin")
def admin_report_summary():
    raw_month = str(request.args.get("month") or today_ist().strftime("%Y-%m"))
    try:
        month = date.fromisoformat(raw_month + "-01")
    except ValueError:
        return err("Invalid month. Use YYYY-MM")
    next_month = (month + timedelta(days=32)).replace(day=1)

    collection = (db.session.query(func.coalesce(func.sum(FeePayment.amount), 0))
        .filter(FeePayment.fee_month == month).scalar()) or Decimal("0.00")
    discount_total = (db.session.query(func.coalesce(func.sum(FeePayment.discount_amount), 0))
        .filter(FeePayment.fee_month == month).scalar()) or Decimal("0.00")
    credited_total = collection + discount_total

    active_students = Student.query.filter_by(status="active").all()
    balances_by_student = _fee_month_balances_bulk([x.id for x in active_students])
    pending_amount = Decimal("0.00")
    pending_count = 0
    fine_amount = Decimal("0.00")
    paid_count = 0
    partial_count = 0
    for student in active_students:
        current = next((x for x in balances_by_student.get(student.id, []) if x["month"] == month), None)
        if not current or current["due"] <= Decimal("0.00"):
            continue
        if current["status"] == "PAID":
            paid_count += 1
            continue
        if current["balance"] > Decimal("0.00"):
            pending_count += 1
            pending_amount += current["balance"]
            fine_amount += max(Decimal("0.00"), current["due"] - current["base"])
            if current["status"] == "PARTIAL":
                partial_count += 1

    attendance_rows = (Attendance.query
        .filter(Attendance.attendance_date >= month, Attendance.attendance_date < next_month)
        .all())
    class_ids = {x.class_id for x in attendance_rows}
    class_rows = {c.id: c for c in Class.query.filter(Class.id.in_(class_ids or [-1])).all()}
    subject_ids = {c.subject_id for c in class_rows.values()}
    subject_rows = {s.id: s for s in Subject.query.filter(Subject.id.in_(subject_ids or [-1])).all()}
    attendance_by_class = {}
    for row in attendance_rows:
        bucket = attendance_by_class.setdefault(row.class_id, {"present": 0, "absent": 0})
        bucket[row.status] = bucket.get(row.status, 0) + 1
    attendance = []
    for cid, bucket in attendance_by_class.items():
        c = class_rows.get(cid)
        sub = subject_rows.get(c.subject_id) if c else None
        total = bucket["present"] + bucket["absent"]
        attendance.append({
            "class_id": cid,
            "class_name": c.class_name if c else "",
            "batch": c.batch if c else "",
            "subject": sub.name if sub else "",
            "present": bucket["present"],
            "absent": bucket["absent"],
            "attendance_percent": round((bucket["present"] / total) * 100) if total else 0,
        })
    attendance.sort(key=lambda x: (-x["attendance_percent"], x["class_name"].lower()))

    teacher_rows = Teacher.query.filter_by(status="active").all()
    teacher_class_counts = {}
    for tc in TeacherClass.query.filter_by(status="active").all():
        teacher_class_counts[tc.teacher_id] = teacher_class_counts.get(tc.teacher_id, 0) + 1
    teacher_workload = [{
        "teacher_id": t.teacher_id,
        "name": t.name,
        "classes": teacher_class_counts.get(t.id, 0),
    } for t in teacher_rows]
    teacher_workload.sort(key=lambda x: (-x["classes"], x["name"].lower()))

    return ok({
        "month": month.strftime("%Y-%m"),
        "fees": {
            "collected": float(collection),
            "discount": float(discount_total),
            "credited": float(credited_total),
            "pending": float(pending_amount),
            "partial_balance": float(sum(
                (x["balance"] for rows in balances_by_student.values() for x in rows
                 if x["month"] == month and x["status"] == "PARTIAL"),
                Decimal("0.00")
            )),
            "fine": float(fine_amount),
            "paid_students": paid_count,
            "pending_students": pending_count,
            "partial_students": partial_count,
        },
        "attendance": attendance,
        "teacher_workload": teacher_workload,
        "students": Student.query.filter_by(status="active").count(),
        "teachers": Teacher.query.filter_by(status="active").count(),
        "classes": Class.query.filter_by(status="active").count(),
    })


def _report_text(value):
    """Neutralize spreadsheet formula prefixes in user-controlled text."""
    if isinstance(value, str) and value[:1] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + value
    return value


def _report_overview_text(value):
    """Keep the report narrative focused on findings, without generation labels."""
    return "\n".join(line for line in str(value or "").splitlines()
        if not re.search(r"\b(?:AI|Gemini|LLM|language model)\b", line, re.I)).strip()


def _institute_report_payload(month):
    # The report endpoint is admin-protected; call the summary's undecorated
    # view once so the detailed export and on-screen KPIs share their rules.
    summary_response = admin_report_summary.__wrapped__()
    response, status = summary_response if isinstance(summary_response, tuple) else (summary_response, 200)
    if status != 200:
        raise ValueError("Could not calculate the monthly institute summary")
    summary = (response.get_json() or {}).get("data") or {}
    period = date.fromisoformat(month + "-01")
    next_period = (period + timedelta(days=32)).replace(day=1)

    student_course_rows = (db.session.query(StudentClass.student_id, Class.class_name, Class.batch, Subject.name)
        .join(Class, Class.id == StudentClass.class_id).join(Subject, Subject.id == Class.subject_id)
        .filter(StudentClass.status == "active").order_by(Class.class_name, Class.batch).all())
    courses_by_student = {}
    for student_pk, class_name, batch, subject in student_course_rows:
        courses_by_student.setdefault(student_pk, []).append(f"{class_name} · {batch} · {subject}")
    students = [{"student_id": s.student_id, "name": s.name, "status": s.status,
                 "admission_date": s.admission_date.isoformat() if s.admission_date else "",
                 "courses": "; ".join(courses_by_student.get(s.id, []))}
                for s in Student.query.order_by(Student.name, Student.id).all()]

    teacher_class_counts = dict(db.session.query(TeacherClass.teacher_id, func.count(TeacherClass.id))
        .filter(TeacherClass.status == "active").group_by(TeacherClass.teacher_id).all())
    teachers = [{"teacher_id": t.teacher_id, "name": t.name, "status": t.status,
                 "qualification": t.qualification or "", "weekly_classes": teacher_class_counts.get(t.id, 0)}
                for t in Teacher.query.order_by(Teacher.name, Teacher.id).all()]

    student_class_counts = dict(db.session.query(StudentClass.class_id, func.count(StudentClass.id))
        .filter(StudentClass.status == "active").group_by(StudentClass.class_id).all())
    teacher_counts_by_class = dict(db.session.query(TeacherClass.class_id, func.count(func.distinct(TeacherClass.teacher_id)))
        .filter(TeacherClass.status == "active").group_by(TeacherClass.class_id).all())
    classes = []
    for c, subject in Class.query.join(Subject, Subject.id == Class.subject_id).order_by(Class.class_name, Class.batch).with_entities(Class, Subject.name).all():
        classes.append({"course": c.class_name, "batch": c.batch, "subject": subject,
            "status": c.status, "course_type": c.course_type,
            "active_students": student_class_counts.get(c.id, 0),
            "active_teachers": teacher_counts_by_class.get(c.id, 0)})

    payment_rows = (db.session.query(FeePayment, Student)
        .join(Student, Student.id == FeePayment.student_id)
        .filter(FeePayment.fee_month == period)
        .order_by(FeePayment.payment_date, FeePayment.id).all())
    payments = [{"date": p.payment_date.isoformat(sep=" ") if p.payment_date else "",
        "receipt": p.receipt_number, "student": s.name, "student_id": s.student_id,
        "amount": float(p.amount or 0), "discount": float(p.discount_amount or 0),
        "method": p.payment_method} for p, s in payment_rows]

    attendance_rows = (db.session.query(Attendance, Student, Class, Subject.name)
        .join(Student, Student.id == Attendance.student_id)
        .join(Class, Class.id == Attendance.class_id)
        .join(Subject, Subject.id == Class.subject_id)
        .filter(Attendance.attendance_date >= period, Attendance.attendance_date < next_period)
        .order_by(Attendance.attendance_date, Class.class_name, Student.name, Attendance.id).all())
    attendance_records = [{"date": a.attendance_date.isoformat(), "student": s.name,
        "student_id": s.student_id, "course": c.class_name, "batch": c.batch,
        "subject": subject, "status": a.status} for a, s, c, subject in attendance_rows]

    complaint_rows = (db.session.query(Complaint, Student)
        .join(Student, Student.id == Complaint.student_id)
        .filter(Complaint.complaint_date >= period, Complaint.complaint_date < next_period)
        .order_by(Complaint.created_at.desc(), Complaint.id.desc()).all())
    complaints = [{"date": x.complaint_date.isoformat() if x.complaint_date else "",
        "student": s.name, "student_id": s.student_id, "subject": x.subject,
        "description": x.description, "status": x.status} for x, s in complaint_rows]
    month_start_utc = datetime.combine(period, time.min, ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc).replace(tzinfo=None)
    next_month_utc = datetime.combine(next_period, time.min, ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc).replace(tzinfo=None)
    enquiries = [{"date": e.created_at.isoformat(sep=" ") if e.created_at else "",
        "name": e.name, "phone": e.phone, "status": e.status, "message": e.message}
        for e in Enquiry.query.filter(Enquiry.created_at >= month_start_utc,
            Enquiry.created_at < next_month_utc)
            .order_by(Enquiry.created_at.desc(), Enquiry.id.desc()).all()]

    present = sum(1 for x in attendance_records if x["status"] == "present")
    absent = sum(1 for x in attendance_records if x["status"] == "absent")
    fee = summary.get("fees", {})
    compact = {"period": month, "active_students": summary.get("students", 0),
        "active_teachers": summary.get("teachers", 0), "active_classes": summary.get("classes", 0),
        "fee_collected": fee.get("collected", 0), "fee_discounts": fee.get("discount", 0),
        "pending_fees": fee.get("pending", 0), "pending_students": fee.get("pending_students", 0),
        "payments_count": len(payments), "attendance_present": present, "attendance_absent": absent,
        "complaints": len(complaints), "open_complaints": sum(1 for x in complaints if x["status"] != "resolved"),
        "enquiries": len(enquiries), "new_enquiries": sum(1 for x in enquiries if x["status"] == "new")}
    total_attendance = present + absent
    compact["attendance_percent"] = round(100 * present / total_attendance, 1) if total_attendance else None
    fallback = (f"{month}: RMCTI has {compact['active_students']} active students, "
        f"{compact['active_teachers']} active teachers and {compact['active_classes']} active classes. "
        f"The institute recorded {len(payments)} fee payments totaling ₹{fee.get('collected', 0):,.2f}; "
        f"₹{fee.get('pending', 0):,.2f} remains pending across {fee.get('pending_students', 0)} students. "
        + (f"Attendance was {compact['attendance_percent']}% ({present} present, {absent} absent). " if total_attendance else "No attendance was recorded for this period. ")
        + f"There are {compact['open_complaints']} unresolved complaints and {compact['new_enquiries']} new enquiries to review.")
    cache_key = json.dumps(compact, sort_keys=True, ensure_ascii=False)
    cached_overview = _REPORT_OVERVIEW_CACHE.get(cache_key)
    if cached_overview:
        ai_summary, ai_source = cached_overview
    else:
        ai_summary, ai_source = fallback, "Built-in analysis"
        try:
            from .assistant import gemini_generate
            prompt = ("Write an accurate, concise institute management overview for the selected month in 4-6 short bullets, followed by 2 practical priorities. "
                "Use only the supplied aggregate facts. Do not invent causes, names, targets, or facts. Clearly state when a category has no data. "
                "Do not mention AI, Gemini, automation, or how this overview was produced.\n" +
                json.dumps(compact, ensure_ascii=False))
            generated = gemini_generate([{"role": "user", "parts": [{"text": prompt}]}],
                "You are an AI reporting analyst for a school administrator. Produce a clear, useful monthly report in plain text with bullets.",
                deadline=time_module.monotonic() + 18)
            parts = (((generated or {}).get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = "\n".join(p.get("text", "") for p in parts if p.get("text") and not p.get("thought")).strip()
            text = "\n".join(line for line in text.splitlines()
                if not re.search(r"\b(?:AI|Gemini|LLM|language model)\b", line, re.I)).strip()
            if text:
                ai_summary, ai_source = text[:6000], "Gemini"
        except Exception as exc:
            current_app.logger.info("Gemini report summary unavailable; using built-in summary (%s)", type(exc).__name__)
        _REPORT_OVERVIEW_CACHE[cache_key] = (ai_summary, ai_source)
        if len(_REPORT_OVERVIEW_CACHE) > 48:
            _REPORT_OVERVIEW_CACHE.pop(next(iter(_REPORT_OVERVIEW_CACHE)))

    return {"month": month, "summary": summary, "overview": ai_summary, "overview_source": ai_source,
        "students": students, "teachers": teachers, "classes": classes, "payments": payments,
        "attendance_records": attendance_records, "complaints": complaints, "enquiries": enquiries,
        "totals": compact}


def _report_export_response(month, kind):
    payload = _institute_report_payload(month)
    basename = f"rmcti-institute-report-{month}"
    if kind == "pdf":
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from xml.sax.saxutils import escape

        data = io.BytesIO()
        doc = SimpleDocTemplate(data, pagesize=landscape(A4), rightMargin=12*mm,
            leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm,
            title=f"RMCTI Institute Report {month}", author="RMCTI")
        font_path = os.path.join(os.path.dirname(__file__), "fonts", "NotoSansBengali.ttf")
        if "RMCTIReport" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("RMCTIReport", font_path))
        pdfmetrics.registerFontFamily("RMCTIReport", normal="RMCTIReport",
            bold="RMCTIReport", italic="RMCTIReport", boldItalic="RMCTIReport")
        report_font = "RMCTIReport"
        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"],
            fontName=report_font, fontSize=18, leading=22, textColor=colors.white))
        styles.add(ParagraphStyle(name="ReportPeriod", parent=styles["Normal"],
            fontName=report_font, fontSize=8, leading=11, textColor=colors.white, alignment=2))
        styles["Normal"].fontName = report_font
        styles["Heading2"].fontName = report_font
        styles.add(ParagraphStyle(name="ReportSubtitle", parent=styles["Normal"],
            fontName=report_font, textColor=colors.HexColor("#526174"), spaceAfter=8))
        styles.add(ParagraphStyle(name="ReportSection", parent=styles["Heading2"],
            fontName=report_font, textColor=colors.HexColor("#12345A"), spaceBefore=10, spaceAfter=5))
        styles.add(ParagraphStyle(name="ReportCell", parent=styles["BodyText"],
            fontName=report_font, fontSize=7, leading=9, wordWrap="CJK"))
        styles.add(ParagraphStyle(name="ReportHeaderCell", parent=styles["BodyText"],
            fontName=report_font, fontSize=7, leading=9, textColor=colors.white, wordWrap="CJK"))
        styles.add(ParagraphStyle(name="ReportOverview", parent=styles["BodyText"],
            fontName=report_font, fontSize=9, leading=13, spaceAfter=4))
        title = Table([[Paragraph("RMCTI  |  INSTITUTE MANAGEMENT REPORT", styles["ReportTitle"]),
            Paragraph(f"REPORTING PERIOD<br/><b>{escape(month)}</b>", styles["ReportPeriod"])]],
            colWidths=[205*mm, 62*mm], hAlign="LEFT")
        title.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,-1), colors.HexColor("#12345A")),
            ("TEXTCOLOR", (0,0), (-1,-1), colors.white), ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("LEFTPADDING", (0,0), (-1,-1), 10), ("RIGHTPADDING", (0,0), (-1,-1), 10),
            ("TOPPADDING", (0,0), (-1,-1), 10), ("BOTTOMPADDING", (0,0), (-1,-1), 10)]))
        story = [title, Spacer(1, 8), Paragraph("Management Overview", styles["ReportSection"])]
        overview = _report_overview_text(payload["overview"])
        for line in overview.splitlines() or ["No overview available."]:
            if line.strip():
                story.append(Paragraph(escape(line.strip()), styles["ReportOverview"]))
        story.extend([Spacer(1, 5), Paragraph("Monthly Summary", styles["ReportSection"])])
        summary_rows = [["Metric", "Value"]]
        for key, value in payload["totals"].items():
            label = str(key).replace("_", " ").title()
            if key in {"fee_collected", "fee_discounts", "pending_fees"}:
                value = f"₹{float(value or 0):,.2f}"
            elif key == "attendance_percent" and value is not None:
                value = f"{value}%"
            summary_rows.append([label, str(value)])
        tables = [
            ("Fee transactions", ["Date", "Receipt", "Student", "Student ID", "Amount", "Discount", "Method"], payload["payments"], ("date","receipt","student","student_id","amount","discount","method")),
            ("Attendance", ["Date", "Student", "Student ID", "Course", "Batch", "Subject", "Status"], payload["attendance_records"], ("date","student","student_id","course","batch","subject","status")),
            ("Students", ["Student ID", "Name", "Status", "Admission date", "Courses"], payload["students"], ("student_id","name","status","admission_date","courses")),
            ("Teachers", ["Teacher ID", "Name", "Status", "Qualification", "Weekly classes"], payload["teachers"], ("teacher_id","name","status","qualification","weekly_classes")),
            ("Classes", ["Course", "Batch", "Subject", "Status", "Course type", "Active students", "Active teachers"], payload["classes"], ("course","batch","subject","status","course_type","active_students","active_teachers")),
            ("Complaints", ["Date", "Student", "Student ID", "Subject", "Details", "Status"], payload["complaints"], ("date","student","student_id","subject","description","status")),
            ("Enquiries", ["Date", "Name", "Phone", "Status", "Message"], payload["enquiries"], ("date","name","phone","status","message")),
        ]

        def report_table(rows, widths=None):
            wrapped = [[Paragraph(escape(str(value if value is not None else "")),
                styles["ReportHeaderCell"] if row_index == 0 else styles["ReportCell"])
                for value in row] for row_index, row in enumerate(rows)]
            if widths is None:
                widths = [267*mm / max(1, len(rows[0]))] * max(1, len(rows[0]))
            table = Table(wrapped, colWidths=widths, repeatRows=1, splitByRow=1, splitInRow=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#12345A")),
                ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
                ("FONTSIZE", (0,0), (-1,-1), 7), ("LEADING", (0,0), (-1,-1), 9),
                ("GRID", (0,0), (-1,-1), .25, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F3F6FA")]),
                ("VALIGN", (0,0), (-1,-1), "TOP"),
                ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4),
                ("TOPPADDING", (0,0), (-1,-1), 4), ("BOTTOMPADDING", (0,0), (-1,-1), 4),
            ]))
            return table

        story.append(report_table(summary_rows, [115*mm, 145*mm]))
        story.append(Paragraph("The summary and detailed activity sections use records for the selected month. Student, teacher, and class registers show current records.", styles["ReportSubtitle"]))
        for title, headers, records, keys in tables:
            story.extend([Paragraph(title, styles["ReportSection"]),
                report_table([headers, *[[record.get(key, "") for key in keys] for record in records]])])
        def page_chrome(canvas, document):
            canvas.saveState()
            canvas.setFillColor(colors.HexColor("#526174"))
            canvas.setFont(report_font, 8)
            canvas.drawString(12*mm, 7*mm, f"RMCTI  ·  Institute report  ·  {month}")
            canvas.drawRightString(285*mm, 7*mm, f"Page {document.page}")
            canvas.restoreState()

        doc.build(story, onFirstPage=page_chrome, onLaterPages=page_chrome)
        data.seek(0)
        return send_file(data, mimetype="application/pdf", as_attachment=True, download_name=basename + ".pdf")

    if kind == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        columns = ["Record Type", "Reporting Period", "Date", "Reference", "Person ID", "Name",
            "Course", "Batch", "Subject", "Status", "Amount", "Discount", "Method", "Details", "Metric", "Value"]
        writer.writerow(columns)
        def csv_record(record_type, **values):
            if "PersonID" in values:
                values["Person ID"] = values.pop("PersonID")
            row = {"Record Type": record_type, "Reporting Period": month, **values}
            writer.writerow([_report_text(row.get(column, "")) for column in columns])

        csv_record("Institute Report", Details="RMCTI monthly institute report")
        csv_record("Management Overview", Details=_report_overview_text(payload["overview"]))
        csv_record("Data Scope", Details="Payments, attendance, complaints and enquiries cover the selected month.")
        csv_record("Data Scope", Details="Student, teacher and class registers show current records, not historical snapshots.")
        for key, value in payload["totals"].items():
            csv_record("Monthly Summary", Metric=key.replace("_", " ").title(), Value=value)
        for r in payload["payments"]:
            csv_record("Fee Transaction", Date=r["date"], Reference=r["receipt"], PersonID=r["student_id"],
                Name=r["student"], Amount=r["amount"], Discount=r["discount"], Method=r["method"])
        for r in payload["attendance_records"]:
            csv_record("Attendance", Date=r["date"], PersonID=r["student_id"], Name=r["student"],
                Course=r["course"], Batch=r["batch"], Subject=r["subject"], Status=r["status"])
        for r in payload["students"]:
            csv_record("Student Register", Date=r["admission_date"], PersonID=r["student_id"],
                Name=r["name"], Status=r["status"], Details=r["courses"])
        for r in payload["teachers"]:
            csv_record("Teacher Register", PersonID=r["teacher_id"], Name=r["name"], Status=r["status"],
                Details=r["qualification"], Metric="Weekly classes", Value=r["weekly_classes"])
        for r in payload["classes"]:
            csv_record("Class Register", Name=r["course"], Course=r["course"], Batch=r["batch"],
                Subject=r["subject"], Status=r["status"], Details=r["course_type"],
                Metric="Active students / teachers", Value=f"{r['active_students']} / {r['active_teachers']}")
        for r in payload["complaints"]:
            csv_record("Complaint", Date=r["date"], PersonID=r["student_id"], Name=r["student"],
                Subject=r["subject"], Status=r["status"], Details=r["description"])
        for r in payload["enquiries"]:
            csv_record("Website Enquiry", Date=r["date"], Name=r["name"], Status=r["status"],
                Reference=r["phone"], Details=r["message"])
        data = io.BytesIO(("\ufeff" + stream.getvalue()).encode("utf-8"))
        return send_file(data, mimetype="text/csv; charset=utf-8", as_attachment=True, download_name=basename + ".csv")

    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.table import Table, TableStyleInfo
    def excel_value(value):
        value = _report_text(value)
        return ILLEGAL_CHARACTERS_RE.sub("", value)[:32767] if isinstance(value, str) else value
    wb = Workbook()
    wb.properties.title = f"RMCTI Institute Report {month}"
    wb.properties.subject = "Monthly institute management report"
    navy, blue, pale, white = "12345A", "1D4E78", "EAF1F8", "FFFFFF"
    overview_sheet = wb.active
    overview_sheet.title = "Overview"
    overview_sheet.sheet_view.showGridLines = False
    overview_sheet.merge_cells("A1:G1")
    overview_sheet["A1"] = "RMCTI  |  INSTITUTE MANAGEMENT REPORT"
    overview_sheet["A1"].font = Font(name="Aptos Display", size=18, bold=True, color=white)
    overview_sheet["A1"].fill = PatternFill("solid", fgColor=navy)
    overview_sheet["A1"].alignment = Alignment(vertical="center")
    overview_sheet.row_dimensions[1].height = 34
    overview_sheet.merge_cells("A2:G2")
    overview_sheet["A2"] = f"MONTHLY REPORT  ·  {month}"
    overview_sheet["A2"].font = Font(name="Aptos", size=11, bold=True, color=blue)
    overview_sheet["A2"].fill = PatternFill("solid", fgColor=pale)
    overview_sheet.row_dimensions[2].height = 24
    overview_sheet.merge_cells("A4:G4")
    overview_sheet["A4"] = "MANAGEMENT OVERVIEW"
    overview_sheet["A4"].font = Font(bold=True, color=white, size=11)
    overview_sheet["A4"].fill = PatternFill("solid", fgColor=blue)
    overview_sheet.merge_cells("A5:G8")
    overview_sheet["A5"] = excel_value(_report_overview_text(payload["overview"]))
    overview_sheet["A5"].alignment = Alignment(wrap_text=True, vertical="top")
    overview_sheet["A5"].font = Font(name="Aptos", size=11, color="26364A")
    overview_sheet["A5"].fill = PatternFill("solid", fgColor="F7F9FC")
    overview_sheet.row_dimensions[5].height = 28
    overview_sheet.row_dimensions[6].height = 28
    overview_sheet.row_dimensions[7].height = 28
    overview_sheet.row_dimensions[8].height = 28
    overview_sheet.merge_cells("A10:G10")
    overview_sheet["A10"] = "KEY MONTHLY FIGURES"
    overview_sheet["A10"].font = Font(bold=True, color=white, size=11)
    overview_sheet["A10"].fill = PatternFill("solid", fgColor=blue)
    overview_metrics = [
        ("Fee Collected", payload["totals"].get("fee_collected", 0)),
        ("Pending Fees", payload["totals"].get("pending_fees", 0)),
        ("Active Students", payload["totals"].get("active_students", 0)),
        ("Active Teachers", payload["totals"].get("active_teachers", 0)),
        ("Active Classes", payload["totals"].get("active_classes", 0)),
        ("Attendance Rate", payload["totals"].get("attendance_percent")),
    ]
    for idx, (label, value) in enumerate(overview_metrics):
        row, col = 12 + (idx // 3) * 2, 1 + (idx % 3) * 2
        overview_sheet.cell(row, col, label).font = Font(bold=True, color=navy, size=9)
        overview_sheet.cell(row, col).fill = PatternFill("solid", fgColor=pale)
        overview_sheet.merge_cells(start_row=row, start_column=col, end_row=row, end_column=col+1)
        value_cell = overview_sheet.cell(row+1, col, value if value is not None else "N/A")
        overview_sheet.merge_cells(start_row=row+1, start_column=col, end_row=row+1, end_column=col+1)
        value_cell.font = Font(bold=True, color=navy, size=14)
        value_cell.alignment = Alignment(vertical="center")
        if label in {"Fee Collected", "Pending Fees"}:
            value_cell.number_format = '₹#,##0.00;[Red]-₹#,##0.00'
        elif label == "Attendance Rate" and value is not None:
            value_cell.number_format = '0.0"%"'
    overview_sheet.merge_cells("A17:G17")
    overview_sheet["A17"] = "REPORT SCOPE"
    overview_sheet["A17"].font = Font(bold=True, color=white, size=10)
    overview_sheet["A17"].fill = PatternFill("solid", fgColor=blue)
    overview_sheet.merge_cells("A18:G18")
    overview_sheet["A18"] = "Payments, attendance, complaints and enquiries cover the selected month. Student, teacher and class registers show current records."
    overview_sheet["A18"].alignment = Alignment(wrap_text=True, vertical="top")
    overview_sheet.row_dimensions[18].height = 32
    for column in "ABCDEFG":
        overview_sheet.column_dimensions[column].width = 18
    overview_sheet.sheet_properties.pageSetUpPr.fitToPage = True
    overview_sheet.page_setup.fitToWidth = 1
    overview_sheet.page_setup.fitToHeight = 1

    summary_sheet = wb.create_sheet("Monthly Summary")
    summary_sheet.append(["Metric", "Value"])
    for key, value in payload["totals"].items():
        summary_sheet.append([key.replace("_", " ").title(), value])
    sheets = [
        ("Fee Transactions", ["Date", "Receipt", "Student", "Student ID", "Amount", "Discount", "Method"], payload["payments"], ("date","receipt","student","student_id","amount","discount","method")),
        ("Attendance", ["Date", "Student", "Student ID", "Course", "Batch", "Subject", "Status"], payload["attendance_records"], ("date","student","student_id","course","batch","subject","status")),
        ("Student Register", ["Student ID", "Name", "Status", "Admission Date", "Courses"], payload["students"], ("student_id","name","status","admission_date","courses")),
        ("Teacher Register", ["Teacher ID", "Name", "Status", "Qualification", "Weekly Classes"], payload["teachers"], ("teacher_id","name","status","qualification","weekly_classes")),
        ("Class Register", ["Course", "Batch", "Subject", "Status", "Course Type", "Active Students", "Active Teachers"], payload["classes"], ("course","batch","subject","status","course_type","active_students","active_teachers")),
        ("Complaints", ["Date", "Student", "Student ID", "Subject", "Details", "Status"], payload["complaints"], ("date","student","student_id","subject","description","status")),
        ("Enquiries", ["Date", "Name", "Phone", "Status", "Message"], payload["enquiries"], ("date","name","phone","status","message"))]
    for name, headers, rows, keys in sheets:
        ws = wb.create_sheet(name)
        ws.append(headers)
        for record in rows:ws.append([excel_value(record[k]) for k in keys])
    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        if ws.title != "Overview":
            ws.freeze_panes = "A2"
        for cell in ws[1]:
            cell.font = Font(name="Aptos", color=white, bold=True)
            cell.fill = PatternFill("solid", fgColor=navy)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        if ws.title == "Monthly Summary":
            ws.auto_filter.ref = ws.dimensions
            ws.column_dimensions["A"].width = 28
            ws.column_dimensions["B"].width = 20
            for row in ws.iter_rows(min_row=2):
                metric = str(row[0].value or "").lower().replace(" ", "_")
                if metric in {"fee_collected", "fee_discounts", "pending_fees"}:
                    row[1].number_format = '₹#,##0.00;[Red]-₹#,##0.00'
                elif metric == "attendance_percent":
                    row[1].number_format = '0.0"%"'
        elif ws.title == "Fee Transactions":
            for row in ws.iter_rows(min_row=2, min_col=5, max_col=6):
                for cell in row:
                    cell.number_format = '₹#,##0.00;[Red]-₹#,##0.00'
        if ws.title not in {"Overview", "Monthly Summary"}:
            for column in ws.columns:
                letter = column[0].column_letter
                width = min(44, max(12, max((len(str(cell.value or "")) for cell in column[:200]), default=10) + 2))
                ws.column_dimensions[letter].width = width
            if ws.max_row > 1:
                table = Table(displayName="Report" + re.sub(r"[^A-Za-z0-9]", "", ws.title), ref=ws.dimensions)
                table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showFirstColumn=False,
                    showLastColumn=False, showRowStripes=True, showColumnStripes=False)
                ws.add_table(table)
            else:
                ws.auto_filter.ref = ws.dimensions
        if ws.title == "Monthly Summary":
            for row in ws.iter_rows(min_row=2):
                metric = str(row[0].value or "").lower().replace(" ", "_")
                if metric in {"fee_collected", "fee_discounts", "pending_fees"}:
                    row[1].number_format = '₹#,##0.00;[Red]-₹#,##0.00'
                elif metric == "attendance_percent":
                    row[1].number_format = '0.0"%"'
            table = Table(displayName="MonthlySummaryTable", ref=ws.dimensions)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            ws.add_table(table)
    data = io.BytesIO()
    wb.save(data)
    data.seek(0)
    return send_file(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=basename + ".xlsx")


def _parse_report_month():
    raw = str(request.args.get("month") or today_ist().strftime("%Y-%m"))
    try:
        date.fromisoformat(raw + "-01")
    except ValueError:
        return None
    return raw


@api.get("/admin/reports/full")
@roles("admin")
def admin_full_report():
    month = _parse_report_month()
    if not month:return err("Invalid month. Use YYYY-MM")
    try:return ok(_institute_report_payload(month))
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not build full institute report")
        return err("Could not build the full institute report", 500)


@api.get("/admin/reports/export.csv")
@roles("admin")
def admin_report_csv():
    month = _parse_report_month()
    if not month:return err("Invalid month. Use YYYY-MM")
    try:return _report_export_response(month, "csv")
    except Exception:
        db.session.rollback();current_app.logger.exception("CSV institute report export failed")
        return err("Could not export the institute report", 500)


@api.get("/admin/reports/export.xlsx")
@roles("admin")
def admin_report_xlsx():
    month = _parse_report_month()
    if not month:return err("Invalid month. Use YYYY-MM")
    try:return _report_export_response(month, "xlsx")
    except Exception:
        db.session.rollback();current_app.logger.exception("Excel institute report export failed")
        return err("Could not export the institute report", 500)


@api.get("/admin/reports/export.pdf")
@roles("admin")
def admin_report_pdf():
    month = _parse_report_month()
    if not month:return err("Invalid month. Use YYYY-MM")
    try:return _report_export_response(month, "pdf")
    except Exception:
        db.session.rollback();current_app.logger.exception("PDF institute report export failed")
        return err("Could not export the institute report", 500)


@api.get("/admin/analytics")
@roles("admin")
def admin_analytics():
    today = today_ist().replace(day=1)
    months = []
    cursor = today
    for _ in range(6):
        months.append(cursor)
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    months = sorted(months)

    month_labels = [m.strftime("%b") for m in months]
    collection_rows = (db.session.query(FeePayment.fee_month,
            func.coalesce(func.sum(FeePayment.amount), 0),
            func.coalesce(func.sum(FeePayment.discount_amount), 0))
        .filter(FeePayment.fee_month.in_(months)).group_by(FeePayment.fee_month).all())
    collection_map = {m: (Decimal(str(v or 0)), Decimal(str(d or 0))) for m, v, d in collection_rows}
    collections = [float(collection_map.get(m, (Decimal("0.00"), Decimal("0.00")))[0]) for m in months]
    discounts = [float(collection_map.get(m, (Decimal("0.00"), Decimal("0.00")))[1]) for m in months]
    credited = [collections[i] + discounts[i] for i in range(len(months))]

    growth_rows=(db.session.query(Student.admission_date,func.count(Student.id))
        .filter(Student.status=="active",Student.admission_date.isnot(None))
        .group_by(Student.admission_date).all())
    growth_by_date={d:c for d,c in growth_rows}
    running=0; student_growth=[]
    for m in months:
        month_end=(m+timedelta(days=32)).replace(day=1)-timedelta(days=1)
        running += sum(c for d,c in growth_by_date.items() if d<=month_end)
        student_growth.append(running)

    month_start = months[0]
    attendance_rows = Attendance.query.filter(Attendance.attendance_date >= month_start).all()
    class_ids = {x.class_id for x in attendance_rows}
    classes = {c.id: c for c in Class.query.filter(Class.id.in_(class_ids or [-1])).all()}
    subjects = {s.id: s for s in Subject.query.filter(Subject.id.in_({c.subject_id for c in classes.values()} or {-1})).all()}
    buckets = {}
    for row in attendance_rows:
        b = buckets.setdefault(row.class_id, [0, 0])
        if row.status == "present": b[0] += 1
        elif row.status == "absent": b[1] += 1
    attendance = []
    for cid, (present, absent) in buckets.items():
        total = present + absent
        c = classes.get(cid)
        s = subjects.get(c.subject_id) if c else None
        attendance.append({"name": (s.name if s else (c.class_name if c else "Course")), "attendance_percent": round(present / total * 100) if total else 0})
    attendance.sort(key=lambda x: (-x["attendance_percent"], x["name"].lower()))

    return ok({
        "months": month_labels,
        "collection": collections,
        "discount": discounts,
        "credited": credited,
        "student_growth": student_growth,
        "attendance": attendance,
    })


@api.get("/teachers")
@roles("admin")
def teachers():
    q=request.args.get("q","").strip();st=request.args.get("status")
    query=Teacher.query
    if q: query=query.filter(or_(Teacher.teacher_id.like(f"%{q}%"),Teacher.name.like(f"%{q}%"),Teacher.phone.like(f"%{q}%"),Teacher.email.like(f"%{q}%")))
    if st in ("active","inactive"):query=query.filter_by(status=st)
    return ok(_teacher_objs_bulk(query.order_by(Teacher.name).limit(_bounded_limit()).all()))
@api.get("/teachers/<int:id>")
@roles("admin")
def teacher(id):
    t=Teacher.query.get(id);return ok(teacher_obj(t)) if t else err("Teacher not found",404)
@api.post("/teachers")
@roles("admin")
def add_teacher():
    b=request.get_json() or {};name=str(b.get("name","")).strip();pw=str(b.get("password","")).strip()
    if not name:return err("Full name is required")
    if not pw:return err("Password is required. Generate or enter a password before registering.")
    last=Teacher.query.order_by(Teacher.id.desc()).first()
    try:last_no=int(last.teacher_id.rsplit("-",1)[-1]) if last and last.teacher_id.rsplit("-",1)[-1].isdigit() else Teacher.query.count()
    except Exception:last_no=Teacher.query.count()
    tid=f"TCH-{last_no+1:05d}";username=tid
    if User.query.filter_by(username=username).first():return err("Teacher ID already exists. Please try again.",409)
    try:
        u=User(username=username,password_hash=hp(pw),role="teacher");db.session.add(u);db.session.flush()
        t=Teacher(user_id=u.id,teacher_id=tid,name=name,photo=b.get("photo"),gender=b.get("gender"),dob=pd(b.get("dob")),phone=b.get("phone"),email=b.get("email"),address=b.get("address"),aadhaar_number=_clean_aadhaar(b.get("aadhaar_number")),qualification=b.get("qualification"),experience=b.get("experience"),joining_date=pd(b.get("joining_date")));db.session.add(t);db.session.flush();audit(current_user().id,"register","teacher",t.id,tid);db.session.commit()
        return ok({"teacher":teacher_obj(t),"credentials":{"username":username,"temporary_password":pw}},"Teacher registered successfully",201)
    except Exception:
        db.session.rollback();return err("Could not register teacher")

@api.put("/teachers/<int:id>")
@roles("admin")
def edit_teacher(id):
    t=Teacher.query.get(id)
    if not t:return err("Teacher not found",404)
    u=User.query.get(t.user_id)
    b=request.get_json(silent=True) or {}
    try:
        for k in ("name","photo","gender","phone","email","address","qualification","experience","status"):
            if k in b:setattr(t,k,b[k])
        if "aadhaar_number" in b:t.aadhaar_number=_clean_aadhaar(b.get("aadhaar_number"))
        if t.status not in ("active","inactive"): return err("Invalid teacher status")
        if "dob" in b:t.dob=pd(b.get("dob"))
        if "joining_date" in b:t.joining_date=pd(b.get("joining_date"))
        if "password" in b and str(b.get("password") or "").strip():
            u.password_hash=hp(str(b.get("password")).strip())
        if u:
            u.is_active=(t.status=="active")
        audit(current_user().id,"update","teacher",t.id,t.teacher_id);
        db.session.commit()
        return ok(teacher_obj(t),"Teacher updated")
    except (TypeError,ValueError):
        db.session.rollback();return err("Invalid teacher details")
    except Exception:
        db.session.rollback();return err("Could not update teacher")
@api.delete("/teachers/<int:id>")
@roles("admin")
def remove_teacher(id):
    t=Teacher.query.get(id)
    if not t:return err("Teacher not found",404)
    t.status="inactive";u=User.query.get(t.user_id);u.is_active=False
    for x in TeacherClass.query.filter_by(teacher_id=t.id).all():x.status="inactive"
    audit(current_user().id,"unregister","teacher",t.id,t.teacher_id);db.session.commit();return ok(message="Teacher unregistered successfully")


@api.get("/schedule-exceptions")
@roles("admin")
def schedule_exceptions():
    cid=request.args.get("class_id",type=int)
    ws=request.args.get("week_start")
    if not cid:return err("class_id is required")
    try: week=date.fromisoformat(ws) if ws else _week_start(today_ist())
    except Exception:return err("Invalid week_start")
    rows=_schedule_overrides(cid,week)
    return ok([{"id":x.id,"allocation_id":x.allocation_id,"kind":x.kind,"week_start":x.week_start.isoformat(),
                "schedule_date":x.schedule_date.isoformat() if x.schedule_date else None,
                "target_date":x.target_date.isoformat() if x.target_date else None,
                "start_time":x.start_time.strftime("%H:%M") if x.start_time else None,
                "end_time":x.end_time.strftime("%H:%M") if x.end_time else None,
                "teacher_id":x.teacher_id} for x in rows])

@api.get("/admin/schedule-calendar")
@roles("admin")
def admin_schedule_calendar():
    try:
        start=date.fromisoformat(request.args.get("week_start") or _week_start(today_ist()).isoformat())
    except Exception:
        return err("Invalid week_start")
    classes=Class.query.filter_by(status="active").order_by(Class.class_name.asc()).all()
    if not classes:
        return ok([])
    class_ids=[c.id for c in classes]
    schedules=_effective_class_schedule_bulk(classes,start,7)
    subjects={s.id:s.name for s in Subject.query.filter(
        Subject.id.in_({c.subject_id for c in classes})
    ).all()}
    exceptions=ScheduleException.query.filter(
        ScheduleException.class_id.in_(class_ids),
        ScheduleException.week_start==_week_start(start),
    ).all()
    changes_by_class={cid:[] for cid in class_ids}
    for x in exceptions:
        changes_by_class.setdefault(x.class_id,[]).append({
            "id":x.id,"allocation_id":x.allocation_id,"kind":x.kind,
            "week_start":x.week_start.isoformat(),
            "schedule_date":x.schedule_date.isoformat() if x.schedule_date else None,
            "target_date":x.target_date.isoformat() if x.target_date else None,
            "start_time":x.start_time.strftime("%H:%M") if x.start_time else None,
            "end_time":x.end_time.strftime("%H:%M") if x.end_time else None,
            "teacher_id":x.teacher_id,
        })
    return ok([{
        "class_id":c.id,"class_name":c.class_name,"batch":c.batch,
        "subject":subjects.get(c.subject_id, ""),"room":c.room,
        "schedule":schedules.get(c.id,[]),"changes":changes_by_class.get(c.id,[]),
    } for c in classes])

@api.post("/schedule-exceptions")
@roles("admin")
def create_schedule_exception():
    b=request.get_json(silent=True) or {}
    try:
        cid=int(b["class_id"]); c=Class.query.get(cid)
        if not c or c.status!="active":return err("Course not found",404)
        kind=str(b.get("kind","")).strip().lower()
        if kind not in ("delete","extra","weekly_time"):return err("Invalid schedule action")
        today=today_ist()
        ws=date.fromisoformat(str(b["week_start"]))
        allocation_id=int(b["allocation_id"]) if b.get("allocation_id") else None
        schedule_date=date.fromisoformat(b["schedule_date"]) if b.get("schedule_date") else None
        target_date=date.fromisoformat(b["target_date"]) if b.get("target_date") else None
        teacher_id=int(b["teacher_id"]) if b.get("teacher_id") else None
        start_time=pt(b["start_time"],True) if b.get("start_time") else None
        end_time=pt(b["end_time"],True) if b.get("end_time") else None

        tc=None
        if allocation_id:
            tc=TeacherClass.query.get(allocation_id)
            if not tc or tc.class_id!=cid or tc.status!="active":
                return err("Class schedule not found",404)

        if kind in ("reschedule","weekly_time") and (not allocation_id or not schedule_date or not target_date):
            return err("Select the class, original date and new date")
        if kind in ("reschedule","weekly_time","extra") and (not start_time or not end_time or start_time>=end_time):
            return err("Choose a valid start and end time")
        if kind=="delete" and (not allocation_id or not schedule_date):
            return err("Select the class and the date to delete")
        if kind in ("delete","weekly_time"):
            if _week_start(schedule_date)!=ws:
                return err("Selected class date must belong to the selected week")
            # Validate against the actual effective schedule, not just the recurring
            # weekday. This also works when an earlier one-week change moved the class.
            actual=_effective_class_schedule(c,ws,7)
            if not any(x.get("allocation_id")==tc.id and x.get("date")==schedule_date.isoformat() for x in actual):
                return err("The selected date is not an active scheduled occurrence for this class")
        if kind=="reschedule":
            if _week_start(schedule_date)!=ws:
                return err("Original date must belong to the selected week")
        if kind=="extra":
            if not schedule_date:
                return err("Choose the extra class date")
            if schedule_date < today:
                return err("An extra class cannot be scheduled in the past")
            if schedule_date == today:
                now_local = datetime.now(ZoneInfo("Asia/Kolkata")).time().replace(second=0, microsecond=0)
                if start_time <= now_local:
                    return err("For today's extra class, choose a start time that is still in the future")
            if _week_start(schedule_date) != ws:
                return err("The selected week must match the extra class date")
        if kind=="extra" and not teacher_id:
            return err("Select the teacher for the extra class")
        if teacher_id:
            t=Teacher.query.filter_by(id=teacher_id,status="active").first()
            if not t:return err("Teacher not found or inactive",404)

        # Keep the recurring schedule safe from teacher clashes.
        chosen_teacher=teacher_id or (tc.teacher_id if tc else None)
        chosen_day=target_date.weekday() if target_date else (schedule_date.weekday() if schedule_date else None)
        if chosen_teacher and chosen_day is not None and start_time and end_time:
            conflict=_schedule_conflict(chosen_teacher,cid,chosen_day,start_time,end_time,
                                        exclude_id=allocation_id if kind in ("reschedule","weekly_time") else None)
            if conflict:return err("This teacher already has another class at the selected time")

        if kind=="reschedule":
            # Move one occurrence only; this works across week/month boundaries.
            ScheduleException.query.filter_by(class_id=cid,allocation_id=allocation_id,schedule_date=schedule_date,kind="reschedule").delete(synchronize_session=False)
            ex=ScheduleException(class_id=cid,allocation_id=allocation_id,week_start=ws,schedule_date=schedule_date,target_date=target_date,start_time=start_time,end_time=end_time,teacher_id=teacher_id or tc.teacher_id,created_by=current_user().id,kind="reschedule")
            db.session.add(ex)
            audit(current_user().id,"reschedule","teacher_class",tc.id,f"{c.class_name}: occurrence moved from {schedule_date.isoformat()} to {target_date.isoformat()}")
            db.session.commit()
            return ok({"id":ex.id,"kind":"reschedule","permanent":False},"Class occurrence rescheduled",200)

        if kind=="weekly_time":
            # This week only. The next week automatically falls back to TeacherClass.
            # Replace an existing weekly override for this allocation/date.
            old=ScheduleException.query.filter_by(class_id=cid,allocation_id=allocation_id,
                                                   week_start=ws,kind="weekly_time").all()
            for x in old:
                db.session.delete(x)
            ex=ScheduleException(class_id=cid,allocation_id=allocation_id,week_start=ws,
                schedule_date=schedule_date,target_date=target_date,start_time=start_time,end_time=end_time,
                teacher_id=tc.teacher_id,created_by=current_user().id,kind="weekly_time")
            db.session.add(ex)
            # A moved occurrence is a new session on the target date. Remove any
            # attendance recorded against the old occurrence so reports do not
            # count the same class on both dates. The new date starts unmarked.
            Attendance.query.filter(
                Attendance.class_id == cid,
                Attendance.attendance_date == schedule_date,
                Attendance.session_start_time == tc.start_time,
                Attendance.session_end_time == tc.end_time
            ).delete(synchronize_session=False)
            audit(current_user().id,"schedule_change","schedule_exception",None,
                  f"Weekly-only change for {c.class_name} on {schedule_date.isoformat()} -> {target_date.isoformat()}; old attendance cleared")
            db.session.commit()
            return ok({"id":ex.id,"kind":"weekly_time","permanent":False},
                      "This week's class was changed. Next week will use the normal schedule.",201)

        if kind=="delete":
            old=ScheduleException.query.filter_by(class_id=cid,allocation_id=allocation_id,
                                                   week_start=ws,schedule_date=schedule_date,kind="delete").first()
            if old:return err("That class is already deleted for this week")
            ex=ScheduleException(class_id=cid,allocation_id=allocation_id,week_start=ws,
                schedule_date=schedule_date,kind="delete",teacher_id=tc.teacher_id,created_by=current_user().id)
        else: # extra
            ex=ScheduleException(class_id=cid,allocation_id=None,week_start=ws,
                schedule_date=schedule_date,target_date=None,kind="extra",start_time=start_time,end_time=end_time,
                teacher_id=teacher_id,created_by=current_user().id)
        db.session.add(ex)
        audit(current_user().id,"schedule_change","schedule_exception",None,
              f"{kind} for {c.class_name} week {ws}")
        db.session.commit()
        return ok({"id":ex.id,"kind":kind},"Schedule updated for this week.",201)
    except ValueError:
        db.session.rollback();return err("Invalid date or time")
    except Exception:
        db.session.rollback();return err("Could not save the schedule change",500)

@api.delete("/schedule-exceptions/<int:id>")
@roles("admin")
def delete_schedule_exception(id):
    ex=ScheduleException.query.get(id)
    if not ex:return err("Schedule change not found",404)
    db.session.delete(ex);db.session.commit();return ok(message="Schedule change removed")

@api.get("/classes")
@roles("admin","teacher","student")
def classes():
    # The public/admin application should only ever receive active classes.
    # A deactivated class is permanently deleted by the admin mutation above.
    q=request.args.get("q","").strip()
    query=Class.query.filter_by(status="active")
    if request.args.get("include_unassigned") not in ("1","true","yes"):
        query=query.join(TeacherClass,TeacherClass.class_id==Class.id).filter(TeacherClass.status=="active").distinct()
    if q:query=query.filter(or_(Class.class_name.like(f"%{q}%"),Class.batch.like(f"%{q}%")))
    class_rows=query.order_by(Class.class_name,Class.batch).limit(_bounded_limit()).all()
    rows=_class_objs_bulk(class_rows)
    if request.args.get("include_current") in ("1","true","yes"):
        now=datetime.now(ZoneInfo("Asia/Kolkata")); by_id={x["id"]:x for x in rows}
        schedules_by_class=_effective_class_schedule_bulk(class_rows,now.date(),1)
        for c in class_rows:
            current=[x for x in schedules_by_class.get(c.id,[])
                     if x.get("date")==now.date().isoformat() and x.get("start_time")<=now.strftime("%H:%M")<=x.get("end_time")]
            row=by_id.get(c.id)
            if row:
                row["current_schedules"]=current
                row["is_ongoing"]=bool(current)
    return ok(rows)
@api.get("/classes/<int:id>")
@roles("admin")
def get_class(id):
    c=Class.query.get(id)
    if not c or c.status!="active":return err("Course not found",404)
    students=(Student.query.join(StudentClass,StudentClass.student_id==Student.id)
              .filter(StudentClass.class_id==id,StudentClass.status=="active")
              .order_by(Student.name.asc()).all())
    data=class_obj(c)
    data["students"]=[{"id":s.id,"student_id":s.student_id,"name":s.name,"phone":s.phone,"status":s.status} for s in students]
    return ok(data)


@api.get("/classes/<int:id>/schedule-week")
@roles("admin","teacher","student")
def class_schedule_week(id):
    c=Class.query.get(id)
    if not c or c.status!="active":return err("Course not found",404)
    ws=request.args.get("week_start")
    try:start=date.fromisoformat(ws) if ws else _week_start(today_ist())
    except Exception:return err("Invalid week_start")
    return ok(_effective_class_schedule(c,start,7))

@api.delete("/student-classes/<int:id>")
@roles("admin")
def remove_student_class(id):
    sc=StudentClass.query.filter_by(id=id).with_for_update().first()
    if not sc:return err("Class assignment not found",404)
    if sc.completed_at:
        student = db.session.get(Student, sc.student_id)
        _archive_completed_fee_period(sc, student.admission_date if student else None)
    sc.status="inactive"
    sc.completed_at = None
    db.session.commit()
    return ok(message="Student removed from course")

def _end_student_assignment(class_id, student_id, *, completed=False):
    assignment = (StudentClass.query.filter_by(class_id=class_id, student_id=student_id, status="active")
                  .with_for_update().first())
    if not assignment:
        return err("Active student assignment not found", 404)
    assignment.status = "inactive"
    assignment.completed_at = datetime.utcnow() if completed else None
    if completed:
        audit(current_user().id, "complete", "student_class", assignment.id)
    db.session.commit()
    return ok(message="Course marked complete" if completed else "Student removed from course")


@api.delete("/classes/<int:class_id>/students/<int:student_id>")
@roles("admin")
def remove_student_from_class(class_id,student_id):
    return _end_student_assignment(class_id, student_id)


@api.post("/classes/<int:class_id>/students/<int:student_id>/complete")
@roles("admin")
def complete_student_course(class_id, student_id):
    return _end_student_assignment(class_id, student_id, completed=True)


@api.post("/classes")
@roles("admin")
def add_class():
    b=request.get_json() or {}
    try:
        course_type=str(b.get("course_type") or "paid").strip().lower()
        if course_type not in ("paid","free"): return err("Course type must be paid or free")
        c=Class(class_name=str(b["class_name"]).strip(),batch=str(b["batch"]).strip(),subject_id=int(b["subject_id"]),room=b.get("room"),max_students=int(b.get("max_students",30)),course_type=course_type)
        db.session.add(c);db.session.flush();audit(current_user().id,"create","class",c.id,f"{c.class_name} ({course_type})");db.session.commit();return ok(class_obj(c),"Class created",201)
    except Exception:db.session.rollback();return err("Invalid class data")
def _permanently_delete_class(c):
    """Remove a class and every class-owned record so it cannot surface anywhere."""
    cid=c.id
    # Clear optional complaint references explicitly; this keeps the behavior
    # correct even on MySQL installs where the SET NULL FK was not recreated.
    Complaint.query.filter_by(class_id=cid).update({Complaint.class_id:None}, synchronize_session=False)
    TeacherClass.query.filter_by(class_id=cid).delete(synchronize_session=False)
    StudentClass.query.filter_by(class_id=cid).delete(synchronize_session=False)
    FeeStructure.query.filter_by(class_id=cid).delete(synchronize_session=False)
    Homework.query.filter_by(class_id=cid).delete(synchronize_session=False)
    Classwork.query.filter_by(class_id=cid).delete(synchronize_session=False)
    Attendance.query.filter_by(class_id=cid).delete(synchronize_session=False)
    audit(current_user().id,"delete","class",cid,f"Deleted course {c.class_name} · {c.batch}")
    db.session.delete(c)

@api.put("/classes/<int:id>")
@roles("admin")
def edit_class(id):
    c=Class.query.get(id)
    if not c:return err("Class not found",404)
    b=request.get_json() or {}
    # "Inactive" is treated as permanent deletion everywhere.
    if str(b.get("status", "")).lower() == "inactive":
        try:
            _permanently_delete_class(c)
            db.session.commit()
            return ok(message="Class deleted permanently")
        except Exception:
            db.session.rollback()
            return err("Could not delete class. Please try again.",500)
    for k in ("class_name","batch","room"):
        if k in b:setattr(c,k,str(b[k]).strip())
    if "course_type" in b:
        course_type=str(b.get("course_type") or "").strip().lower()
        if course_type not in ("paid","free"): return err("Course type must be paid or free")
        c.course_type=course_type
        if course_type=="free":
            FeeStructure.query.filter_by(class_id=c.id).update({FeeStructure.status:"inactive"},synchronize_session=False)
    if "subject_name" in b:
        n=str(b.get("subject_name") or "").strip()
        if not n:return err("Subject name is required")
        existing=Subject.query.filter(func.lower(Subject.name)==n.lower()).first()
        if existing:c.subject_id=existing.id
        else:
            sub=Subject(name=n);db.session.add(sub);db.session.flush();c.subject_id=sub.id
    elif "subject_id" in b:
        c.subject_id=int(b["subject_id"])
    if "max_students" in b:c.max_students=int(b["max_students"])
    c.status="active"
    db.session.commit();return ok(class_obj(c),"Class updated")

@api.delete("/classes/<int:id>")
@roles("admin")
def deactivate_class(id):
    c=Class.query.get(id)
    if not c:return err("Class not found",404)
    try:
        _permanently_delete_class(c)
        db.session.commit()
        return ok(message="Class deleted permanently")
    except Exception:
        db.session.rollback()
        return err("Could not delete class. Please try again.",500)

def _schedule_conflict(teacher_id, class_id, day, start, end, exclude_id=None):
    """Return None for all overlaps.

    RMCTI intentionally allows concurrent allocations: a teacher may be
    assigned to multiple courses at the same time and multiple courses may
    run in the same room/time slot. The timetable is an allocation list, not
    a resource-capacity validator.
    """
    return None

@api.post("/teacher-classes")
@roles("admin")
def add_allocation():
    b=request.get_json() or {}
    try:
        raw_teacher_ids=b.get("teacher_ids")
        if isinstance(raw_teacher_ids,list):
            teacher_ids=[]
            for value in raw_teacher_ids:
                try: teacher_ids.append(int(value))
                except (TypeError,ValueError): pass
            teacher_ids=list(dict.fromkeys(teacher_ids))
        else:
            teacher_ids=[int(b["teacher_id"])] if b.get("teacher_id") else []

        raw_class_ids=b.get("class_ids")
        if isinstance(raw_class_ids,list):
            class_ids=[]
            for value in raw_class_ids:
                try: class_ids.append(int(value))
                except (TypeError,ValueError): pass
            class_ids=list(dict.fromkeys(class_ids))
        else:
            class_ids=[int(b["class_id"])] if b.get("class_id") else []
        # New UI supports a different time for every selected day.
        # Keep the old single-time payload as a backwards-compatible fallback.
        raw_day_schedules=b.get("day_schedules")
        day_schedules=[]
        if isinstance(raw_day_schedules,list) and raw_day_schedules:
            for row in raw_day_schedules:
                try:
                    day=int(row.get("day"))
                    start=pt(row.get("start_time"),True)
                    end=pt(row.get("end_time"),True)
                except (TypeError,ValueError):
                    return err("Every selected day needs a valid start and end time")
                if day<0 or day>6 or start>=end:
                    return err("Every selected day needs a valid start and end time")
                day_schedules.append((day,start,end))
        else:
            start=pt(b["start_time"],True);end=pt(b["end_time"],True)
            days=b.get("day_of_week_multi") or b.get("day_of_week")
            if not isinstance(days,list): days=[days]
            days=[int(x) for x in days if str(x).strip()!=""]
            if start>=end:return err("End time must be after start time")
            day_schedules=[(day,start,end) for day in days]

        # Keep every slot exactly as submitted. A course may intentionally
        # have two or more recurring sessions on the same weekday.
        day_schedules=[(day,start,end) for day,start,end in day_schedules]
        if not teacher_ids:return err("Select at least one teacher")
        if not class_ids:return err("Select at least one course")
        if not day_schedules:return err("Select at least one day")

        selected=Teacher.query.filter(Teacher.id.in_(teacher_ids),Teacher.status=="active").all()
        if len(selected)!=len(teacher_ids):return err("One or more selected teachers are not active",409)
        courses=Class.query.filter(Class.id.in_(class_ids),Class.status=="active").all()
        if len(courses)!=len(class_ids):return err("One or more selected courses are not active",409)

        # Deliberately do not reject overlapping teacher/room allocations.
        # This supports cases such as one teacher taking two simultaneous
        # classes and two classes sharing the same room/time.
        for tid in teacher_ids:
            for cid in class_ids:
                for day,start,end in day_schedules:
                    db.session.add(TeacherClass(teacher_id=tid,class_id=cid,day_of_week=day,start_time=start,end_time=end))
        db.session.commit()
        first=Class.query.get(class_ids[0])
        return ok(class_obj(first),f"{len(class_ids)} course(s) assigned to {len(teacher_ids)} teacher(s)",201)
    except Exception:
        db.session.rollback()
        return err("Invalid class allocation")

@api.put("/teacher-classes/<int:id>")
@roles("admin")
def edit_allocation(id):
    x=TeacherClass.query.get(id)
    if not x:return err("Allocation not found",404)
    b=request.get_json() or {}
    try:
        tid=int(b.get("teacher_id",x.teacher_id));cid=int(b.get("class_id",x.class_id));day=int(b.get("day_of_week",x.day_of_week))
        start=pt(b.get("start_time",x.start_time),True);end=pt(b.get("end_time",x.end_time),True)
        if start>=end:return err("End time must be after start time")
        teacher=Teacher.query.get(tid); course=Class.query.get(cid)
        if not teacher or teacher.status!="active" or not course or course.status!="active":
            return err("Teacher or course is not active",409)
        conflict=_schedule_conflict(tid,cid,day,start,end,exclude_id=id)
        if conflict:return err(conflict,409)
        x.teacher_id=tid;x.class_id=cid;x.day_of_week=day;x.start_time=start;x.end_time=end
        db.session.commit();return ok(class_obj(Class.query.get(cid)),"Class allocation updated")
    except Exception:
        db.session.rollback();return err("Invalid class allocation")

@api.delete("/teacher-classes/<int:id>")
@roles("admin")
def remove_allocation(id):
    x=TeacherClass.query.get(id)
    if not x:return err("Allocation not found",404)
    x.status="inactive";db.session.commit();return ok(message="Allocation deactivated")

@api.post("/student-classes")
@roles("admin")
def add_student_class():
    b=request.get_json() or {}
    try:sid=int(b.get("student_id"));cid=int(b.get("class_id"));s=Student.query.get(sid);c=Class.query.get(cid)
    except (TypeError,ValueError):return err("Invalid student or course")
    if not s or not c:return err("Student or course not found",404)
    if s.status!="active" or c.status!="active":return err("Only active students and courses can be assigned")
    existing=StudentClass.query.filter_by(student_id=sid,class_id=cid).with_for_update().first()
    if existing and existing.status=="active":return err("Student is already assigned",409)
    if StudentClass.query.filter_by(class_id=cid,status="active").count()>=c.max_students:return err("Course capacity reached",409)
    if existing:
        _archive_completed_fee_period(existing, s.admission_date)
        existing.status="active";existing.assigned_at=datetime.utcnow()
        existing.completed_at = None
    else:db.session.add(StudentClass(student_id=sid,class_id=cid))
    db.session.commit();return ok(message="Student assigned to course")

@api.get("/students")
@roles("admin")
def students():
    q=request.args.get("q","").strip();st=request.args.get("status");query=Student.query

    # Lightweight selector mode for dropdowns/recipient pickers. These callers
    # only need identity fields; loading classes, parents and fee history for
    # every student makes otherwise tiny UI controls unnecessarily expensive.
    if request.args.get("select","").strip().lower() in ("1","true","yes"):
        if q:
            term=f"%{q}%"
            query=query.filter(or_(
                Student.student_id.like(term),
                Student.name.like(term),
                Student.phone.like(term),
            ))
        if st in ("active","inactive"):
            query=query.filter_by(status=st)
        rows=(query.with_entities(
            Student.id, Student.student_id, Student.name, Student.phone, Student.status
        ).order_by(Student.name).limit(_bounded_limit(200,500)).all())
        return ok([{
            "id":x.id,
            "student_id":x.student_id,
            "name":x.name,
            "phone":x.phone,
            "status":x.status,
        } for x in rows])

    # Full admin student rows are intentionally kept separate from selector
    # mode because this endpoint includes classes and current fee status.
    if q:
        ids=[p.id for p in Parent.query.filter(or_(Parent.name.like(f"%{q}%"),Parent.phone.like(f"%{q}%"))).all()]
        query=query.filter(or_(Student.student_id.like(f"%{q}%"),Student.name.like(f"%{q}%"),Student.phone.like(f"%{q}%"),Student.parent_id.in_(ids or [-1])))
    if st in ("active","inactive"):query=query.filter_by(status=st)
    return ok(_student_objs_bulk(query.order_by(Student.name).limit(_bounded_limit()).all(), include_fee_status=True))
@api.get("/students/<int:id>")
@roles("admin")
def student(id):
    s=Student.query.get(id)
    if not s:return err("Student not found",404)
    data=student_obj(s)
    # The overall student profile must use the same chronological fee engine
    # as the dashboard/fees/receipt screens. This is intentionally calculated
    # here (rather than in the bulk student list) so the admin student list
    # stays fast while the detailed profile gets the complete outstanding total.
    balances=_fee_month_balances(s.id)
    data["fee_summary"]={
        "total_paid":float(sum((x["paid"] for x in balances),Decimal("0.00"))),
        "total_due":float(sum((x["balance"] for x in balances),Decimal("0.00")))
    }
    return ok(data)
@api.post("/students")
@roles("admin")
def add_student():
    b=request.get_json() or {};name=str(b.get("name","")).strip();pw=str(b.get("password","")).strip()
    if not name:return err("Full name is required")
    if not pw:return err("Password is required. Generate or enter a password before registering.")
    last=Student.query.order_by(Student.id.desc()).first()
    try:last_no=int(last.student_id.rsplit("-",1)[-1]) if last and last.student_id.rsplit("-",1)[-1].isdigit() else Student.query.count()
    except Exception:last_no=Student.query.count()
    sid=f"STD-{last_no+1:05d}";username=sid
    if User.query.filter_by(username=username).first():return err("Student ID already exists. Please try again.",409)
    try:
        u=User(username=username,password_hash=hp(pw),role="student");db.session.add(u);db.session.flush()
        pdat=b.get("parent") or {};p=None
        if str(pdat.get("name","")).strip():p=Parent(name=pdat["name"],relationship=pdat.get("relationship"),phone=pdat.get("phone"),email=pdat.get("email"),address=pdat.get("address"));db.session.add(p);db.session.flush()
        s=Student(user_id=u.id,student_id=sid,name=name,photo=b.get("photo"),gender=b.get("gender"),dob=pd(b.get("dob")),phone=b.get("phone"),address=b.get("address"),school_name=b.get("school_name"),aadhaar_number=_clean_aadhaar(b.get("aadhaar_number")),admission_date=pd(b.get("admission_date")),parent_id=p.id if p else None);db.session.add(s);db.session.flush()
        for cid in b.get("class_ids",[]):
            c=Class.query.get(int(cid))
            if c and c.status=="active":db.session.add(StudentClass(student_id=s.id,class_id=c.id))
        audit(current_user().id,"register","student",s.id,sid);db.session.commit()
        return ok({"student":student_obj(s),"credentials":{"username":username,"temporary_password":pw}},"Student registered successfully",201)
    except Exception:
        db.session.rollback();return err("Could not register student")

@api.put("/students/<int:id>")
@roles("admin")
def edit_student(id):
    s=Student.query.get(id)
    if not s:return err("Student not found",404)
    u=User.query.get(s.user_id)
    b=request.get_json(silent=True) or {}
    try:
        for k in ("name","photo","gender","phone","address","school_name","status"):
            if k in b:setattr(s,k,b[k])
        if "aadhaar_number" in b:s.aadhaar_number=_clean_aadhaar(b.get("aadhaar_number"))
        if s.status not in ("active","inactive"): return err("Invalid student status")
        if "dob" in b:s.dob=pd(b.get("dob"))
        if "admission_date" in b:s.admission_date=pd(b.get("admission_date"))
        if "password" in b and str(b.get("password") or "").strip():
            u.password_hash=hp(str(b.get("password")).strip())
        if u:
            u.is_active=(s.status=="active")

        pdat=b.get("parent")
        if isinstance(pdat,dict):
            if s.parent_id:
                p=Parent.query.get(s.parent_id)
            else:
                p=None
            has_parent_data=any(str(pdat.get(k) or "").strip() for k in ("name","relationship","phone","email","address"))
            if p is None and has_parent_data:
                if not str(pdat.get("name") or "").strip():
                    return err("Guardian name is required when guardian details are supplied")
                p=Parent(name=str(pdat.get("name")).strip())
                db.session.add(p);db.session.flush();s.parent_id=p.id
            if p:
                for k in ("name","relationship","phone","email","address"):
                    if k in pdat:setattr(p,k,pdat[k])
        audit(current_user().id,"update","student",s.id,s.student_id)
        db.session.commit()
        return ok(student_obj(s),"Student updated")
    except (TypeError,ValueError):
        db.session.rollback();return err("Invalid student details")
    except Exception:
        db.session.rollback();return err("Could not update student")
@api.delete("/students/<int:id>")
@roles("admin")
def remove_student(id):
    """Permanently delete a student and student-owned records."""
    s=Student.query.get(id)
    if not s:return err("Student not found",404)
    try:
        uid=s.user_id
        # Delete dependent records first because several production databases
        # were created without ON DELETE CASCADE on these student FKs.
        payment_ids=[x.id for x in FeePayment.query.filter_by(student_id=id).all()]
        if payment_ids:
            Receipt.query.filter(Receipt.fee_payment_id.in_(payment_ids)).delete(synchronize_session=False)
            FeePayment.query.filter(FeePayment.id.in_(payment_ids)).delete(synchronize_session=False)
        StudentClass.query.filter_by(student_id=id).delete(synchronize_session=False)
        Attendance.query.filter_by(student_id=id).delete(synchronize_session=False)
        Complaint.query.filter_by(student_id=id).delete(synchronize_session=False)
        NoticeAttachment.query.filter_by(target_student_id=id).update(
            {NoticeAttachment.target_student_id: None}, synchronize_session=False
        )
        # Keep audit history intact; it is an administrative record and does
        # not own the student's row.
        audit(current_user().id,"delete","student",id,f"Deleted student {s.student_id} · {s.name}")
        db.session.delete(s)
        if uid:
            u=User.query.get(uid)
            if u: db.session.delete(u)
        db.session.commit()
        return ok(message="Student deleted permanently")
    except Exception:
        db.session.rollback()
        return err("Could not delete student. Please try again.",500)

@api.get("/students/<int:id>/attendance")
@roles("admin")
def admin_student_attendance(id):
    s=Student.query.get(id)
    if not s:return err("Student not found",404)
    month_raw=request.args.get("month",today_ist().strftime("%Y-%m"))
    try:
        month_start=date.fromisoformat(month_raw+"-01")
    except ValueError:
        return err("Invalid month. Use YYYY-MM")
    next_month=(month_start+timedelta(days=32)).replace(day=1)
    rows=(Attendance.query.filter(Attendance.student_id==id,Attendance.attendance_date>=month_start,Attendance.attendance_date<next_month)
          .order_by(Attendance.attendance_date.asc(),Attendance.class_id.asc()).all())
    # A calendar has one colour per date. If a student has multiple course records
    # on the same date, mark the date absent if any course was absent; otherwise present.
    grouped={}
    for r in rows:
        item=grouped.setdefault(r.attendance_date.isoformat(),{"status":"present","courses":[]})
        if r.status=="absent": item["status"]="absent"
        c=Class.query.get(r.class_id)
        sub=subject_obj(c.subject_id) if c else None
        item["courses"].append({"class_id":r.class_id,"course":c.class_name if c else "","batch":c.batch if c else "","subject":sub.name if sub else "","status":r.status})
    return ok({"student":{"id":s.id,"student_id":s.student_id,"name":s.name},"month":month_start.strftime("%Y-%m"),"records":grouped})

@api.get("/admin/classes/<int:class_id>/attendance/history")
@roles("admin")
def admin_class_attendance_history(class_id):
    c=Class.query.get(class_id)
    if not c:return err("Course not found",404)
    if c.status!="active":return err("Course is inactive",404)
    # Keep history reads fast: do not synchronously backfill 180 days of sessions
    # (which caused one query per scheduled day/session on every popup open).
    # Missing-attendance backfills should be run as a bounded maintenance task,
    # not as part of a user-facing GET request.
    date_filter=request.args.get("date","").strip()
    from_date=request.args.get("from","").strip()
    to_date=request.args.get("to","").strip()
    query=Attendance.query.filter_by(class_id=class_id)
    try:
        if not date_filter and not from_date and not to_date:
            to_date = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
            from_date = (datetime.now(ZoneInfo("Asia/Kolkata")).date()-timedelta(days=29)).isoformat()
        if date_filter:
            query=query.filter(Attendance.attendance_date==date.fromisoformat(date_filter))
        elif from_date or to_date:
            if from_date: query=query.filter(Attendance.attendance_date>=date.fromisoformat(from_date))
            if to_date: query=query.filter(Attendance.attendance_date<=date.fromisoformat(to_date))
    except ValueError:
        return err("Invalid attendance date")
    records=query.order_by(Attendance.attendance_date.desc(),Attendance.student_id.asc()).limit(_bounded_limit(1000,2000)).all()
    student_ids={r.student_id for r in records}
    students={s.id:s for s in Student.query.filter(Student.id.in_(student_ids)).all()} if student_ids else {}
    grouped={}
    for r in records:
        day=r.attendance_date.isoformat()
        start=r.session_start_time.strftime("%H:%M") if r.session_start_time else None
        end=r.session_end_time.strftime("%H:%M") if r.session_end_time else None
        key=(day,start,end)
        grouped.setdefault(key,[]).append({
            "id":r.student_id,
            "student_id":students[r.student_id].student_id if r.student_id in students else "",
            "name":students[r.student_id].name if r.student_id in students else "Unknown",
            "status":r.status
        })
    days=[]
    for (day,start,end),items in grouped.items():
        items.sort(key=lambda x:x["name"].lower())
        days.append({
            "date":day,
            "day":date.fromisoformat(day).strftime("%A"),
            "start_time":start,
            "end_time":end,
            "present":sum(1 for x in items if x["status"]=="present"),
            "absent":sum(1 for x in items if x["status"]=="absent"),
            "students":items
        })
    days.sort(key=lambda x:(x["date"],x.get("start_time") or ""),reverse=True)
    sub=subject_obj(c.subject_id)
    return ok({"class_id":class_id,"class_name":c.class_name,"batch":c.batch,"subject":sub.name if sub else "","history":days})

@api.put("/admin/classes/<int:class_id>/attendance")
@roles("admin")
def admin_update_class_attendance(class_id):
    """Create or correct attendance for any date/session, including historical sessions."""
    c=Class.query.get(class_id)
    if not c:return err("Course not found",404)
    b=request.get_json(silent=True) or {}
    try:
        day=date.fromisoformat(str(b.get("date", "")))
        start=pt(b.get("start_time"),True)
        end=pt(b.get("end_time"),True)
        if start >= end:return err("End time must be after start time")
        rows=b.get("attendance")
        if not isinstance(rows,list) or not rows:return err("Attendance list is required")
        allowed={x.student_id for x in StudentClass.query.filter_by(class_id=class_id,status="active").all()}
        seen=set()
        for item in rows:
            sid=int(item.get("student_id",0)); status=str(item.get("status","")).lower()
            if sid not in allowed:return err("Student is not currently allotted to this course",403)
            if sid in seen:return err("Duplicate student in attendance")
            if status not in ("present","absent"):return err("Status must be present or absent")
            seen.add(sid)
        if not seen:return err("No valid attendance rows were submitted")
        existing=Attendance.query.filter(Attendance.class_id==class_id,Attendance.attendance_date==day,
            Attendance.session_start_time==start,Attendance.session_end_time==end,Attendance.student_id.in_(allowed or [-1])).all()
        by_student={x.student_id:x for x in existing}
        for item in rows:
            sid=int(item["student_id"]); status=str(item["status"]).lower(); rec=by_student.get(sid)
            if rec: rec.status=status; rec.marked_by=current_user().id
            else: db.session.add(Attendance(student_id=sid,class_id=class_id,attendance_date=day,
                session_start_time=start,session_end_time=end,status=status,marked_by=current_user().id))
        audit(current_user().id,"update","attendance",class_id,f"Admin corrected attendance for {day.isoformat()} {start}-{end}")
        db.session.commit()
        return ok({"date":day.isoformat(),"start_time":start.strftime("%H:%M"),"end_time":end.strftime("%H:%M"),"count":len(rows)},"Attendance saved by admin")
    except (ValueError,TypeError):
        db.session.rollback();return err("Invalid date, time, or attendance data")
    except Exception:
        db.session.rollback();current_app.logger.exception("Admin attendance update failed")
        return err("Could not save attendance")

@api.get("/complaints")
@roles("admin")
def admin_complaints():
    status=request.args.get("status","").strip()
    query=Complaint.query
    if status in ("open","in_progress","resolved"): query=query.filter_by(status=status)
    rows=query.order_by(Complaint.created_at.desc(),Complaint.id.desc()).limit(_bounded_limit(100,500)).all()
    class_ids={c.class_id for c in rows if c.class_id}
    classes={x.id:x for x in Class.query.filter(Class.id.in_(class_ids or [-1])).all()}
    subject_ids={x.subject_id for x in classes.values()}
    subjects={x.id:x for x in Subject.query.filter(Subject.id.in_(subject_ids or [-1])).all()}
    out=[]
    for c in rows:
        cls=classes.get(c.class_id) if c.class_id else None
        sub=subjects.get(cls.subject_id) if cls else None
        class_label=(f"{cls.class_name} · {cls.batch}" if cls else "Not mentioned")
        out.append({
            "id":c.id,
            "complaint_date":c.complaint_date.isoformat(),
            "subject":c.subject,
            "description":c.description,
            "class_name":class_label,
            "class_subject":sub.name if sub else "",
            "status":c.status,
            "admin_note":c.admin_note,
            "created_at":iso_ist(c.created_at)
        })
    return ok(out)

@api.delete("/complaints/<int:id>")
@roles("admin")
def delete_admin_complaint(id):
    item = Complaint.query.get(id)
    if not item: return err("Complaint not found", 404)
    db.session.delete(item); db.session.commit()
    return ok(message="Complaint deleted")


@api.put("/complaints/<int:id>")
@roles("admin")
def update_complaint(id):
    c=Complaint.query.get(id)
    if not c:return err("Complaint not found",404)
    b=request.get_json() or {}
    if "status" in b and b["status"] in ("open","in_progress","resolved"): c.status=b["status"]
    if "admin_note" in b: c.admin_note=str(b.get("admin_note") or "").strip() or None
    db.session.commit()
    return ok({"id":c.id,"status":c.status,"admin_note":c.admin_note},"Complaint updated")

@api.get("/student/complaints")
@roles("student")
def student_complaints():
    s=student_for_user()
    rows=Complaint.query.filter_by(student_id=s.id).order_by(Complaint.complaint_date.desc(),Complaint.created_at.desc()).all()
    return ok([{"id":c.id,"complaint_date":c.complaint_date.isoformat(),"subject":c.subject,"description":c.description,"class_id":c.class_id,"status":c.status,"admin_note":c.admin_note,"created_at":iso_ist(c.created_at)} for c in rows])

@api.get("/student/complaint-classes")
@roles("student")
def student_complaint_classes():
    s=student_for_user()
    seen=set(); out=[]
    for sc in StudentClass.query.filter_by(student_id=s.id,status="active").all():
        if sc.class_id in seen: continue
        c=Class.query.get(sc.class_id)
        if not c or c.status!="active": continue
        sub=subject_obj(c.subject_id)
        out.append({"id":c.id,"label":f"{c.class_name} · {c.batch}","subject":sub.name if sub else ""})
        seen.add(c.id)
    out.sort(key=lambda x:x["label"].lower())
    return ok(out)

@api.post("/student/complaints")
@roles("student")
def create_student_complaint():
    s=student_for_user(); b=request.get_json() or {}
    try:
        d=pd(b.get("complaint_date"),True)
        subject=str(b.get("subject","")).strip()
        description=str(b.get("description","")).strip()
        mention_class=bool(b.get("mention_class"))
        class_id=b.get("class_id")
        if not subject:return err("Complaint subject is required")
        if not description:return err("Complaint description is required")
        selected_class=None
        if mention_class:
            try: class_id=int(class_id)
            except (TypeError,ValueError): return err("Please select the class you want to mention")
            assigned=StudentClass.query.filter_by(student_id=s.id,class_id=class_id,status="active").first()
            selected_class=Class.query.get(class_id)
            if not assigned or not selected_class or selected_class.status!="active":
                return err("You can only mention a class currently assigned to you",403)
        c=Complaint(student_id=s.id,class_id=(selected_class.id if selected_class else None),complaint_date=d,subject=subject,description=description,status="open")
        db.session.add(c); db.session.commit()
        return ok({"id":c.id},"Complaint submitted successfully",201)
    except ValueError:return err("Please enter a valid complaint date")
    except Exception:
        db.session.rollback();return err("Could not submit complaint")

@api.get("/fee-structures/<int:id>")
@roles("admin")
def fee_structure(id):
    f=FeeStructure.query.get(id)
    if not f:return err("Fee structure not found",404)
    c=Class.query.get(f.class_id);su=subject_obj(c.subject_id) if c else None
    return ok({"id":f.id,"class_id":f.class_id,"class_name":c.class_name if c else "","batch":c.batch if c else "","subject":su.name if su else "","monthly_fee":float(f.monthly_fee),"effective_from":f.effective_from.isoformat(),"effective_to":f.effective_to.isoformat() if f.effective_to else None,"status":f.status})
@api.get("/fee-structures")
@roles("admin")
def fee_structures():
    rows=FeeStructure.query.order_by(FeeStructure.effective_from.desc()).all()
    cids={f.class_id for f in rows}
    classes={c.id:c for c in Class.query.filter(Class.id.in_(cids)).all()} if cids else {}
    sids={c.subject_id for c in classes.values()}
    subjects={s.id:s for s in Subject.query.filter(Subject.id.in_(sids)).all()} if sids else {}
    out=[]
    for f in rows:
        c=classes.get(f.class_id);su=subjects.get(c.subject_id) if c else None
        out.append({"id":f.id,"class_id":f.class_id,"class_name":c.class_name if c else "","batch":c.batch if c else "","subject":su.name if su else "","monthly_fee":float(f.monthly_fee),"effective_from":f.effective_from.isoformat(),"effective_to":f.effective_to.isoformat() if f.effective_to else None,"status":f.status})
    return ok(out)
@api.post("/fee-structures")
@roles("admin")
def add_fee_structure():
    b=request.get_json(silent=True) or {}
    try:
        class_id=int(b.get("class_id"))
        effective_from=pd(b.get("effective_from"),True)
        effective_to=pd(b.get("effective_to"))
        monthly_fee=money(b.get("monthly_fee"))
        c=Class.query.get(class_id)
        if not c or c.status!="active":
            return err("Please select an active course/class",404)
        if c.course_type=="free":
            return err("Free courses do not use a fee structure",409)
        if effective_to and effective_to<effective_from:
            return err("Effective To cannot be before Effective From")

        # Only ACTIVE structures should prevent a new assignment. An inactive
        # record is historical data and must not block a new fee plan.
        existing=FeeStructure.query.filter(
            FeeStructure.class_id==class_id,
            FeeStructure.status=="active"
        ).all()
        new_end=effective_to or date.max
        for oldf in existing:
            old_end=oldf.effective_to or date.max
            if effective_from<=old_end and oldf.effective_from<=new_end:
                return err("An active fee structure already covers this course/class for the selected period. Edit it or choose a different period.",409)

        f=FeeStructure(
            class_id=class_id,
            monthly_fee=monthly_fee,
            effective_from=effective_from,
            effective_to=effective_to,
            created_by=current_user().id,
            status="active"
        )
        db.session.add(f)
        db.session.commit()
        return ok({"id":f.id,"class_id":f.class_id,"monthly_fee":float(f.monthly_fee),"effective_from":f.effective_from.isoformat(),"effective_to":f.effective_to.isoformat() if f.effective_to else None,"status":f.status},"Fee structure created and assigned to course/class",201)
    except (TypeError,ValueError,KeyError):
        db.session.rollback()
        return err("Please enter a valid course/class, monthly fee and effective date")
    except IntegrityError:
        db.session.rollback()
        return err("Could not save the fee structure. Check the selected course/class and try again.",409)
    except Exception:
        db.session.rollback()
        return err("Could not create the fee structure. Please try again.",500)

@api.put("/fee-structures/<int:id>")
@roles("admin")
def edit_fee_structure(id):
    f=FeeStructure.query.get(id)
    if not f:return err("Fee structure not found",404)
    b=request.get_json(silent=True) or {}
    try:
        class_id=int(b.get("class_id",f.class_id))
        effective_from=pd(b.get("effective_from",f.effective_from.isoformat()),True)
        effective_to=pd(b.get("effective_to",f.effective_to.isoformat() if f.effective_to else None))
        status=str(b.get("status",f.status)).strip().lower()
        monthly_fee=money(b.get("monthly_fee",f.monthly_fee))
        c=Class.query.get(class_id)
        if not c:
            return err("Selected course/class was not found",404)
        if c.course_type=="free":
            return err("Free courses do not use a fee structure",409)
        if status not in ("active","inactive"):
            return err("Invalid fee structure status")
        if effective_to and effective_to<effective_from:
            return err("Effective To cannot be before Effective From")
        if status=="active":
            if c.status!="active":
                return err("An active fee structure can only be assigned to an active course/class")
            new_end=effective_to or date.max
            for oldf in FeeStructure.query.filter(
                FeeStructure.class_id==class_id,
                FeeStructure.id!=id,
                FeeStructure.status=="active"
            ).all():
                old_end=oldf.effective_to or date.max
                if effective_from<=old_end and oldf.effective_from<=new_end:
                    return err("Another active fee structure overlaps this course/class for the selected period.",409)
        f.class_id=class_id
        f.monthly_fee=monthly_fee
        f.effective_from=effective_from
        f.effective_to=effective_to
        f.status=status
        db.session.commit()
        return ok({"id":f.id,"class_id":f.class_id,"monthly_fee":float(f.monthly_fee),"effective_from":f.effective_from.isoformat(),"effective_to":f.effective_to.isoformat() if f.effective_to else None,"status":f.status},"Fee structure updated")
    except (TypeError,ValueError,KeyError):
        db.session.rollback()
        return err("Please enter valid fee structure details")
    except IntegrityError:
        db.session.rollback()
        return err("Could not update the fee structure.",409)
    except Exception:
        db.session.rollback()
        return err("Could not update the fee structure. Please try again.",500)

@api.delete("/fee-structures/<int:id>")
@roles("admin")
def remove_fee_structure(id):
    f=FeeStructure.query.get(id)
    if not f:return err("Fee structure not found",404)
    if f.status!="inactive":
        return err("Only inactive fee structures can be deleted",409)
    try:
        audit(current_user().id,"delete","fee_structure",f.id,f"Deleted inactive fee structure for class {f.class_id}")
        db.session.delete(f)
        db.session.commit()
        return ok(message="Inactive fee structure deleted permanently")
    except Exception:
        db.session.rollback()
        return err("Could not delete fee structure",500)

def _enrollment_ist_date(timestamp):
    if timestamp is None:
        return None
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(IST).date()


def _archive_completed_fee_period(assignment, admission_date):
    completed = _enrollment_ist_date(assignment.completed_at)
    if completed is None:
        return
    joined = _enrollment_ist_date(assignment.assigned_at) or admission_date or completed
    assignment.completed_fee_periods = [*(assignment.completed_fee_periods or []),
                                        [joined.isoformat(), completed.isoformat()]]


def _fee_enrollments(student_ids):
    """Return active and completed billing periods by student and course."""
    if not student_ids:
        return {}
    rows = (db.session.query(StudentClass.student_id, StudentClass.class_id, StudentClass.assigned_at,
                             StudentClass.status, StudentClass.completed_at, StudentClass.completed_fee_periods,
                             Student.admission_date)
            .join(Student, Student.id == StudentClass.student_id)
            .filter(StudentClass.student_id.in_(student_ids),
                    or_(StudentClass.status == "active", StudentClass.completed_at.is_not(None),
                        StudentClass.completed_fee_periods.is_not(None)))
            .all())
    return _group_fee_enrollments(rows)


def _group_fee_enrollments(rows):
    enrollments = {}
    for student_id, class_id, assigned_at, status, completed_at, archived, admission_date in rows:
        periods = [(date.fromisoformat(start), date.fromisoformat(end)) for start, end in archived or ()]
        if status == "active" or completed_at:
            completed = _enrollment_ist_date(completed_at)
            joined = _enrollment_ist_date(assigned_at) or admission_date or completed or today_ist()
            periods.append((joined, completed))
        if periods:
            enrollments.setdefault(student_id, {})[class_id] = periods
    return enrollments


def _fee_join_for_month(periods, month):
    # Two enrollments in the same course and month still incur one monthly fee.
    return min((joined for joined, completed in periods
                if joined.replace(day=1) <= month and (completed is None or completed >= month)), default=None)


def _fee_rows_by_class(class_ids):
    if not class_ids:
        return {}
    rows = (FeeStructure.query.join(Class, Class.id == FeeStructure.class_id)
            .filter(FeeStructure.class_id.in_(class_ids), Class.course_type == "paid",
                    FeeStructure.status == "active")
            .order_by(FeeStructure.class_id, FeeStructure.effective_from.desc(), FeeStructure.id.desc()).all())
    fee_by_class = {}
    for row in rows:
        fee_by_class.setdefault(row.class_id, []).append(row)
    return fee_by_class


def _fee_rows_for_student(sid):
    enrollments = _fee_enrollments([sid]).get(sid, {})
    fees = _fee_rows_by_class(enrollments.keys())
    return {class_id: (periods, fees[class_id])
            for class_id, periods in enrollments.items() if class_id in fees}


def _fee_structure_for_month(rows, month):
    return next((row for row in rows if row.effective_from <= month and
                 (row.effective_to is None or row.effective_to >= month)), None)


def _applicable_fee_structures(rows, month):
    month = month.replace(day=1)
    applicable = {}
    for class_id, (periods, structures) in rows.items():
        if _fee_join_for_month(periods, month) is not None:
            structure = _fee_structure_for_month(structures, month)
            if structure:
                applicable[class_id] = structure
    return applicable


def _fee_base_for_month(rows, month):
    return sum((row.monthly_fee for row in _applicable_fee_structures(rows, month).values()), Decimal("0.00"))


def _fee_courses_for_month(rows, month):
    """Return the paid courses and active teachers contributing to a fee month."""
    applicable = _applicable_fee_structures(rows, month)
    course_ids = list(applicable)
    courses = {c.id: c for c in Class.query.filter(Class.id.in_(course_ids or [-1])).all()}
    subject_ids = {c.subject_id for c in courses.values()}
    subjects = {s.id: s for s in Subject.query.filter(Subject.id.in_(subject_ids or [-1])).all()}
    teacher_rows = (db.session.query(TeacherClass.class_id, Teacher.name)
        .join(Teacher, Teacher.id == TeacherClass.teacher_id)
        .filter(TeacherClass.class_id.in_(course_ids or [-1]), TeacherClass.status == "active", Teacher.status == "active")
        .order_by(TeacherClass.class_id, Teacher.name).all())
    teachers_by_course = {}
    for class_id, teacher_name in teacher_rows:
        teachers_by_course.setdefault(class_id, [])
        if teacher_name not in teachers_by_course[class_id]:
            teachers_by_course[class_id].append(teacher_name)
    details = []
    for class_id in course_ids:
        course = courses.get(class_id)
        if not course:
            continue
        details.append({
            "name": course.class_name,
            "batch": course.batch,
            "subject": subjects[course.subject_id].name if course.subject_id in subjects else "",
            "monthly_fee": float(applicable[class_id].monthly_fee),
            "teachers": teachers_by_course.get(class_id, []),
        })
    return details


def _fee_month_balances_bulk(student_ids):
    """Calculate fee balances for many students with bounded DB work and linear
    payment processing.

    The previous implementation repeatedly scanned every historical payment
    for every month/fine cycle. With a growing student/payment history that
    turned the admin dashboard into an O(students * months * payments) Python
    workload. This version keeps the same fee/fine rules but precomputes
    cumulative payments by date and monthly fee bases.
    """
    ids = list({int(x) for x in student_ids if x})
    if not ids:
        return {}

    class_by_student = _fee_enrollments(ids)
    class_ids = {class_id for enrollments in class_by_student.values() for class_id in enrollments}
    fee_by_class = _fee_rows_by_class(class_ids)
    if not fee_by_class:
        return {sid: [] for sid in ids}

    # Load payments once. Convert payment dates once and build cumulative
    # totals so every "paid by the 15th" lookup is O(log n), not O(payments).
    payments = (
        FeePayment.query
        .filter(FeePayment.student_id.in_(ids))
        .order_by(FeePayment.student_id, FeePayment.payment_date, FeePayment.id)
        .all()
    )
    return _calculate_fee_month_balances(ids, class_by_student, fee_by_class, payments, today_ist())


def _calculate_fee_month_balances(ids, class_by_student, fee_by_class, payments, today):
    from bisect import bisect_right

    payments_by_student = {sid: [] for sid in ids}
    for pay in payments:
        payments_by_student.setdefault(pay.student_id, []).append(pay)

    today_month = today.replace(day=1)

    # Fee base is determined by class/month, so calculate it once per class
    # and month instead of once for every student assigned to that class.
    fee_base_cache = {}

    def class_fee_base(class_id, month):
        key = (class_id, month)
        cached = fee_base_cache.get(key)
        if cached is not None:
            return cached

        row = _fee_structure_for_month(fee_by_class[class_id], month)
        fee_base_cache[key] = row.monthly_fee if row else Decimal("0.00")
        return fee_base_cache[key]

    result = {}

    for sid in ids:
        enrollments = {class_id: periods for class_id, periods in class_by_student.get(sid, {}).items()
                       if class_id in fee_by_class}
        if not enrollments:
            result[sid] = []
            continue

        # Keep existing payment months visible, including payments dated before
        # enrollment. A month can carry a payment without accruing a fee.
        start = min(joined.replace(day=1) for periods in enrollments.values() for joined, _ in periods)
        student_payments = payments_by_student.get(sid, [])
        if student_payments:
            start = min(start, min(payment.fee_month.replace(day=1) for payment in student_payments))

        # Payments are ordered by date. Precompute cumulative totals for fine eligibility.
        payment_dates = []
        cumulative_paid = []
        running_total = Decimal("0.00")
        for pay in student_payments:
            value = pay.payment_date
            if value and value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            paid_date = (
                value.astimezone(ZoneInfo("Asia/Kolkata")).date()
                if value
                else None
            )
            if paid_date is None:
                continue
            # Discounts settle the fee balance just like cash for fine
            # eligibility; otherwise a full waiver is ignored and later
            # fine cycles incorrectly add charges to an already-cleared month.
            running_total += Decimal(str(pay.amount)) + Decimal(str(pay.discount_amount or 0))
            payment_dates.append(paid_date)
            cumulative_paid.append(running_total)

        def paid_through(day):
            if not payment_dates:
                return Decimal("0.00")
            idx = bisect_right(payment_dates, day) - 1
            return cumulative_paid[idx] if idx >= 0 else Decimal("0.00")

        # Payments are tagged to months for normal allocation/credit handling.
        p_by_month = {}
        for pay in student_payments:
            month_key = pay.fee_month.replace(day=1)
            p_by_month.setdefault(month_key, []).append(pay)

        months = []
        running_credit = Decimal("0.00")
        prior_base_sum = Decimal("0.00")
        m = start

        while m <= today_month:
            fees = []
            for class_id, periods in enrollments.items():
                joined = _fee_join_for_month(periods, m)
                if joined is not None:
                    fees.append((joined, class_fee_base(class_id, m)))
            base = sum((fee for _, fee in fees), Decimal("0.00"))
            due = base

            # Preserve the existing rule: ₹50 is added on each applicable
            # 15th while the month remains outstanding. The available amount
            # at each cycle includes payments received by that date, less the
            # base fees already allocated to prior months, plus carried credit.
            if base > 0:
                cycle = m.replace(day=15)
                # A student who joins after this month's cutoff should not get
                # a late fine on the portion that was not due on that date.
                after_first_cutoff = sum((fee for joined, fee in fees if joined > cycle), Decimal("0.00"))
                while cycle <= today:
                    payments_to_date = paid_through(cycle)
                    available_for_current = max(
                        Decimal("0.00"),
                        payments_to_date - prior_base_sum,
                    )
                    if running_credit > 0:
                        available_for_current += running_credit

                    if due - after_first_cutoff > available_for_current:
                        due += Decimal("50.00")

                    cycle = (cycle + timedelta(days=32)).replace(day=15)
                    after_first_cutoff = Decimal("0.00")

            month_payments = p_by_month.get(m, ())
            incoming = sum(
                (Decimal(str(p.amount)) + Decimal(str(p.discount_amount or 0)) for p in month_payments),
                Decimal("0.00"),
            ) + running_credit

            paid = min(incoming, due)
            running_credit = max(Decimal("0.00"), incoming - due)

            month_payments = p_by_month.get(m, ())
            cash_paid = sum((Decimal(str(p.amount)) for p in month_payments), Decimal("0.00"))
            discount_total = sum((Decimal(str(p.discount_amount or 0)) for p in month_payments), Decimal("0.00"))
            credited = min(due, cash_paid + discount_total)
            months.append({
                "month": m,
                "base": base,
                "due": due,
                # Keep "paid" backward-compatible as total credited toward the
                # month's balance, while exposing cash and discount separately.
                "paid": credited,
                "cash_paid": min(cash_paid, due),
                "discount": min(discount_total, due),
                "credited": credited,
                "net_due": max(Decimal("0.00"), due - min(discount_total, due)),
                "credit": Decimal("0.00"),
            })

            prior_base_sum += base
            m = (m + timedelta(days=32)).replace(day=1)

        for item in months:
            item["balance"] = max(
                Decimal("0.00"),
                item["due"] - item["paid"],
            )
            item["status"] = (
                "PAID"
                if item["due"] > 0 and item["balance"] <= 0
                else (
                    "PARTIAL"
                    if item["paid"] > 0
                    else ("DUE" if item["due"] > 0 else "N/A")
                )
            )

        if running_credit > 0 and months:
            months[-1]["credit"] = running_credit

        result[sid] = months

    return result

def _fee_month_balances(sid):
    return _fee_month_balances_bulk([sid]).get(sid,[])

def oldest_due_month(sid):
    for x in _fee_month_balances(sid):
        if x["balance"]>Decimal("0.00"): return x["month"],x["balance"]
    return None,None


def history(sid):
    balances=_fee_month_balances(sid)
    current=today_ist().replace(day=1)
    # Show the complete fee history so every outstanding month is visible; the
    # total_due value is calculated from this same complete balance set.
    selected=[x for x in balances if x["month"]<=current]
    selected=sorted({x["month"]:x for x in selected}.values(),key=lambda x:x["month"],reverse=True)
    payment_map={}
    for p in FeePayment.query.filter_by(student_id=sid).order_by(FeePayment.payment_date.desc(),FeePayment.id.desc()).all():
        payment_map.setdefault(p.fee_month.replace(day=1),[]).append(p)
    out=[]
    for x in selected:
        latest=(payment_map.get(x["month"]) or [None])[0]
        cash_paid = sum((Decimal(str(p.amount)) for p in (payment_map.get(x["month"]) or ())), Decimal("0.00"))
        discount_total = sum((Decimal(str(p.discount_amount or 0)) for p in (payment_map.get(x["month"]) or ())), Decimal("0.00"))
        out.append({"month":x["month"].strftime("%Y-%m"),"month_label":x["month"].strftime("%B %Y"),
                    "amount":float(x["due"]),"original_due":float(x["due"]),"net_due":float(max(Decimal("0.00"),x["due"]-discount_total)),
                    "due_amount":float(x["balance"]),"base_fee":float(x["base"]),
                    "fine_amount":float(max(Decimal("0.00"),x["due"]-x["base"])),
                    "fine_cycles":int(max(Decimal("0.00"),x["due"]-x["base"]) / Decimal("50.00")),
                    "paid_amount":float(cash_paid),"payment_amount":float(cash_paid),
                    "discount_amount":float(discount_total),"credited_amount":float(min(x["due"],cash_paid+discount_total)),
                    "credit":float(x.get("credit",0)),
                    "status":x["status"],"payment_date":iso_ist(latest.payment_date) if latest else None,
                    "receipt_number":latest.receipt_number if latest else None})
    return out


@api.get("/fees")
@roles("admin")
def fees():
    m=date.fromisoformat((request.args.get("month") or today_ist().strftime("%Y-%m"))+"-01");q=request.args.get("q","").strip();st=request.args.get("status","").upper()
    student_query=Student.query.filter_by(status="active")
    if q:
        term=f"%{q}%"
        student_query=student_query.filter(or_(Student.student_id.ilike(term),Student.name.ilike(term),Student.phone.ilike(term)))
    students=student_query.order_by(Student.name).limit(_bounded_limit(500,1000)).all()
    ids=[s.id for s in students]
    balances_by_student = _fee_month_balances_bulk(ids)
    future_enrollments = _fee_enrollments(ids) if m > today_ist().replace(day=1) else {}
    future_class_ids = {class_id for enrollments in future_enrollments.values() for class_id in enrollments}
    future_fee_rows = _fee_rows_by_class(future_class_ids)
    payments=(FeePayment.query.filter(FeePayment.student_id.in_(ids or [-1]),FeePayment.fee_month==m)
              .order_by(FeePayment.payment_date.desc(),FeePayment.id.desc()).all())
    latest_by_student={}
    for pay in payments: latest_by_student.setdefault(pay.student_id,pay)
    out=[]
    for s in students:
        balance_rows=balances_by_student.get(s.id,[])
        current=next((x for x in balance_rows if x["month"]==m),None)
        if current:
            due=current["due"]
            month_paid=current["paid"]
            remaining=current["balance"]
            status=current["status"]
        else:
            rows_for_student = {class_id: (periods, future_fee_rows[class_id])
                                for class_id, periods in future_enrollments.get(s.id, {}).items()
                                if class_id in future_fee_rows}
            due = _fee_base_for_month(rows_for_student, m)
            month_paid=Decimal("0.00")
            remaining=max(Decimal("0.00"),due)
            status="DUE" if due>Decimal("0.00") else "N/A"
        latest=latest_by_student.get(s.id)
        if st and st!=status:continue
        out.append({"student_id":s.id,"student_code":s.student_id,"student_name":s.name,"fee_month":m.strftime("%Y-%m"),
                    "amount":float(due),"paid_amount":float(month_paid),"remaining":float(remaining),"status":status,
                    "receipt_number":latest.receipt_number if latest else None})
    return ok(out)
@api.get("/fees/student/<int:id>")
@roles("admin","student")
def student_fees(id):
    s=Student.query.get(id);u=current_user()
    if not s:return err("Student not found",404)
    if u.role=="student" and s.user_id!=u.id:return err("Unauthorized",403)
    oldest_month,oldest_amount=oldest_due_month(s.id)
    rows=_fee_rows_for_student(s.id)
    actual_fee=_fee_base_for_month(rows,today_ist().replace(day=1))
    fee_history = history(s.id)
    total_due = sum((Decimal(str(x["due_amount"])) for x in fee_history), Decimal("0.00"))
    total_paid = sum((Decimal(str(x["paid_amount"])) for x in fee_history), Decimal("0.00"))
    total_discount = sum((Decimal(str(x["discount_amount"])) for x in fee_history), Decimal("0.00"))
    total_credited = sum((Decimal(str(x["credited_amount"])) for x in fee_history), Decimal("0.00"))
    total_remaining = sum((Decimal(str(x["due_amount"])) for x in fee_history), Decimal("0.00"))
    return ok({
        "student":student_obj(s,private=u.role=="admin"),
        "current_monthly_fee":float(actual_fee),
        "actual_monthly_fee":float(actual_fee),
        "oldest_due_month":oldest_month.strftime("%Y-%m") if oldest_month else None,
        "oldest_due_amount":float(oldest_amount) if oldest_amount is not None else 0,
        "minimum_payment":float(actual_fee),
        "total_due":float(total_due),
        "total_paid":float(total_paid),
        "total_discount":float(total_discount),
        "total_credited":float(total_credited),
        "total_remaining":float(total_remaining),
        "history":fee_history
    })
@api.post("/fees/payment")
@roles("admin")
def pay_fee():
    b=request.get_json(silent=True) or {}
    try:
        sid=int(b.get("student_id")); s=Student.query.get(sid)
        if not s or s.status!="active": return err("Active student not found",404)
        oldest_month,oldest_balance=oldest_due_month(sid)
        requested_month=str(b.get("month") or "").strip()
        m=date.fromisoformat(requested_month+"-01")
        # Payment amount may be zero when the admin is applying a discount/waiver.
        # The shared money() helper intentionally rejects zero, so fee collection
        # must parse these two fields separately and only reject zero after both
        # values have been validated.
        def nonnegative_money(value):
            raw = 0 if value is None or str(value).strip() == "" else value
            n = Decimal(str(raw))
            if not n.is_finite() or n < 0:
                raise ValueError("Payment and discount cannot be negative")
            return n.quantize(Decimal("0.01"))

        amount=nonnegative_money(b.get("amount"))
        discount=nonnegative_money(b.get("discount_amount"))
        method=str(b.get("payment_method") or "").strip().lower()
        if method not in ("cash","upi","bank_transfer","other"): return err("Please select a valid payment method")
        if not oldest_month:return err("No outstanding fee is due for this student",409)
        if m!=oldest_month:return err(f"Please collect the oldest outstanding month first: {oldest_month.strftime('%B %Y')}",409)
        rows=_fee_rows_for_student(sid)
        actual_fee=_fee_base_for_month(rows,m)
        if actual_fee<=0:return err("No fee structure applies to this month")
        if amount < 0 or discount < 0:return err("Payment and discount cannot be negative")
        if amount <= 0 and discount <= 0:return err("Enter a payment amount or a discount")
        if amount + discount > oldest_balance:
            return err(f"Payment + discount cannot exceed the remaining balance for {oldest_month.strftime('%B %Y')}: ₹{oldest_balance:.2f}",409)
        rno=f"RCPT-{now_ist():%Y%m%d%H%M%S}-{__import__('secrets').token_hex(2).upper()}"
        p=FeePayment(student_id=sid,fee_month=m,amount=amount,discount_amount=discount,payment_method=method,collected_by=current_user().id,receipt_number=rno,notes=str(b.get("notes") or "").strip() or None)
        db.session.add(p); db.session.flush()
        r=Receipt(fee_payment_id=p.id,receipt_number=rno); db.session.add(r)
        audit(current_user().id,"collect_fee","fee_payment",p.id,f"{rno}; payment=₹{amount:.2f}; discount=₹{discount:.2f}"); db.session.commit()
        a=Admin.query.filter_by(user_id=current_user().id).first()
        # Describe the courses that actually contribute to this month's fee,
        # rather than whichever class happens to appear first in the profile.
        course_details = _fee_courses_for_month(rows, m)
        course_label = ", ".join(
            f"{c['name']} ({c['batch']})" if c["batch"] else c["name"]
            for c in course_details
        )
        teacher_label = ", ".join(dict.fromkeys(
            name for c in course_details for name in c["teachers"]
        ))
        month_balance = next((x for x in _fee_month_balances(sid) if x["month"] == m), None)
        gross_due = month_balance["due"] if month_balance else oldest_balance
        receipt_data={"receipt_number":rno,"student":s.name,"student_id":s.student_id,"class":course_label,
                      "courses":course_details,"teacher":teacher_label,"fee_month":m.strftime("%B %Y"),"amount":float(p.amount),
                      "discount":float(p.discount_amount or 0),"gross_due":float(gross_due),
                      "net_due":float(max(Decimal("0.00"),gross_due-discount)),
                      "total_adjustment":float(p.amount+(p.discount_amount or 0)),
                      "payment_method":p.payment_method,"payment_date":iso_ist(p.payment_date),"collected_by":a.name if a else "Admin","remaining":float(month_balance["balance"] if month_balance else max(Decimal("0.00"),oldest_balance-amount-discount))}
        return ok({"id":p.id,"receipt_id":r.id,"receipt_number":rno,"receipt":receipt_data},"Fee payment recorded",201)
    except IntegrityError:
        db.session.rollback();return err("Payment could not be recorded because of a database constraint. Run the fee-payment migration included with this update.",409)
    except Exception:
        db.session.rollback();return err("Invalid payment data")
@api.get("/receipts")
@roles("admin")
def receipts():
    q = request.args.get("q", "").strip().lower()
    query = (db.session.query(Receipt, FeePayment, Student.name, Student.student_id)
        .select_from(Receipt)
        .join(FeePayment, FeePayment.id == Receipt.fee_payment_id)
        .join(Student, Student.id == FeePayment.student_id))
    if q:
        query = query.filter(or_(Receipt.receipt_number.icontains(q, autoescape=True),
                                 Student.student_id.icontains(q, autoescape=True),
                                 Student.name.icontains(q, autoescape=True)))
    rows = query.order_by(Receipt.generated_at.desc(), Receipt.id.desc()).limit(_bounded_limit(100, 500)).all()
    if q:
        rows = [row for row in rows if q in f"{row[0].receipt_number} {row[3]} {row[2]}".lower()]
    balances = _fee_month_balances_bulk({payment.student_id for _, payment, _, _ in rows})
    due_by_month = {sid: {row["month"]: row["due"] for row in monthly}
                    for sid, monthly in balances.items()}
    out = []
    for receipt, payment, name, student_code in rows:
        gross_due = due_by_month.get(payment.student_id, {}).get(payment.fee_month.replace(day=1), Decimal("0.00"))
        discount = payment.discount_amount or Decimal("0.00")
        out.append({
            "id": receipt.id, "receipt_number": receipt.receipt_number, "student_name": name,
            "student_id": student_code, "month": payment.fee_month.strftime("%B %Y"),
            "amount": float(payment.amount), "discount": float(discount), "gross_due": float(gross_due),
            "net_due": float(max(Decimal("0.00"), gross_due - discount)),
            "total_adjustment": float(payment.amount + discount), "method": payment.payment_method,
            "generated_at": iso_ist(receipt.generated_at),
        })
    return ok(out)

@api.get("/receipts/<int:id>")
@roles("admin")
def receipt(id):
    r=Receipt.query.get(id)
    if not r:return err("Receipt not found",404)
    p=FeePayment.query.get(r.fee_payment_id)
    if not p:return err("Payment not found",404)
    s=Student.query.get(p.student_id);a=Admin.query.filter_by(user_id=p.collected_by).first()
    course_details=_fee_courses_for_month(_fee_rows_for_student(p.student_id),p.fee_month)
    course_label = ", ".join(f"{c['name']} ({c['batch']})" if c["batch"] else c["name"] for c in course_details)
    teacher_label = ", ".join(dict.fromkeys(name for c in course_details for name in c["teachers"]))
    balances=_fee_month_balances(p.student_id)
    month_balance=next((x for x in balances if x["month"]==p.fee_month.replace(day=1)), None)
    remaining=month_balance["balance"] if month_balance else Decimal("0.00")
    gross_due = month_balance["due"] if month_balance else Decimal("0.00")
    return ok({"receipt_number":r.receipt_number,"student":s.name if s else "","student_id":s.student_id if s else "",
               "class":course_label,"courses":course_details,"teacher":teacher_label,
               "fee_month":p.fee_month.strftime("%B %Y"),"amount":float(p.amount),
               "discount":float(p.discount_amount or 0),"gross_due":float(gross_due),
               "net_due":float(max(Decimal("0.00"),gross_due-Decimal(str(p.discount_amount or 0)))),
               "total_adjustment":float(p.amount+(p.discount_amount or 0)),
               "payment_method":p.payment_method,"payment_date":iso_ist(p.payment_date),
               "collected_by":a.name if a else "Admin","remaining":float(max(Decimal("0.00"),remaining))})


# Verify a bcrypt hash for an unknown ID as well, keeping authentication timing
# close to the known-ID case without slowing input validation.
_UNKNOWN_STUDENT_HASH = "$2b$12$t6fI/2vlZJB7AL8WwMVTquuPpegYESszeBwnhV/6VmB5LfIcb.EQC"


def _student_document_error(message, status=400, code=None):
    from flask import jsonify

    response = jsonify(success=False, message=message, code=code)
    response.status_code = status
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _student_document_photo(student):
    path = (student.photo or "").lstrip("/")
    prefixes = ("api/uploads/photos/", "uploads/photos/", "backend/uploads/photos/")
    prefix = next((prefix for prefix in prefixes if path.startswith(prefix)), None)
    if not prefix:
        return None
    filename = path[len(prefix):]
    if not filename or secure_filename(filename) != filename:
        return None
    try:
        asset = db.session.get(PhotoAsset, filename)
        if asset:
            return _stored_photo_bytes(asset)
        legacy = os.path.join(os.path.dirname(__file__), "uploads", "photos", filename)
        if os.path.isfile(legacy):
            with open(legacy, "rb") as photo:
                return photo.read()
    except Exception:
        current_app.logger.warning("Could not load student photo for ID download", exc_info=True)
    return None


@api.post("/public/student-documents/download")
@limiter.limit("8 per minute", scope="public_student_documents", on_breach=lambda _: _student_document_error(
    "Too many download attempts. Please try again in a minute.", 429))
def download_public_student_document():
    from .student_document_pdf import fee_receipts_pdf, student_id_pdf

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _student_document_error("Enter your student ID and password.")
    kind = payload.get("document_type")
    if kind not in ("id_card", "receipt"):
        return _student_document_error("Choose an ID card or receipt.")
    student_code = payload.get("student_id")
    password = payload.get("password")
    if (not isinstance(student_code, str) or not student_code.strip() or len(student_code.strip()) > 30
            or not isinstance(password, str) or not password or len(password) > 1024):
        return _student_document_error("Enter a valid student ID and password.")

    month = None
    if kind == "receipt":
        value = payload.get("month")
        try:
            if not isinstance(value, str) or len(value) != 7:
                raise ValueError
            month = date.fromisoformat(value + "-01")
        except ValueError:
            return _student_document_error("Select a valid receipt month.")

    credentials = (db.session.query(Student, User.password_hash)
        .join(User, User.id == Student.user_id)
        .filter(Student.student_id == student_code.strip(), Student.status == "active",
                User.role == "student", User.is_active.is_(True))
        .first())
    try:
        password_valid = cp(password, credentials.password_hash if credentials else _UNKNOWN_STUDENT_HASH)
    except ValueError:
        password_valid = False
    if not credentials or not password_valid:
        return _student_document_error("Invalid student ID or password.", 401)
    student = credentials.Student

    if kind == "id_card":
        photo = _student_document_photo(student)
        try:
            document = student_id_pdf(student, photo)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            if not photo:
                raise
            document = student_id_pdf(student, None)
        filename = f"{secure_filename(student.student_id) or 'student'}-id-card.pdf"
    else:
        balance = next((item for item in _fee_month_balances(student.id) if item["month"] == month), None)
        if balance and balance["balance"] > 0:
            return _student_document_error(
                f"Fees are due for {month:%B %Y}. Remaining balance: ₹{balance['balance']:,.2f}.", 409, "FEE_DUE")
        receipts = (db.session.query(Receipt, FeePayment, Admin.name)
            .join(FeePayment, FeePayment.id == Receipt.fee_payment_id)
            .outerjoin(Admin, Admin.user_id == FeePayment.collected_by)
            .filter(FeePayment.student_id == student.id, FeePayment.fee_month == month)
            .order_by(FeePayment.payment_date, FeePayment.id).all())
        if not receipts:
            return _student_document_error(f"No receipt is available for {month:%B %Y}.", 404)
        courses = _fee_courses_for_month(_fee_rows_for_student(student.id), month)
        course_name = ", ".join(f"{course['name']} ({course['batch']})" if course["batch"] else course["name"]
                                for course in courses)
        document = fee_receipts_pdf(student, month, receipts, balance, course_name)
        filename = f"fee-receipt-{month:%Y-%m}.pdf"

    response = send_file(document, mimetype="application/pdf", as_attachment=True, download_name=filename)
    response.headers["Cache-Control"] = "private, no-store"
    return response


def teacher_for_user():
    return Teacher.query.filter_by(user_id=current_user().id).first()
def student_for_user():
    return Student.query.filter_by(user_id=current_user().id).first()

def _teacher_current_schedule(t, class_id, now=None):
    # Dashboard needs the complete schedule for today, not only the class
    # that is running at this exact minute.  The old implementation filtered
    # to start_time <= now <= end_time, which made upcoming and completed
    # classes disappear from the teacher dashboard.
    now=now or datetime.now(ZoneInfo("Asia/Kolkata"))
    c=Class.query.get(class_id)
    if not c or c.status!="active":return None
    rows=_effective_class_schedule(c,now.date(),1)
    return [x for x in rows if x.get("teacher_id")==t.id and x.get("date")==now.date().isoformat()]

@api.get("/teacher/dashboard")
@roles("teacher")
def teacher_dashboard():
    t=teacher_for_user()
    if t is None:
        return err("Your teacher profile could not be found. Contact the institute.", 404)
    alloc=TeacherClass.query.filter_by(teacher_id=t.id,status="active").all()
    class_ids={a.class_id for a in alloc}
    # Include one-time extra classes assigned to this teacher.
    today=datetime.now(ZoneInfo("Asia/Kolkata")).date()
    extras=ScheduleException.query.filter_by(week_start=_week_start(today),kind="extra",schedule_date=today,teacher_id=t.id).all()
    class_ids.update(x.class_id for x in extras)
    ids={x.student_id for x in StudentClass.query.filter(StudentClass.class_id.in_(class_ids or [-1]),StudentClass.status=="active").all()}
    classes={c.id:c for c in Class.query.filter(Class.id.in_(class_ids or [-1])).all()}
    class_data={x["id"]:x for x in _class_objs_bulk(classes.values())}
    todays=[]
    upcoming=[]
    schedules_by_class = _effective_class_schedule_bulk(classes.values(), today, 8)
    for cid in class_ids:
        if cid not in class_data: continue
        c=classes.get(cid)
        if not c: continue
        rows=schedules_by_class.get(cid, [])
        for row in rows:
            if row.get("teacher_id")!=t.id: continue
            payload=dict(class_data[cid],start_time=row["start_time"],end_time=row["end_time"],schedule_kind=row["kind"],date=row.get("date",today.isoformat()),day=row.get("day"))
            if row.get("date")==today.isoformat(): todays.append(payload)
            elif row.get("date")>today.isoformat(): upcoming.append(payload)

    # Avoid duplicate rows when a normal allocation and an exception resolve
    # to the same session.
    def unique_sessions(rows):
        seen=set(); out=[]
        for x in rows:
            key=(x.get("class_id",x.get("id")),x.get("date"),x.get("start_time"),x.get("end_time"),x.get("teacher_id",t.id))
            if key in seen: continue
            seen.add(key); out.append(x)
        return out

    recent=Classwork.query.filter_by(teacher_id=t.id).order_by(Classwork.work_date.desc(),Classwork.id.desc()).limit(5).all()
    return _dashboard_response({"teacher":teacher_obj(t),"total_students":len(ids),"total_classes":len(class_ids),
               "todays_classes":sorted(unique_sessions(todays),key=lambda x:x["start_time"]),
               "upcoming_classes":sorted(unique_sessions(upcoming),key=lambda x:(x.get("date",""),x["start_time"]))[:10],
               "pending_homework":Homework.query.filter_by(teacher_id=t.id).filter(Homework.due_date>=today).count(),
               "recent_classwork":_classwork_objs_bulk(recent)}, t)
@api.get("/teacher/students")
@roles("teacher")
def teacher_students():
    t=teacher_for_user();alloc=TeacherClass.query.filter_by(teacher_id=t.id,status="active").all();class_ids={a.class_id for a in alloc};student_ids={x.student_id for x in StudentClass.query.filter(StudentClass.class_id.in_(class_ids or [-1]),StudentClass.status=="active").all()};q=request.args.get("q","").lower();rows=Student.query.filter(Student.id.in_(student_ids or [-1])).order_by(Student.name).all();rows=[s for s in rows if not q or q in f"{s.name} {s.student_id}".lower()];return ok(_student_objs_bulk(rows,private=False))
def attendance_state(tc, now=None):
    now = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    active = tc.day_of_week == now.weekday() and tc.start_time <= now.time() <= tc.end_time
    return {"active": active, "day_of_week": tc.day_of_week,
            "start_time": tc.start_time.strftime("%H:%M"),
            "end_time": tc.end_time.strftime("%H:%M")}

@api.get("/teacher/classes")
@roles("teacher")
def my_classes():
    t=teacher_for_user(); now=datetime.now(ZoneInfo("Asia/Kolkata"))
    allocations=TeacherClass.query.filter_by(teacher_id=t.id,status="active").all()
    class_ids={a.class_id for a in allocations}
    extras=ScheduleException.query.filter_by(week_start=_week_start(now.date()),kind="extra",
                                             schedule_date=now.date(),teacher_id=t.id).all()
    class_ids.update(x.class_id for x in extras)
    classes={c.id:c for c in Class.query.filter(Class.id.in_(class_ids or [-1]),Class.status=="active").all()}
    items={x["id"]:x for x in _class_objs_bulk(classes.values())};out=[];seen_class_ids=set()
    schedules_by_class = _effective_class_schedule_bulk(classes.values(), now.date(), 1)
    student_counts = dict(db.session.query(
        StudentClass.class_id, func.count(StudentClass.id)
    ).filter(
        StudentClass.class_id.in_(class_ids or [-1]),
        StudentClass.status=="active"
    ).group_by(StudentClass.class_id).all())
    attendance_rows = Attendance.query.filter(
        Attendance.class_id.in_(class_ids or [-1]),
        Attendance.attendance_date==now.date()
    ).all()
    attendance_counts = {}
    attendance_students_by_session = {}
    for ar in attendance_rows:
        key=(ar.class_id, ar.session_start_time, ar.session_end_time)
        attendance_counts[key]=attendance_counts.get(key,0)+1
        attendance_students_by_session.setdefault(key, set()).add(ar.student_id)

    enrolled_by_class = {cid: [] for cid in class_ids}
    for student_id, class_id in db.session.query(
        StudentClass.student_id, StudentClass.class_id
    ).filter(
        StudentClass.class_id.in_(class_ids or [-1]),
        StudentClass.status == "active",
    ).all():
        enrolled_by_class.setdefault(class_id, []).append(student_id)
    attendance_rows_to_add = []

    for a in allocations:
        if a.class_id in seen_class_ids:continue
        seen_class_ids.add(a.class_id)
        item=items.get(a.class_id)
        if not item:continue
        item=dict(item)
        todays=[x for x in schedules_by_class.get(a.class_id, [])
                if x.get("teacher_id")==t.id and x.get("date")==now.date().isoformat()]
        sessions=[]
        total_students=int(student_counts.get(a.class_id,0))
        for row in todays:
            marked=attendance_counts.get((
                a.class_id,
                datetime.strptime(row["start_time"],"%H:%M").time(),
                datetime.strptime(row["end_time"],"%H:%M").time()
            ),0)
            sh,sm=map(int,row["start_time"].split(":")); eh,em=map(int,row["end_time"].split(":"))
            st=now.replace(hour=sh,minute=sm,second=0,microsecond=0)
            et=now.replace(hour=eh,minute=em,second=0,microsecond=0)
            active=st<=now<=et
            # Once the scheduled session has ended, close any unsubmitted attendance
            # as absent for every active student rather than leaving the session uncounted.
            if now > et and total_students:
                session_key=(a.class_id,st.time(),et.time())
                existing_ids=attendance_students_by_session.setdefault(session_key,set())
                enrolled=enrolled_by_class.get(a.class_id,[])
                missing=[sid for sid in enrolled if sid not in existing_ids]
                attendance_rows_to_add.extend(
                    Attendance(student_id=sid,class_id=a.class_id,attendance_date=now.date(),session_start_time=st.time(),session_end_time=et.time(),status="absent",marked_by=t.user_id)
                    for sid in missing
                )
                existing_ids.update(missing)
                if missing:
                    attendance_counts[session_key]=len(existing_ids)
                    marked=len(existing_ids)
            sessions.append({**row,"active":active,"marked_count":marked,"student_count":total_students,
                             "attendance_complete":total_students==0 or marked>=total_students})
        current=next((x for x in sessions if x["active"]),None)
        item["today_schedules"]=sessions
        item["attendance_active"]=bool(current)
        item["attendance_complete"]=bool(current and current["attendance_complete"])
        item["attendance_schedule"]=(current or (sessions[0] if sessions else
                                  {"date":now.date().isoformat(),"start_time":None,"end_time":None,"kind":None}))
        item["today_schedule"]=current or (sessions[0] if sessions else None)
        out.append(item)
    # Extra class can be taught by a teacher who is not normally allotted to the course.
    for ex in extras:
        item=items.get(ex.class_id)
        if not item:continue
        if any(x["id"]==item["id"] for x in out):continue
        item=dict(item)
        total_students=int(student_counts.get(ex.class_id,0))
        st=ex.start_time; et=ex.end_time
        now_t=now.time().replace(second=0,microsecond=0)
        marked=attendance_counts.get((ex.class_id,st,et),0)
        if now.time().replace(tzinfo=None) > et and total_students:
            session_key=(ex.class_id,st,et)
            existing_ids=attendance_students_by_session.setdefault(session_key,set())
            enrolled=enrolled_by_class.get(ex.class_id,[])
            missing=[sid for sid in enrolled if sid not in existing_ids]
            attendance_rows_to_add.extend(
                Attendance(student_id=sid,class_id=ex.class_id,attendance_date=now.date(),session_start_time=st,session_end_time=et,status="absent",marked_by=t.user_id)
                for sid in missing
            )
            existing_ids.update(missing)
            if missing:
                attendance_counts[session_key]=len(existing_ids)
                marked=len(existing_ids)
        session={"date":now.date().isoformat(),"allocation_id":None,"teacher_id":t.id,
                 "teacher_name":t.name,"start_time":st.strftime("%H:%M"),"end_time":et.strftime("%H:%M"),
                 "day_of_week":now.weekday(),"room":item.get("room"),"kind":"extra",
                 "active":st<=now_t<=et,"marked_count":marked,"student_count":total_students,
                 "attendance_complete":total_students==0 or marked>=total_students}
        item["today_schedules"]=[session];item["today_schedule"]=session
        item["attendance_active"]=session["active"];item["attendance_complete"]=session["attendance_complete"]
        item["attendance_schedule"]=session
        out.append(item)
    if attendance_rows_to_add:
        db.session.add_all(attendance_rows_to_add)
        db.session.commit()
    out.sort(key=lambda x:(not x.get("attendance_active",False),
                           x.get("attendance_schedule",{}).get("start_time") or "99:99",
                           x.get("class_name","").lower()))
    return ok(out)

@api.get("/teacher/classes/<int:class_id>/attendance")
@roles("teacher")
def get_attendance(class_id):
    t=teacher_for_user(); now=datetime.now(ZoneInfo("Asia/Kolkata"))
    c=Class.query.get(class_id)
    if not c or c.status!="active":return err("Course not found",404)
    allocations=TeacherClass.query.filter_by(teacher_id=t.id,class_id=class_id,status="active").all()
    rows=[x for x in _effective_class_schedule(c,now.date(),1) if x.get("teacher_id")==t.id and x.get("date")==now.date().isoformat()]
    start_arg=request.args.get("start_time")
    end_arg=request.args.get("end_time")
    effective=next((x for x in rows if x.get("start_time")==start_arg and x.get("end_time")==end_arg),None) if start_arg or end_arg else next((x for x in rows if x["start_time"]<=now.strftime("%H:%M")<=x["end_time"]),None)
    if not allocations and not effective:return err("Class is not assigned to you",403)
    if not effective:
        return ok({"class_id":class_id,"active":False,"date":now.date().isoformat(),"start_time":start_arg,"end_time":end_arg,"students":[]})
    students=(Student.query.join(StudentClass,StudentClass.student_id==Student.id)
              .filter(StudentClass.class_id==class_id,StudentClass.status=="active",Student.status=="active")
              .order_by(Student.name.asc()).all())
    st=datetime.strptime(effective["start_time"],"%H:%M").time(); et=datetime.strptime(effective["end_time"],"%H:%M").time()
    records={x.student_id:x for x in Attendance.query.filter_by(class_id=class_id,attendance_date=now.date(),session_start_time=st,session_end_time=et).all()}
    return ok({"class_id":class_id,"active":True,"date":now.date().isoformat(),"start_time":effective["start_time"],"end_time":effective["end_time"],
               "schedule_kind":effective["kind"],"students":[{"id":s.id,"student_id":s.student_id,"name":s.name,"status":records[s.id].status if s.id in records else None} for s in students]})

@api.post("/teacher/classes/<int:class_id>/attendance")
@roles("teacher")
def save_attendance(class_id):
    t=teacher_for_user(); now=datetime.now(ZoneInfo("Asia/Kolkata"))
    c=Class.query.get(class_id)
    if not c or c.status!="active":return err("Course not found",404)
    b=request.get_json() or {}
    start_arg=str(b.get("start_time") or ""); end_arg=str(b.get("end_time") or "")
    rows=[x for x in _effective_class_schedule(c,now.date(),1) if x.get("teacher_id")==t.id and x.get("date")==now.date().isoformat()]
    effective=next((x for x in rows if x.get("start_time")==start_arg and x.get("end_time")==end_arg),None)
    if not effective:return err("This attendance session is not scheduled for you today",403)
    if not (effective["start_time"]<=now.strftime("%H:%M")<=effective["end_time"]):return err("Attendance can only be submitted during the scheduled class hours",403)
    attendance_rows=b.get("attendance")
    if not isinstance(attendance_rows,list) or not attendance_rows:return err("Please mark attendance for all students before submitting")
    allowed={x.student_id for x in StudentClass.query.filter_by(class_id=class_id,status="active").all()}; seen=set()
    st=datetime.strptime(effective["start_time"],"%H:%M").time(); et=datetime.strptime(effective["end_time"],"%H:%M").time()
    try:
        for item in attendance_rows:
            student_id=int(item.get("student_id",0)); status=str(item.get("status","")).lower()
            if student_id in seen:return err("Duplicate student in attendance")
            if student_id not in allowed:return err("Student is not allotted to this course",403)
            if status not in ("present","absent"):return err("Every student must be marked present or absent")
            seen.add(student_id)
        missing=allowed-seen
        if missing:return err("Please mark attendance for every student before submitting")
        student_ids=[int(item["student_id"]) for item in attendance_rows]
        existing=Attendance.query.filter(Attendance.class_id==class_id,Attendance.attendance_date==now.date(),Attendance.session_start_time==st,Attendance.session_end_time==et,Attendance.student_id.in_(student_ids or [-1])).all()
        existing_by_student={x.student_id:x for x in existing}
        for item in attendance_rows:
            student_id=int(item["student_id"]);status=str(item["status"]).lower(); rec=existing_by_student.get(student_id)
            if rec: rec.status=status; rec.marked_by=current_user().id
            else: db.session.add(Attendance(student_id=student_id,class_id=class_id,attendance_date=now.date(),session_start_time=st,session_end_time=et,status=status,marked_by=current_user().id))
        db.session.commit();return ok({"date":now.date().isoformat(),"start_time":effective["start_time"],"end_time":effective["end_time"],"count":len(attendance_rows)},"Attendance submitted successfully")
    except Exception:
        db.session.rollback();return err("Could not submit attendance")

@api.get("/teacher/classes/<int:class_id>/attendance/history")
@roles("teacher")
def attendance_history(class_id):
    """Attendance history for a teacher's assigned course, optionally by date."""
    t=teacher_for_user()
    if not TeacherClass.query.filter_by(
        teacher_id=t.id,class_id=class_id,status="active").first():
        return err("Class not assigned to you",403)
    c=Class.query.get(class_id)
    if not c or c.status!="active":return err("Course not found",404)

    date_filter=request.args.get("date","").strip()
    from_date=request.args.get("from","").strip()
    to_date=request.args.get("to","").strip()

    query=Attendance.query.filter_by(class_id=class_id)
    try:
        if date_filter:
            query=query.filter(Attendance.attendance_date==date.fromisoformat(date_filter))
        elif from_date or to_date:
            if from_date: query=query.filter(Attendance.attendance_date>=date.fromisoformat(from_date))
            if to_date: query=query.filter(Attendance.attendance_date<=date.fromisoformat(to_date))
    except ValueError:
        return err("Invalid attendance date")

    records=query.order_by(Attendance.attendance_date.desc(),Attendance.student_id.asc()).limit(_bounded_limit(1000,2000)).all()
    student_ids={r.student_id for r in records}
    students={s.id:s for s in Student.query.filter(Student.id.in_(student_ids)).all()} if student_ids else {}

    grouped={}
    for r in records:
        day=r.attendance_date.isoformat()
        start=r.session_start_time.strftime("%H:%M") if r.session_start_time else None
        end=r.session_end_time.strftime("%H:%M") if r.session_end_time else None
        key=(day,start,end)
        grouped.setdefault(key,[]).append({
            "student_id":students[r.student_id].student_id if r.student_id in students else "",
            "name":students[r.student_id].name if r.student_id in students else "Unknown",
            "status":r.status
        })
    days=[]
    for (day,start,end),items in grouped.items():
        items.sort(key=lambda x:x["name"].lower())
        days.append({
            "date":day,
            "day":date.fromisoformat(day).strftime("%A"),
            "start_time":start,
            "end_time":end,
            "present":sum(1 for x in items if x["status"]=="present"),
            "absent":sum(1 for x in items if x["status"]=="absent"),
            "students":items
        })
    days.sort(key=lambda x:(x["date"],x.get("start_time") or ""),reverse=True)
    return ok({"class_id":class_id,"class_name":c.class_name,
               "batch":c.batch,"subject":(subject_obj(c.subject_id).name if subject_obj(c.subject_id) else ""),
               "history":days})

@api.get("/homework")
@roles("admin","teacher","student")
def get_homework():
    u=current_user();q=Homework.query
    if u.role=="teacher":q=q.filter_by(teacher_id=teacher_for_user().id)
    if u.role=="student":q=q.filter(Homework.class_id.in_([x.class_id for x in StudentClass.query.filter_by(student_id=student_for_user().id,status="active").all()] or [-1]))
    return ok(_homework_objs_bulk(q.order_by(Homework.homework_date.desc()).limit(_bounded_limit()).all()))
@api.post("/homework")
@roles("teacher")
def add_homework():
    t=teacher_for_user();b=request.get_json() or {};cid=int(b["class_id"])
    if not TeacherClass.query.filter_by(teacher_id=t.id,class_id=cid,status="active").first():return err("Unauthorized",403)
    h=Homework(class_id=cid,teacher_id=t.id,subject_id=int(b["subject_id"]),homework_date=pd(b["homework_date"],True),due_date=pd(b["due_date"],True),title=str(b["title"]).strip(),description=str(b["description"]).strip());db.session.add(h);db.session.commit();return ok(homework_obj(h),"Homework added",201)
@api.put("/homework/<int:id>")
@roles("teacher")
def edit_homework(id):
    t=teacher_for_user();h=Homework.query.get(id)
    if not h or h.teacher_id!=t.id:return err("Not found",404)
    b=request.get_json() or {}
    try:
        cid=int(b.get("class_id",h.class_id))
        if not TeacherClass.query.filter_by(teacher_id=t.id,class_id=cid,status="active").first():return err("Unauthorized",403)
        h.class_id=cid;h.subject_id=int(b.get("subject_id",h.subject_id));h.homework_date=pd(b.get("homework_date",h.homework_date),True);h.due_date=pd(b.get("due_date",h.due_date),True);h.title=str(b.get("title",h.title)).strip();h.description=str(b.get("description",h.description)).strip()
        db.session.commit();return ok(homework_obj(h),"Homework updated")
    except Exception:
        db.session.rollback();return err("Invalid homework data")
@api.delete("/homework/<int:id>")
@roles("teacher")
def del_homework(id):
    h=Homework.query.get(id)
    if not h or h.teacher_id!=teacher_for_user().id:return err("Not found",404)
    db.session.delete(h);db.session.commit();return ok(message="Homework deleted")

@api.get("/classwork")
@roles("admin","teacher","student")
def get_classwork():
    u=current_user();q=Classwork.query
    if u.role=="teacher":q=q.filter_by(teacher_id=teacher_for_user().id)
    if u.role=="student":q=q.filter(Classwork.class_id.in_([x.class_id for x in StudentClass.query.filter_by(student_id=student_for_user().id,status="active").all()] or [-1]))
    return ok(_classwork_objs_bulk(q.order_by(Classwork.work_date.desc(),Classwork.id.desc()).limit(_bounded_limit()).all()))

def _classwork_for_teacher(id):
    t=teacher_for_user();w=Classwork.query.get(id)
    if not w or w.teacher_id!=t.id:return None
    return w

@api.post("/classwork")
@roles("teacher")
def add_classwork():
    """Create classwork and optionally its attachments in one request.

    The teacher page uses multipart/form-data when files are selected.  JSON
    remains supported for older clients and for classwork without files.
    Keeping creation + attachments in one transaction prevents a successful
    classwork row from being left behind when an attachment upload fails.
    """
    t=teacher_for_user()
    is_multipart=request.mimetype.startswith("multipart/form-data")
    b=request.form if is_multipart else (request.get_json(silent=True) or {})
    try:
        cid=int(b.get("class_id"))
        sid=int(b.get("subject_id"))
    except (TypeError,ValueError):
        return err("Please select a valid course and subject")

    if not TeacherClass.query.filter_by(teacher_id=t.id,class_id=cid,status="active").first():
        return err("You are not assigned to this course",403)
    if not Class.query.filter_by(id=cid,status="active").first():
        return err("Selected course is not active",404)
    if not Subject.query.filter_by(id=sid,is_active=True).first():
        return err("Selected subject was not found",404)

    topic=str(b.get("topic") or "").strip()
    description=str(b.get("description") or "").strip()
    notes=str(b.get("notes") or "").strip() or None
    if not topic:
        return err("Topic is required")
    if not description:
        return err("Description is required")

    try:
        work_date=pd(b.get("work_date"),True)
    except Exception:
        return err("Please select a valid date")

    files=[]
    if is_multipart:
        files=[f for f in request.files.getlist("attachments") if f and f.filename]
        max_size=15*1024*1024
        for f in files:
            mime=_classwork_attachment_mime(f.filename)
            if not mime:
                return err(f"Unsupported attachment type: {f.filename}")
            # Read once so the size check is exact and the same bytes are stored.
            data=f.read()
            if not data:
                return err(f"The selected file is empty: {f.filename}")
            if len(data)>max_size:
                return err(f"{f.filename} is too large. Maximum size is 15 MB per file")
            f._rmcti_data=data
            f._rmcti_mime=mime

    try:
        w=Classwork(class_id=cid,teacher_id=t.id,subject_id=sid,work_date=work_date,
                    topic=topic,description=description,notes=notes)
        db.session.add(w)
        db.session.flush()

        created=[]
        for f in files:
            name=secure_filename(f.filename) or f"classwork-{uuid.uuid4().hex}"
            mime=f._rmcti_mime
            resource_type_hint = "image" if mime.startswith("image/") else "raw"
            cloud_url, public_id, resource_type = _r2_upload(f._rmcti_data, name, folder=os.getenv("R2_FILE_FOLDER", "rmcti/classwork"), resource_type=resource_type_hint, content_type=f.mimetype or "application/octet-stream")
            a=ClassworkAttachment(classwork_id=w.id,original_filename=name,
                                  mime_type=mime,file_size=len(f._rmcti_data),
                                  cloudinary_url=cloud_url,cloudinary_public_id=public_id,cloudinary_resource_type="r2",storage_key=public_id,data=None)
            db.session.add(a)
            created.append(a)

        db.session.commit()
        payload=classwork_obj(w)
        return ok(payload,"Classwork added",201)
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Could not create classwork")
        message="Could not create classwork. Please make sure the classwork tables are migrated."
        return err(message,500)
@api.put("/classwork/<int:id>")
@roles("teacher")
def edit_classwork(id):
    t=teacher_for_user();w=Classwork.query.get(id)
    if not w or w.teacher_id!=t.id:return err("Not found",404)
    b=request.get_json() or {}
    try:
        cid=int(b.get("class_id",w.class_id))
        if not TeacherClass.query.filter_by(teacher_id=t.id,class_id=cid,status="active").first():return err("Unauthorized",403)
        w.class_id=cid;w.subject_id=int(b.get("subject_id",w.subject_id));w.work_date=pd(b.get("work_date",w.work_date),True);w.topic=str(b.get("topic",w.topic)).strip();w.description=str(b.get("description",w.description)).strip();w.notes=b.get("notes",w.notes)
        db.session.commit();return ok(classwork_obj(w),"Classwork updated")
    except Exception:
        db.session.rollback();return err("Invalid classwork data")

@api.post("/classwork/<int:id>/attachments")
@roles("teacher")
def add_classwork_attachment(id):
    w=_classwork_for_teacher(id)
    if not w:
        return err("Classwork not found or you are not assigned to this classwork",404)

    files=[f for f in request.files.getlist("file") if f and f.filename]
    if not files:
        return err("Please select at least one file")

    max_size=15*1024*1024
    created=[]
    try:
        prepared=[]
        for f in files:
            mime=_classwork_attachment_mime(f.filename)
            if not mime:
                raise ValueError(f"Unsupported attachment type: {f.filename}")
            data=f.read()
            if not data:
                raise ValueError(f"The selected file is empty: {f.filename}")
            if len(data)>max_size:
                raise ValueError(f"{f.filename} is too large. Maximum size is 15 MB per file")
            prepared.append((f,data,mime))

        for f,data,mime in prepared:
            name=secure_filename(f.filename) or f"classwork-{uuid.uuid4().hex}"
            resource_type_hint = "image" if mime.startswith("image/") else "raw"
            cloud_url, public_id, resource_type = _r2_upload(data, name, folder=os.getenv("R2_FILE_FOLDER", "rmcti/classwork"), resource_type=resource_type_hint, content_type=f.mimetype or "application/octet-stream")
            a=ClassworkAttachment(
                classwork_id=w.id,
                original_filename=name,
                mime_type=mime,
                file_size=len(data),
                cloudinary_url=cloud_url,
                cloudinary_public_id=public_id,
                cloudinary_resource_type="r2",
                storage_key=public_id,
                data=None,
            )
            db.session.add(a)
            created.append(a)

        db.session.commit()
        result=[{
            "id":a.id,
            "filename":a.original_filename,
            "mime_type":a.mime_type,
            "file_size":a.file_size,
            "download_url":f"/api/classwork/attachments/{a.id}/download",
        } for a in created]
        return ok(result, f"{len(result)} file{'s' if len(result)!=1 else ''} attached",201)
    except ValueError as e:
        db.session.rollback()
        return err(str(e))
    except Exception:
        db.session.rollback()
        return err("Could not attach the file. Please check that the classwork attachment table exists in the database.")

@api.delete("/classwork/attachments/<int:id>")
@roles("teacher")
def delete_classwork_attachment(id):
    a=ClassworkAttachment.query.get(id);t=teacher_for_user()
    w=Classwork.query.get(a.classwork_id) if a else None
    if not a or not w or w.teacher_id!=t.id:return err("Not found",404)
    try:
        if a.cloudinary_public_id:
            _r2_delete(a.cloudinary_public_id)
        db.session.delete(a);db.session.commit();return ok(message="Attachment deleted")
    except Exception:
        db.session.rollback();return err("Could not delete attachment")

@api.get("/classwork/attachments/<int:id>/download")
@roles("admin","teacher","student")
def download_classwork_attachment(id):
    a=ClassworkAttachment.query.get(id)
    if not a:return err("Attachment not found",404)
    w=Classwork.query.get(a.classwork_id)
    if not w:return err("Classwork not found",404)
    u=current_user()
    allowed=False
    if u.role=="admin": allowed=True
    elif u.role=="teacher": allowed=bool(w.teacher_id==teacher_for_user().id)
    else:
        s=student_for_user();allowed=bool(StudentClass.query.filter_by(student_id=s.id,class_id=w.class_id,status="active").first())
    if not allowed:return err("You do not have access to this file",403)
    if a.cloudinary_resource_type == "r2" and a.cloudinary_public_id:
        try:
            client,bucket=_r2_client(); obj=client.get_object(Bucket=bucket,Key=a.cloudinary_public_id); payload=obj["Body"].read(15*1024*1024+1)
            if len(payload)>15*1024*1024:return err("Stored file exceeds the download limit",413)
            return send_file(io.BytesIO(payload),mimetype=a.mime_type or "application/octet-stream",as_attachment=True,download_name=a.original_filename,max_age=60)
        except Exception:
            current_app.logger.exception("Could not retrieve R2 classwork attachment %s", id); return err("Could not retrieve this file from Cloudflare R2.",502)
    if a.cloudinary_url:
        try:
            import urllib.request
            req = urllib.request.Request(a.cloudinary_url, headers={"User-Agent": "RMCTI-file-proxy/1.0"})
            with urllib.request.urlopen(req, timeout=20) as remote:
                payload = remote.read(15 * 1024 * 1024 + 1)
            if len(payload) > 15 * 1024 * 1024:
                return err("Stored file exceeds the download limit", 413)
            return send_file(io.BytesIO(payload), mimetype=a.mime_type or "application/octet-stream",
                             as_attachment=True, download_name=a.original_filename, max_age=60)
        except Exception:
            current_app.logger.exception("Could not proxy classwork attachment %s", id)
            return err("Could not retrieve this file from storage. Please contact the administrator.", 502)
    if a.data:
        return send_file(io.BytesIO(bytes(a.data)),mimetype=a.mime_type,as_attachment=True,download_name=a.original_filename,max_age=300)
    return err("Attachment storage is unavailable",410)

@api.delete("/classwork/<int:id>")
@roles("teacher")
def del_classwork(id):
    w=Classwork.query.get(id)
    if not w or w.teacher_id!=teacher_for_user().id:return err("Not found",404)
    db.session.delete(w);db.session.commit();return ok(message="Classwork deleted")

@api.get("/student/dashboard")
@roles("student")
def student_dashboard():
    s=student_for_user()
    if s is None:
        return err("Your student profile could not be found. Contact the institute.", 404)
    x=student_obj(s,private=False)
    now=datetime.now(ZoneInfo("Asia/Kolkata"))
    today=now.date()
    month=today.replace(day=1)
    course_progress = (
        db.session.query(Class, StudentClass.status)
        .join(StudentClass, StudentClass.class_id == Class.id)
        .filter(StudentClass.student_id == s.id,
                or_(and_(StudentClass.status == "active", Class.status == "active"),
                    and_(StudentClass.status == "inactive", StudentClass.completed_at.is_not(None))))
        .order_by(Class.class_name, Class.id).all()
    )
    classes={course.id:course for course,status in course_progress if status=="active"}
    hw=_homework_objs_bulk(Homework.query.filter(Homework.class_id.in_(classes),
        Homework.due_date>=today).order_by(Homework.due_date, Homework.id).limit(5)) if classes else []
    balances=_fee_month_balances(s.id)
    fee = next((item["base"] for item in balances if item["month"] == month), Decimal("0.00"))
    total_due=sum((x["balance"] for x in balances),Decimal("0.00"))
    base_due=sum((max(Decimal("0.00"),x["base"]-x["paid"]) for x in balances),Decimal("0.00"))
    fine_due=max(Decimal("0.00"),total_due-base_due)
    subject_ids={c.subject_id for c in classes.values()}
    subjects={subject.id:subject for subject in Subject.query.filter(Subject.id.in_(subject_ids))} if subject_ids else {}
    todays=[]
    candidates=[]
    schedules_by_class = _effective_class_schedule_bulk(classes.values(), today, 8)
    for c in classes.values():
        for row in schedules_by_class.get(c.id, []):
            if row["date"]==today.isoformat():
                sub=subjects.get(c.subject_id)
                item={"class_id":c.id,"class_name":c.class_name,"batch":c.batch,"subject":sub.name if sub else "",
                      "room":c.room,"start_time":row["start_time"],"end_time":row["end_time"],
                      "teacher_name":row["teacher_name"],"kind":row["kind"]}
                todays.append(item)
            if row["date"]>=today.isoformat():
                dt=datetime.combine(date.fromisoformat(row["date"]),datetime.strptime(row["start_time"],"%H:%M").time(),tzinfo=now.tzinfo)
                if dt>now:candidates.append((dt,c,row))
    next_item=None
    if candidates:
        _,c,row=min(candidates,key=lambda z:z[0]);sub=subjects.get(c.subject_id)
        next_item={"class_id":c.id,"class_name":c.class_name,"batch":c.batch,"subject":sub.name if sub else "",
                   "day":DAYS[row["day_of_week"]],"date":row["date"],"start_time":row["start_time"],"end_time":row["end_time"],
                   "teacher_name":row["teacher_name"],"kind":row["kind"]}
    fee_status="PAID" if total_due<=0 else ("PARTIAL" if any(x["paid"]>0 for x in balances if x["balance"]>0) else "DUE")
    return _dashboard_response({"student":x,"todays_classes":sorted(todays,key=lambda z:z["start_time"]),
               "course_progress":[{"name":course.class_name,"status":"learning" if status=="active" else "completed"}
                                  for course,status in course_progress],
               "upcoming_homework":hw,"current_fee":{"amount":float(total_due),"base_due":float(base_due),"fine_due":float(fine_due),"status":fee_status,"monthly_fee":float(fee)},
               "total_fee_due":float(total_due),"total_fee_base_due":float(base_due),"total_fee_fine_due":float(fine_due),
               "next_class":next_item}, s)
@api.get("/student/routine")
@roles("student")
def student_routine():
    s=student_for_user()
    assigned=StudentClass.query.filter_by(student_id=s.id,status="active").all()
    classes={c.id:c for c in Class.query.filter(Class.id.in_([x.class_id for x in assigned] or [-1]),Class.status=="active").all()}
    subjects={x.id:x for x in Subject.query.filter(Subject.id.in_([c.subject_id for c in classes.values()] or [-1])).all()}
    start=_week_start(today_ist())
    out=[]
    schedules_by_class = _effective_class_schedule_bulk(classes.values(), start, 7)
    for c in classes.values():
        sub=subjects.get(c.subject_id)
        for x in schedules_by_class.get(c.id, []):
            out.append({"class_id":c.id,"class_name":c.class_name,"batch":c.batch,"subject":sub.name if sub else "","room":c.room,"day":DAYS[x["day_of_week"]],"day_of_week":x["day_of_week"],"date":x["date"],"start_time":x["start_time"],"end_time":x["end_time"],"teacher_name":x["teacher_name"],"teacher_id":x["teacher_code"],"kind":x["kind"]})
    return ok(sorted(out,key=lambda x:(x["date"],x["start_time"],x["subject"])))
@api.get("/student/homework")
@roles("student")
def student_homework():return get_homework()
@api.get("/student/saved-work")
@roles("student")
def list_student_saved_work():
    student=student_for_user()
    rows=StudentSavedWork.query.filter_by(student_id=student.id).order_by(StudentSavedWork.updated_at.desc(),StudentSavedWork.id.desc()).all()
    return ok([{"id":x.id,"title":x.title,"content":x.content,"filename":x.original_filename,"mime_type":x.mime_type,"file_size":x.file_size,"created_at":iso_ist(x.created_at),"updated_at":iso_ist(x.updated_at)} for x in rows])

@api.post("/student/saved-work")
@roles("student")
def create_student_saved_work():
    student=student_for_user(); title=str(request.form.get("title") or "").strip(); content=str(request.form.get("content") or "").strip(); f=request.files.get("file")
    if not title:return err("Please enter a title")
    if len(title)>255 or len(content)>100000:return err("Title or work content is too long",413)
    row=StudentSavedWork(student_id=student.id,title=title,content=content)
    try:
        if f and f.filename:
            data=f.read(15*1024*1024+1)
            if len(data)>15*1024*1024:return err("File must be 15 MB or smaller",413)
            name=secure_filename(f.filename) or "student-work-file"
            url,key,provider=_r2_upload(data,name,folder="rmcti/student-work",content_type=f.mimetype or "application/octet-stream")
            row.original_filename=name;row.mime_type=f.mimetype or "application/octet-stream";row.file_size=len(data);row.storage_key=key
        db.session.add(row);db.session.commit()
        return ok({"id":row.id,"title":row.title,"content":row.content,"filename":row.original_filename,"file_size":row.file_size,"updated_at":iso_ist(row.updated_at)},"Work saved",201)
    except Exception as exc:
        db.session.rollback();current_app.logger.exception("Could not save student work: %s",exc);return err("Could not save work. Check Cloudflare R2 configuration if you attached a file.",500)

@api.put("/student/saved-work/<int:id>")
@roles("student")
def update_student_saved_work(id):
    student=student_for_user();row=StudentSavedWork.query.filter_by(id=id,student_id=student.id).first()
    if not row:return err("Saved work not found",404)
    b=request.get_json(silent=True) or {};title=str(b.get("title") or "").strip();content=str(b.get("content") or "").strip()
    if not title:return err("Please enter a title")
    row.title=title[:255];row.content=content[:100000]
    db.session.commit();return ok({"id":row.id,"title":row.title,"content":row.content,"updated_at":iso_ist(row.updated_at)},"Work updated")

@api.delete("/student/saved-work/<int:id>")
@roles("student")
def delete_student_saved_work(id):
    student=student_for_user();row=StudentSavedWork.query.filter_by(id=id,student_id=student.id).first()
    if not row:return err("Saved work not found",404)
    try:
        if row.storage_key:_r2_delete(row.storage_key)
        db.session.delete(row);db.session.commit();return ok(message="Saved work deleted")
    except Exception:db.session.rollback();return err("Could not delete saved work",500)

@api.get("/student/saved-work/<int:id>/download")
@roles("student")
def download_student_saved_work(id):
    student=student_for_user();row=StudentSavedWork.query.filter_by(id=id,student_id=student.id).first()
    if not row or not row.storage_key:return err("Saved file not found",404)
    try:
        client,bucket=_r2_client();obj=client.get_object(Bucket=bucket,Key=row.storage_key)
        return send_file(io.BytesIO(obj["Body"].read(15*1024*1024+1)),mimetype=row.mime_type or "application/octet-stream",as_attachment=True,download_name=row.original_filename or "saved-work")
    except Exception:current_app.logger.exception("Could not download student saved work");return err("Could not retrieve saved file",502)

@api.get("/student/classwork")
@roles("student")
def student_classwork():return get_classwork()
@api.get("/student/teacher")
@roles("student")
def student_teacher():
    s=student_for_user();classes=student_obj(s,False)["classes"];teacher_codes={c["teacher_id"] for c in classes if c.get("teacher_id")};teachers={t.teacher_id:t for t in Teacher.query.filter(Teacher.teacher_id.in_(teacher_codes or ["__none__"])).all()};out=[];seen=set()
    for c in classes:
        tid=c.get("teacher_id")
        if tid and tid not in seen:
            t=teachers.get(tid)
            if t:out.append({"teacher_id":t.teacher_id,"name":t.name,"photo":t.photo,"subject":c["subject"],"qualification":t.qualification,"phone":t.phone,"email":t.email,"class_name":c["class_name"],"batch":c["batch"]});seen.add(tid)
    return ok(out)

@api.get("/audit-logs")
@roles("admin")
def audits():return ok([{"id":x.id,"action":x.action,"entity_type":x.entity_type,"entity_id":x.entity_id,"description":x.description,"created_at":iso_ist(x.created_at)} for x in AuditLog.query.order_by(AuditLog.created_at.desc()).limit(_bounded_limit(200,1000)).all()])
