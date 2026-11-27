from datetime import datetime
from flask import redirect, render_template, request, session, url_for

import db as database
from utils import role_required, show_student_results


def register_student_routes(app):
    @app.route("/student/attendance")
    def student_attendance():
        access = role_required("student")
        if access:
            return access

        student_db_id = session.get("student_id")
        if not student_db_id:
            return redirect(url_for("login"))

        selected_month = request.args.get("month", "").strip()
        if selected_month:
            try:
                datetime.strptime(selected_month, "%Y-%m")
            except ValueError:
                selected_month = ""

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT
                    COUNT(*) AS total_classes,
                    COALESCE(SUM(status = 'Present'), 0) AS present,
                    COALESCE(SUM(status = 'Absent'), 0) AS absent,
                    COALESCE(SUM(status = 'Late'), 0) AS late
                FROM attendance
                WHERE student_id = %s
            """, (student_db_id,))
            summary = cursor.fetchone()
            total = summary["total_classes"]
            summary["percentage"] = (
                round(summary["present"] * 100 / total, 2) if total else 0
            )

            cursor.execute("""
                SELECT attendance_date, status
                FROM attendance
                WHERE student_id = %s
                  AND (%s = ''
                       OR DATE_FORMAT(attendance_date, '%Y-%m') = %s)
                ORDER BY attendance_date DESC
            """, (student_db_id, selected_month, selected_month))
            records = cursor.fetchall()

            return render_template(
                "student_attendance.html",
                summary=summary,
                records=records,
                selected_month=selected_month,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/student/profile")
    def student_profile():
        access = role_required("student")
        if access:
            return access

        student_db_id = session.get("student_id")
        if not student_db_id:
            return redirect(url_for("login"))

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT
                    id, student_id, joining_year,
                    first_name, last_name, email, phone,
                    course, year, section, gender,
                    date_of_birth, address, created_at
                FROM students
                WHERE id = %s
            """, (student_db_id,))
            student = cursor.fetchone()
            if not student:
                return "Student profile not found", 404

            cursor.execute("""
                SELECT
                    COUNT(*) AS total_classes,
                    COALESCE(SUM(status = 'Present'), 0) AS present,
                    COALESCE(SUM(status = 'Absent'), 0) AS absent,
                    COALESCE(SUM(status = 'Late'), 0) AS late
                FROM attendance
                WHERE student_id = %s
            """, (student_db_id,))
            attendance = cursor.fetchone()
            total_classes = attendance["total_classes"]
            attendance_percentage = (
                round(attendance["present"] * 100 / total_classes, 2)
                if total_classes else 0
            )

            cursor.execute("""
                SELECT
                    COUNT(*) AS exams_taken,
                    COALESCE(SUM(marks_obtained), 0) AS total_obtained,
                    COALESCE(SUM(max_marks), 0) AS total_maximum
                FROM marks
                WHERE student_id = %s
            """, (student_db_id,))
            marks_summary = cursor.fetchone()
            marks_percentage = (
                round(
                    float(marks_summary["total_obtained"]) * 100
                    / float(marks_summary["total_maximum"]),
                    2,
                )
                if marks_summary["total_maximum"] else 0
            )

            return render_template(
                "student_profile.html",
                student=student,
                attendance=attendance,
                attendance_percentage=attendance_percentage,
                marks_summary=marks_summary,
                marks_percentage=marks_percentage,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/student/courses")
    def student_courses_page():
        access = role_required("student")
        if access:
            return access

        student_db_id = session.get("student_id")
        if not student_db_id:
            return redirect(url_for("login"))

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT
                    c.id,
                    c.course_code,
                    c.course_name,
                    c.department,
                    c.duration
                FROM student_courses sc
                JOIN courses c ON c.id = sc.course_id
                WHERE sc.student_id = %s
                ORDER BY c.course_name
            """, (student_db_id,))
            courses = cursor.fetchall()
            return render_template("student_courses.html", courses=courses)
        finally:
            cursor.close()
            conn.close()

    @app.route("/results")
    def student_results():
        access = role_required("student")
        if access:
            return access

        student_db_id = session.get("student_id")
        if not student_db_id:
            session.clear()
            return redirect(url_for("login"))

        return show_student_results(student_db_id)
