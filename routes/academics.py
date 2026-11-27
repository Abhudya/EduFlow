import math
from datetime import date
import mysql.connector
from flask import flash, redirect, render_template, request, session, url_for

import db as database
from utils import get_teacher_id, role_required, teacher_has_class


def register_academic_routes(app):
    @app.route("/attendance")
    def attendance():
        access = role_required("admin", "teacher")
        if access:
            return access

        selected_course = request.args.get("course", "").strip()
        selected_year = request.args.get("year", "").strip()
        selected_section = request.args.get("section", "").strip()
        attendance_date = request.args.get(
            "attendance_date", date.today().isoformat()
        )

        teacher_id = get_teacher_id()
        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            if teacher_id is not None:
                cursor.execute("""
                    SELECT DISTINCT c.course_code, c.course_name
                    FROM teacher_class_assignments a
                    JOIN courses c ON c.course_code = a.course_code
                    WHERE a.teacher_id = %s
                    ORDER BY c.course_name
                """, (teacher_id,))
            else:
                cursor.execute("""
                    SELECT course_code, course_name
                    FROM courses
                    ORDER BY course_name
                """)

            courses = cursor.fetchall()
            students = []

            if selected_course and selected_year and selected_section:
                try:
                    selected_year_int = int(selected_year)
                    date.fromisoformat(attendance_date)
                except ValueError:
                    return "Invalid academic year or date.", 400

                if teacher_id is not None and not teacher_has_class(
                    teacher_id, selected_course,
                    selected_year_int, selected_section
                ):
                    return "You are not assigned to this class.", 403

                cursor.execute("""
                    SELECT
                        s.id, s.student_id, s.first_name, s.last_name,
                        a.status
                    FROM students s
                    LEFT JOIN attendance a
                        ON a.student_id = s.id
                        AND a.attendance_date = %s
                    WHERE s.course = %s
                      AND s.year = %s
                      AND s.section = %s
                    ORDER BY s.student_id
                """, (
                    attendance_date, selected_course,
                    selected_year_int, selected_section
                ))
                students = cursor.fetchall()

            return render_template(
                "attendance.html",
                courses=courses,
                students=students,
                selected_course=selected_course,
                selected_year=selected_year,
                selected_section=selected_section,
                attendance_date=attendance_date,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/attendance/mark", methods=["POST"])
    def mark_attendance():
        access = role_required("admin", "teacher")
        if access:
            return access

        course = request.form.get("course", "").strip()
        year = request.form.get("year", "").strip()
        section = request.form.get("section", "").strip()
        attendance_date = request.form.get("attendance_date", "").strip()

        if not all([course, year, section, attendance_date]):
            return "Missing attendance information.", 400

        try:
            year = int(year)
            date.fromisoformat(attendance_date)
        except ValueError:
            return "Invalid academic year or date.", 400

        if year < 1 or year > 4 or section not in ["A", "B", "C", "D"]:
            return "Invalid academic year or section.", 400

        teacher_id = get_teacher_id()
        if teacher_id is not None and not teacher_has_class(
            teacher_id, course, year, section
        ):
            return "You are not assigned to this class.", 403

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT id
                FROM students
                WHERE course = %s AND year = %s AND section = %s
            """, (course, year, section))
            student_ids = [row["id"] for row in cursor.fetchall()]

            if not student_ids:
                return "No students found in this class.", 400

            for student_id in student_ids:
                status = request.form.get(f"status_{student_id}")
                if status not in ["Present", "Absent", "Late"]:
                    return f"Invalid status for student {student_id}.", 400

                cursor.execute("""
                    INSERT INTO attendance
                        (student_id, attendance_date, status)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE status = %s
                """, (student_id, attendance_date, status, status))

            conn.commit()
            return redirect(url_for(
                "attendance",
                course=course,
                year=year,
                section=section,
                attendance_date=attendance_date,
            ))
        except Exception:
            conn.rollback()
            app.logger.exception("Attendance save failed")
            raise
        finally:
            cursor.close()
            conn.close()

    @app.route("/marks")
    def marks():
        access = role_required("admin", "teacher")
        if access:
            return access

        page = request.args.get("page", 1, type=int) or 1
        page = max(page, 1)
        per_page = 25

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT COUNT(*) AS total FROM marks")
            total_marks = cursor.fetchone()["total"]
            total_pages = max(1, math.ceil(total_marks / per_page))
            page = min(page, total_pages)
            offset = (page - 1) * per_page

            cursor.execute("""
                SELECT
                    m.id,
                    s.student_id AS student_code,
                    s.first_name,
                    s.last_name,
                    c.course_code,
                    c.course_name,
                    m.exam_name,
                    m.marks_obtained,
                    m.max_marks,
                    m.exam_date,
                    ROUND(
                        m.marks_obtained * 100.0 / m.max_marks, 2
                    ) AS percentage
                FROM marks m
                JOIN students s ON s.id = m.student_id
                JOIN courses c ON c.id = m.course_id
                ORDER BY m.exam_date DESC, m.id DESC
                LIMIT %s OFFSET %s
            """, (per_page, offset))
            marks_list = cursor.fetchall()

            return render_template(
                "marks.html",
                marks=marks_list,
                page=page,
                total_pages=total_pages,
                total_marks=total_marks,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/marks/add", methods=["GET", "POST"])
    def add_marks():
        access = role_required("admin", "teacher")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT id, student_id, first_name, last_name,
                       course, year, section
                FROM students
                ORDER BY first_name, last_name
            """)
            students = cursor.fetchall()

            cursor.execute("""
                SELECT id, course_code, course_name
                FROM courses
                ORDER BY course_name
            """)
            courses = cursor.fetchall()

            if request.method == "GET":
                return render_template(
                    "marks_form.html",
                    students=students,
                    courses=courses,
                    record=None,
                )

            student_id = request.form.get("student_id", "").strip()
            course_id = request.form.get("course_id", "").strip()
            exam_name = request.form.get("exam_name", "").strip()
            obtained = request.form.get("marks_obtained", "").strip()
            maximum = request.form.get("max_marks", "100").strip()
            exam_date = request.form.get("exam_date", "").strip() or None

            if not all([student_id, course_id, exam_name, obtained, maximum]):
                return render_template(
                    "marks_form.html",
                    students=students,
                    courses=courses,
                    record=None,
                    error="Please fill in all required fields.",
                ), 400

            try:
                student_id = int(student_id)
                course_id = int(course_id)
                obtained = float(obtained)
                maximum = float(maximum)

                if maximum <= 0 or obtained < 0 or obtained > maximum:
                    raise ValueError

                if exam_date:
                    date.fromisoformat(exam_date)
            except (ValueError, TypeError):
                return render_template(
                    "marks_form.html",
                    students=students,
                    courses=courses,
                    record=None,
                    error="Enter valid marks, maximum marks, and exam date.",
                ), 400

            cursor.execute("""
                SELECT id, course, year, section
                FROM students
                WHERE id = %s
            """, (student_id,))
            selected_student = cursor.fetchone()
            if not selected_student:
                return "Student not found.", 404

            cursor.execute("""
                SELECT id, course_code, course_name
                FROM courses
                WHERE id = %s
            """, (course_id,))
            selected_course = cursor.fetchone()
            if not selected_course:
                return "Course not found.", 404

            if selected_student["course"] != selected_course["course_code"]:
                return "The selected course does not match this student.", 400

            if session.get("role") == "teacher":
                teacher_id = get_teacher_id()
                if teacher_id is None:
                    session.clear()
                    return redirect(url_for("login"))

                if not teacher_has_class(
                    teacher_id,
                    selected_student["course"],
                    selected_student["year"],
                    selected_student["section"],
                ):
                    return "You are not assigned to this class.", 403

            cursor.execute("""
                INSERT INTO marks (
                    student_id,
                    course_id,
                    exam_name,
                    marks_obtained,
                    max_marks,
                    exam_date
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    marks_obtained = VALUES(marks_obtained),
                    max_marks = VALUES(max_marks),
                    exam_date = VALUES(exam_date)
            """, (
                student_id,
                course_id,
                exam_name,
                obtained,
                maximum,
                exam_date,
            ))

            conn.commit()
            flash("Marks saved successfully.", "success")
            return redirect(url_for("marks"))
        except mysql.connector.Error:
            conn.rollback()
            app.logger.exception("Marks save failed")
            return "Unable to save marks. Check the application log.", 500
        finally:
            cursor.close()
            conn.close()

    @app.route("/marks/delete/<int:id>", methods=["POST"])
    def delete_marks(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM marks WHERE id = %s", (id,))
            conn.commit()
            return redirect(url_for("marks"))
        except mysql.connector.Error:
            conn.rollback()
            app.logger.exception("Marks deletion failed")
            return "Unable to delete marks.", 500
        finally:
            cursor.close()
            conn.close()
