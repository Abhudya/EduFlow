import os
import secrets
import string
from cryptography.fernet import Fernet
from flask import abort, redirect, render_template, session, url_for

import db as database


def _get_fernet():
    """Return a Fernet instance configured from EDUFLOW_ENCRYPTION_KEY."""
    encryption_key = os.environ.get("EDUFLOW_ENCRYPTION_KEY")
    if not encryption_key:
        raise RuntimeError("EDUFLOW_ENCRYPTION_KEY is not configured")
    return Fernet(encryption_key.encode())


def generate_student_password(_student_id=None):
    """Generate a random initial alphanumeric password."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(10))


def encrypt_student_password(password):
    return _get_fernet().encrypt(password.encode()).decode()


def decrypt_student_password(encrypted_password):
    return _get_fernet().decrypt(encrypted_password.encode()).decode()


def csv_cell(value):
    """Neutralize spreadsheet formula prefixes in exported CSV cells."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def check_section_capacity(joining_year, course, section):
    conn = database.get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT COUNT(*)
            FROM students
            WHERE joining_year = %s
              AND course = %s
              AND section = %s
        """, (joining_year, course, section))
        count = cursor.fetchone()[0]
        return count < 60
    finally:
        cursor.close()
        conn.close()


def generate_student_id(joining_year, course, section):
    course_code = "".join(word[0:3] for word in course.upper().split())
    conn = database.get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT COUNT(*)
            FROM students
            WHERE joining_year = %s
              AND course = %s
        """, (joining_year, course))
        next_number = cursor.fetchone()[0] + 1
        return f"{joining_year}{course_code}{next_number:03d}"
    finally:
        cursor.close()
        conn.close()


def calculate_grade(percentage):
    if percentage >= 90:
        return "O", "Pass"
    if percentage >= 80:
        return "A+", "Pass"
    if percentage >= 70:
        return "A", "Pass"
    if percentage >= 60:
        return "B+", "Pass"
    if percentage >= 50:
        return "B", "Pass"
    if percentage >= 40:
        return "C", "Pass"
    return "F", "Fail"


def prepare_results(marks_records):
    results = []
    for record in marks_records:
        maximum = float(record["max_marks"])
        obtained = float(record["marks_obtained"])
        percentage = obtained / maximum * 100 if maximum > 0 else 0
        grade, status = calculate_grade(percentage)
        results.append({
            **record,
            "percentage": round(percentage, 2),
            "grade": grade,
            "status": status,
        })
    return results


def login_required():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    return None


def role_required(*roles):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if session.get("role") not in roles:
        abort(403)
    return None


def get_teacher_id():
    """Return the logged-in teacher's database ID."""
    if session.get("role") != "teacher":
        return None
    teacher_id = session.get("teacher_id")
    return int(teacher_id) if teacher_id is not None else None


def teacher_has_class(teacher_id, course_code, academic_year, section):
    """Check whether a teacher is assigned to this class."""
    conn = database.get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT id
            FROM teacher_class_assignments
            WHERE teacher_id = %s
              AND course_code = %s
              AND academic_year = %s
              AND section = %s
        """, (teacher_id, course_code, academic_year, section))
        return cursor.fetchone() is not None
    finally:
        cursor.close()
        conn.close()


def get_teacher_classes(teacher_id):
    """Return only classes assigned to this teacher."""
    conn = database.get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                a.id AS assignment_id,
                a.course_code,
                c.course_name,
                a.academic_year,
                a.section,
                COUNT(s.id) AS student_count
            FROM teacher_class_assignments a
            JOIN courses c
                ON c.course_code = a.course_code
            LEFT JOIN students s
                ON s.course = a.course_code
                AND s.year = a.academic_year
                AND s.section = a.section
            WHERE a.teacher_id = %s
            GROUP BY
                a.id, a.course_code, c.course_name,
                a.academic_year, a.section
            ORDER BY c.course_name, a.academic_year, a.section
        """, (teacher_id,))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def get_courses():
    conn = database.get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT id, course_code, course_name
            FROM courses
            ORDER BY course_name
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def show_student_results(student_db_id):
    conn = database.get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT id, student_id, first_name, last_name,
                   course, year, section
            FROM students
            WHERE id = %s
        """, (student_db_id,))
        student = cursor.fetchone()
        if not student:
            return "Student not found.", 404

        cursor.execute("""
            SELECT
                m.id,
                m.exam_name,
                m.marks_obtained,
                m.max_marks,
                m.exam_date,
                c.course_code,
                c.course_name
            FROM marks AS m
            JOIN courses AS c
                ON c.id = m.course_id
            WHERE m.student_id = %s
            ORDER BY c.course_name, m.exam_date, m.exam_name
        """, (student_db_id,))
        marks_records = cursor.fetchall()

        results = prepare_results(marks_records)
        total_obtained = sum(float(r["marks_obtained"]) for r in marks_records)
        total_maximum = sum(float(r["max_marks"]) for r in marks_records)
        overall_percentage = (
            round(total_obtained / total_maximum * 100, 2)
            if total_maximum > 0 else 0
        )
        overall_grade, overall_status = calculate_grade(overall_percentage)

        return render_template(
            "results.html",
            student=student,
            results=results,
            total_obtained=round(total_obtained, 2),
            total_maximum=round(total_maximum, 2),
            overall_percentage=overall_percentage,
            overall_grade=overall_grade,
            overall_status=overall_status,
        )
    finally:
        cursor.close()
        conn.close()
