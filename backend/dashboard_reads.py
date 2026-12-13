"""Read independent admin-dashboard datasets in a single database round trip."""

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import JSON, String, and_, cast, func, literal, or_, select, true, union_all

from .database import db
from .models import Admin, Class, FeePayment, FeeStructure, ScheduleException, Student, StudentClass, Subject, Teacher, TeacherClass, TokenBlocklist, User


def _rows(kind, position, *columns):
    # Keep independent datasets as separate rows. Joining them all together
    # would multiply the class, enrollment, and payment records.
    return select(literal(kind).label("kind"), position.label("position"),
                  func.json_array(*columns, type_=JSON).label("record"))


def read_admin_dashboard(today, week_start, section, notifications, identity, token_id):
    queries = []
    revoked = select(TokenBlocklist.jti).where(TokenBlocklist.jti == token_id).exists()
    queries.append(_rows("auth", literal(0), User.id, User.username, User.role, User.is_active, Admin.name, revoked)
                   .select_from(User).outerjoin(Admin, Admin.user_id == User.id).where(User.id == identity))
    if section != "fees":
        month = today.replace(day=1)
        collections = select(
            func.coalesce(func.sum(FeePayment.amount), 0).label("amount"),
            func.coalesce(func.sum(FeePayment.discount_amount), 0).label("discount"),
        ).where(FeePayment.fee_month == month).subquery()
        active_students = select(func.count()).select_from(Student).where(Student.status == "active")
        active_teachers = select(func.count()).select_from(Teacher).where(Teacher.status == "active")
        totals = _rows(
            "totals", literal(0), active_students.scalar_subquery(), active_teachers.scalar_subquery(),
            cast(collections.c.amount, String), cast(collections.c.discount, String),
            cast(notifications.c.latest_complaint, String), notifications.c.open_complaints,
            cast(notifications.c.latest_enquiry, String), notifications.c.new_enquiries,
        ).select_from(collections.join(notifications, true()))

        position = func.row_number().over(order_by=(Class.class_name, Class.id))
        classes = _rows("class", position, Class.id, Class.class_name, Class.batch, Class.room, Subject.name).select_from(
            Class
        ).outerjoin(Subject, Subject.id == Class.subject_id).where(Class.status == "active")
        allocations = _rows(
            "allocation", TeacherClass.id, TeacherClass.id, TeacherClass.class_id, TeacherClass.teacher_id,
            TeacherClass.day_of_week, cast(TeacherClass.start_time, String), cast(TeacherClass.end_time, String),
        ).select_from(TeacherClass).join(Class, Class.id == TeacherClass.class_id).where(
            Class.status == "active", TeacherClass.status == "active",
        )
        teachers = _rows("teacher", Teacher.id, Teacher.id, Teacher.teacher_id, Teacher.name, Teacher.status)
        overrides = _rows(
            "override", ScheduleException.id, ScheduleException.id, ScheduleException.class_id,
            ScheduleException.allocation_id, ScheduleException.teacher_id, ScheduleException.kind,
            cast(ScheduleException.week_start, String), cast(ScheduleException.schedule_date, String),
            cast(ScheduleException.target_date, String), cast(ScheduleException.start_time, String),
            cast(ScheduleException.end_time, String),
        ).select_from(ScheduleException).join(Class, Class.id == ScheduleException.class_id).where(
            Class.status == "active",
            or_(ScheduleException.week_start == week_start,
                and_(ScheduleException.kind == "reschedule", ScheduleException.target_date >= today,
                     ScheduleException.target_date < today + timedelta(days=1))),
        )
        cancellations = _rows(
            "cancellation", ScheduleException.id, ScheduleException.class_id, TeacherClass.teacher_id,
            Teacher.id, Teacher.name, cast(TeacherClass.start_time, String), cast(TeacherClass.end_time, String),
        ).select_from(ScheduleException).join(Class, Class.id == ScheduleException.class_id).outerjoin(
            TeacherClass, TeacherClass.id == ScheduleException.allocation_id,
        ).outerjoin(Teacher, Teacher.id == func.coalesce(ScheduleException.teacher_id, TeacherClass.teacher_id)).where(
            Class.status == "active", ScheduleException.kind == "delete", ScheduleException.schedule_date == today,
        )
        recent = select(
            FeePayment.receipt_number, Student.name, Student.student_id, FeePayment.fee_month,
            FeePayment.amount, FeePayment.discount_amount, FeePayment.payment_method, FeePayment.payment_date,
            func.row_number().over(order_by=(FeePayment.payment_date.desc(), FeePayment.id.desc())).label("position"),
        ).select_from(FeePayment).join(Student, Student.id == FeePayment.student_id).order_by(
            FeePayment.payment_date.desc(), FeePayment.id.desc()
        ).limit(6).subquery()
        recent_payments = _rows(
            "recent", recent.c.position, recent.c.receipt_number, recent.c.name, recent.c.student_id,
            cast(recent.c.fee_month, String), cast(recent.c.amount, String), cast(recent.c.discount_amount, String),
            recent.c.payment_method, cast(recent.c.payment_date, String),
        ).select_from(recent)
        queries.extend((totals, classes, allocations, teachers, overrides, cancellations, recent_payments))

    if section != "overview":
        position = func.row_number().over(order_by=(Student.name, Student.id))
        students = _rows("student", position, Student.id, Student.name, Student.student_id).where(
            Student.status == "active"
        )
        enrollments = select(
            StudentClass.id, StudentClass.student_id, StudentClass.class_id, StudentClass.assigned_at,
            StudentClass.status, StudentClass.completed_at, StudentClass.completed_fee_periods, Student.admission_date,
        ).join(Student, Student.id == StudentClass.student_id).where(
            Student.status == "active",
            or_(StudentClass.status == "active", StudentClass.completed_at.is_not(None),
                StudentClass.completed_fee_periods.is_not(None)),
        ).cte("dashboard_enrollments")
        enrollment_rows = _rows(
            "enrollment", enrollments.c.id, enrollments.c.student_id, enrollments.c.class_id,
            cast(enrollments.c.assigned_at, String), enrollments.c.status, cast(enrollments.c.completed_at, String),
            cast(enrollments.c.completed_fee_periods, String), cast(enrollments.c.admission_date, String),
        )
        fee_position = func.row_number().over(order_by=(
            FeeStructure.class_id, FeeStructure.effective_from.desc(), FeeStructure.id.desc(),
        ))
        prices = _rows(
            "price", fee_position, FeeStructure.class_id, cast(FeeStructure.monthly_fee, String),
            cast(FeeStructure.effective_from, String), cast(FeeStructure.effective_to, String),
        ).select_from(FeeStructure).join(Class, Class.id == FeeStructure.class_id).where(
            FeeStructure.class_id.in_(select(enrollments.c.class_id)),
            Class.course_type == "paid", FeeStructure.status == "active",
        )
        payment_position = func.row_number().over(order_by=(
            FeePayment.student_id, FeePayment.payment_date, FeePayment.id,
        ))
        payments = _rows(
            "payment", payment_position, FeePayment.student_id, cast(FeePayment.fee_month, String),
            cast(FeePayment.payment_date, String), cast(FeePayment.amount, String),
            cast(FeePayment.discount_amount, String),
        ).select_from(FeePayment).join(Student, Student.id == FeePayment.student_id).where(
            Student.status == "active"
        )
        queries.extend((students, enrollment_rows, prices, payments))

    rows = union_all(*queries).subquery()
    records = defaultdict(list)
    for kind, record in db.session.execute(select(rows.c.kind, rows.c.record).order_by(rows.c.kind, rows.c.position)):
        records[kind].append(record)
    return records
