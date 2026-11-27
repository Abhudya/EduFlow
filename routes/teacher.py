from flask import redirect, render_template, request, session, url_for

import db as database
from utils import (
    get_teacher_classes,
    get_teacher_id,
    role_required,
    teacher_has_class,
)


def register_teacher_routes(app):
    @app.route("/teacher/dashboard")
    def teacher_dashboard():
        access = role_required("teacher")
        if access:
            return access

        teacher_id = get_teacher_id()
        if teacher_id is None:
            session.clear()
            return redirect(url_for("login"))

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT id, teacher_code, first_name, last_name, email
                FROM teachers
                WHERE id = %s
            """, (teacher_id,))
            teacher = cursor.fetchone()
            if not teacher:
                session.clear()
                return redirect(url_for("login"))

            classes = get_teacher_classes(teacher_id)
            return render_template(
                "teacher_dashboard.html",
                teacher=teacher,
                classes=classes,
                total_classes=len(classes),
                total_students=sum(int(item["student_count"]) for item in classes),
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/teacher/class-marks")
    def teacher_class_marks():
        access = role_required("teacher")
        if access:
            return access

        teacher_id = get_teacher_id()
        course = request.args.get("course", "").strip()
        year = request.args.get("year", "").strip()
        section = request.args.get("section", "").strip()

        try:
            year = int(year)
        except ValueError:
            return "Invalid academic year.", 400

        if not teacher_has_class(teacher_id, course, year, section):
            return "You are not assigned to this class.", 403

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT
                    s.student_id AS student_code,
                    s.first_name,
                    s.last_name,
                    c.course_name,
                    m.exam_name,
                    m.marks_obtained,
                    m.max_marks,
                    m.exam_date,
                    ROUND(
                        100.0 * m.marks_obtained / NULLIF(m.max_marks, 0),
                        2
                    ) AS percentage
                FROM students s
                LEFT JOIN marks m ON m.student_id = s.id
                LEFT JOIN courses c ON c.id = m.course_id
                WHERE s.course = %s
                  AND s.year = %s
                  AND s.section = %s
                ORDER BY s.student_id, m.exam_date DESC
            """, (course, year, section))
            records = cursor.fetchall()

            return render_template(
                "teacher_class_marks.html",
                records=records,
                course=course,
                year=year,
                section=section,
            )
        finally:
            cursor.close()
            conn.close()
