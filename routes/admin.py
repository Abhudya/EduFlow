import csv
import io
import math
import mysql.connector
from flask import Response, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

import db as database
from utils import (
    check_section_capacity,
    csv_cell,
    encrypt_student_password,
    generate_student_id,
    generate_student_password,
    get_courses,
    role_required,
    show_student_results,
)


def register_admin_routes(app):
    @app.route("/dashboard.html")
    @app.route("/dashboard")
    def dashboard():
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT COUNT(*) AS total FROM students")
            student_count = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM courses")
            course_count = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM attendance")
            attendance_count = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM marks")
            marks_count = cursor.fetchone()["total"]

            cursor.execute("""
                SELECT id, student_id, first_name, last_name, course, year
                FROM students
                ORDER BY id DESC
                LIMIT 5
            """)
            recent_students = cursor.fetchall()
        finally:
            cursor.close()
            conn.close()

        return render_template(
            "dashboard.html",
            student_count=student_count,
            course_count=course_count,
            attendance_count=attendance_count,
            marks_count=marks_count,
            recent_students=recent_students,
        )

    @app.route("/students")
    def students():
        access = role_required("admin", "teacher")
        if access:
            return access

        search = request.args.get("search", "").strip()
        course = request.args.get("course", "").strip()
        year = request.args.get("year", "").strip()
        section = request.args.get("section", "").strip()
        page = request.args.get("page", 1, type=int) or 1
        page = max(page, 1)
        per_page = 20

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            where_clause = """
                WHERE (
                    student_id LIKE %s
                    OR first_name LIKE %s
                    OR last_name LIKE %s
                    OR email LIKE %s
                )
            """
            params = [
                f"%{search}%",
                f"%{search}%",
                f"%{search}%",
                f"%{search}%",
            ]

            if course:
                where_clause += " AND course = %s"
                params.append(course)
            if year:
                where_clause += " AND year = %s"
                params.append(year)
            if section:
                where_clause += " AND section = %s"
                params.append(section)

            cursor.execute(
                f"SELECT COUNT(*) AS total FROM students {where_clause}",
                tuple(params),
            )
            total_students = cursor.fetchone()["total"]
            total_pages = max(1, math.ceil(total_students / per_page))
            page = min(page, total_pages)
            offset = (page - 1) * per_page

            query = (
                f"SELECT * FROM students {where_clause} "
                "ORDER BY id DESC LIMIT %s OFFSET %s"
            )
            cursor.execute(query, tuple(params + [per_page, offset]))
            student_list = cursor.fetchall()

            cursor.execute("""
                SELECT course_code, course_name
                FROM courses
                ORDER BY course_name
            """)
            courses = cursor.fetchall()

            return render_template(
                "students.html",
                students=student_list,
                courses=courses,
                search=search,
                selected_course=course,
                selected_year=year,
                selected_section=section,
                page=page,
                total_pages=total_pages,
                total_students=total_students,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/students/export")
    def export_students_csv():
        access = role_required("admin")
        if access:
            return access

        search = request.args.get("search", "").strip()
        course = request.args.get("course", "").strip()
        year = request.args.get("year", "").strip()
        section = request.args.get("section", "").strip()

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            query = """
                SELECT student_id, first_name, last_name, email, phone,
                       course, year, section, joining_year, gender
                FROM students
                WHERE (
                    student_id LIKE %s
                    OR first_name LIKE %s
                    OR last_name LIKE %s
                    OR email LIKE %s
                )
            """
            params = [f"%{search}%", f"%{search}%", f"%{search}%", f"%{search}%"]
            if course:
                query += " AND course = %s"
                params.append(course)
            if year:
                query += " AND year = %s"
                params.append(year)
            if section:
                query += " AND section = %s"
                params.append(section)
            query += " ORDER BY id DESC"

            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()

            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow([
                "Student ID", "First Name", "Last Name", "Email", "Phone",
                "Course", "Year", "Section", "Joining Year", "Gender",
            ])
            for row in rows:
                writer.writerow([
                    csv_cell(row["student_id"]),
                    csv_cell(row["first_name"]),
                    csv_cell(row["last_name"]),
                    csv_cell(row["email"]),
                    csv_cell(row["phone"]),
                    csv_cell(row["course"]),
                    csv_cell(row["year"]),
                    csv_cell(row["section"]),
                    csv_cell(row["joining_year"]),
                    csv_cell(row["gender"]),
                ])

            return Response(
                output.getvalue(),
                mimetype="text/csv; charset=utf-8",
                headers={"Content-Disposition": "attachment; filename=students.csv"},
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/students/add", methods=["GET", "POST"])
    def add_student():
        access = role_required("admin")
        if access:
            return access

        if request.method == "GET":
            return render_template("add_student.html", courses=get_courses())

        data = request.form
        joining_year = data.get("joining_year", "").strip()
        first_name = data.get("first_name", "").strip()
        last_name = data.get("last_name", "").strip()
        email = data.get("email", "").strip()
        phone = data.get("phone", "").strip()
        course = data.get("course", "").strip()
        year = data.get("year", "").strip()
        section = data.get("section", "").strip()
        gender = data.get("gender", "").strip()
        date_of_birth = data.get("date_of_birth") or None
        address = data.get("address", "").strip()

        conn = None
        cursor = None

        try:
            if not all([
                joining_year, first_name, last_name, email,
                phone, course, year, section, gender,
            ]):
                return render_template(
                    "add_student.html",
                    courses=get_courses(),
                    error="Please fill in all required fields.",
                )

            joining_year = int(joining_year)
            year = int(year)

            if year < 1 or year > 4:
                return render_template(
                    "add_student.html",
                    courses=get_courses(),
                    error="Academic year must be between 1 and 4.",
                )

            if not check_section_capacity(joining_year, course, section):
                return render_template(
                    "add_student.html",
                    courses=get_courses(),
                    error="This section already has 60 students.",
                )

            student_id = generate_student_id(joining_year, course, section)
            conn = database.get_db()
            cursor = conn.cursor()

            cursor.execute("""
                INSERT INTO students (
                    student_id, joining_year,
                    first_name, last_name, email, phone,
                    course, year, section, gender,
                    date_of_birth, address
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
            """, (
                student_id, joining_year,
                first_name, last_name, email, phone,
                course, year, section, gender,
                date_of_birth, address,
            ))
            student_db_id = cursor.lastrowid

            student_username = student_id
            student_password = generate_student_password(student_id)
            password_hash = generate_password_hash(student_password)
            password_encrypted = encrypt_student_password(student_password)

            cursor.execute("""
                INSERT INTO users (
                    username,
                    password_hash,
                    password_encrypted,
                    role,
                    student_id
                )
                VALUES (%s, %s, %s, 'student', %s)
            """, (
                student_username,
                password_hash,
                password_encrypted,
                student_db_id,
            ))

            conn.commit()
            return render_template(
                "add_student.html",
                courses=get_courses(),
                success="Student created successfully!",
                generated_student_id=student_id,
                generated_username=student_username,
                generated_password=student_password,
            )
        except (ValueError, mysql.connector.Error) as e:
            if conn:
                conn.rollback()
            app.logger.exception("Student creation failed")
            return render_template(
                "add_student.html",
                courses=get_courses(),
                error=f"Student could not be created: {str(e)}",
            ), 400
        except Exception:
            if conn:
                conn.rollback()
            app.logger.exception("Unexpected student creation error")
            return render_template(
                "add_student.html",
                courses=get_courses(),
                error="Student creation failed. Check the Flask terminal.",
            ), 500
        finally:
            if cursor:
                cursor.close()
            if conn and conn.is_connected():
                conn.close()

    @app.route("/students/edit/<int:id>", methods=["GET", "POST"])
    def edit_student(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT course_code, course_name
                FROM courses
                ORDER BY course_name
            """)
            courses = cursor.fetchall()

            cursor.execute("SELECT * FROM students WHERE id = %s", (id,))
            student = cursor.fetchone()
            if not student:
                return "Student not found", 404

            if request.method == "GET":
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                )

            first_name = request.form.get("first_name", "").strip()
            last_name = request.form.get("last_name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            joining_year = request.form.get("joining_year", "").strip()
            course = request.form.get("course", "").strip()
            year = request.form.get("year", "").strip()
            section = request.form.get("section", "").strip()
            gender = request.form.get("gender", "").strip() or None
            date_of_birth = request.form.get("date_of_birth", "").strip() or None
            address = request.form.get("address", "").strip() or None

            if not all([
                first_name, last_name, email,
                joining_year, course, year, section,
            ]):
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="Please fill in all required fields.",
                )

            try:
                joining_year = int(joining_year)
                year = int(year)
            except ValueError:
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="Joining year and academic year must be valid numbers.",
                )

            if year < 1 or year > 4:
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="Academic year must be between 1 and 4.",
                )

            if section not in ["A", "B", "C", "D"]:
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="Please select a valid section.",
                )

            cursor.execute(
                "SELECT course_code FROM courses WHERE course_code = %s",
                (course,),
            )
            if not cursor.fetchone():
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="Please select a valid course.",
                )

            cursor.execute(
                "SELECT id FROM students WHERE email = %s AND id != %s",
                (email, id),
            )
            if cursor.fetchone():
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="This email address is already registered.",
                )

            cursor.execute("""
                SELECT COUNT(*) AS total
                FROM students
                WHERE joining_year = %s
                  AND course = %s
                  AND section = %s
                  AND id != %s
            """, (joining_year, course, section, id))
            section_count = cursor.fetchone()["total"]

            if section_count >= 60:
                return render_template(
                    "edit_student.html",
                    student=student,
                    courses=courses,
                    error="This section already has 60 students.",
                )

            cursor.execute("""
                UPDATE students
                SET first_name = %s,
                    last_name = %s,
                    email = %s,
                    phone = %s,
                    joining_year = %s,
                    course = %s,
                    year = %s,
                    section = %s,
                    gender = %s,
                    date_of_birth = %s,
                    address = %s
                WHERE id = %s
            """, (
                first_name, last_name, email, phone or None,
                joining_year, course, year, section,
                gender, date_of_birth, address, id,
            ))
            conn.commit()
            return redirect(url_for("students"))
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    @app.route("/students/delete/<int:id>", methods=["POST"])
    def delete_student(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM students WHERE id = %s", (id,))
            conn.commit()
            return redirect(url_for("students"))
        finally:
            cursor.close()
            conn.close()

    @app.route("/students/<int:student_id>/assign-course", methods=["GET", "POST"])
    def assign_course(student_id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT id, student_id, first_name, last_name, course
                FROM students
                WHERE id = %s
            """, (student_id,))
            student = cursor.fetchone()
            if not student:
                return "Student not found", 404

            cursor.execute("""
                SELECT id, course_code, course_name
                FROM courses
                ORDER BY course_name
            """)
            courses = cursor.fetchall()

            if request.method == "POST":
                course_id = request.form.get("course_id", "").strip()
                if not course_id.isdigit():
                    return render_template(
                        "assign_course.html",
                        student=student,
                        courses=courses,
                        error="Please select a valid course.",
                    )

                cursor.execute(
                    "SELECT id FROM courses WHERE id = %s",
                    (int(course_id),),
                )
                if not cursor.fetchone():
                    return render_template(
                        "assign_course.html",
                        student=student,
                        courses=courses,
                        error="Selected course does not exist.",
                    )

                cursor.execute("""
                    INSERT INTO student_courses (student_id, course_id)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE
                        course_id = VALUES(course_id)
                """, (student_id, int(course_id)))
                conn.commit()
                return redirect(url_for("assign_course", student_id=student_id))

            return render_template(
                "assign_course.html",
                student=student,
                courses=courses,
            )
        except mysql.connector.Error:
            conn.rollback()
            app.logger.exception("Course assignment failed")
            return "Unable to assign course. Check the application log.", 500
        finally:
            cursor.close()
            conn.close()

    @app.route(
        "/students/<int:student_id>/remove-course/<int:course_id>",
        methods=["POST"],
    )
    def remove_student_course(student_id, course_id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                DELETE FROM student_courses
                WHERE student_id = %s AND course_id = %s
            """, (student_id, course_id))
            conn.commit()
            return redirect(url_for("student_profile", id=student_id))
        except mysql.connector.Error:
            conn.rollback()
            app.logger.exception("Course removal failed")
            return "Unable to remove course.", 500
        finally:
            cursor.close()
            conn.close()

    @app.route("/courses")
    def courses():
        access = role_required("admin", "teacher")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM courses ORDER BY id DESC")
            courses_list = cursor.fetchall()
            return render_template("courses.html", courses=courses_list)
        finally:
            cursor.close()
            conn.close()

    @app.route("/courses/add", methods=["GET", "POST"])
    def add_course():
        access = role_required("admin")
        if access:
            return access

        if request.method == "POST":
            course_code = request.form["course_code"].strip()
            course_name = request.form["course_name"].strip()
            department = request.form.get("department", "").strip()
            duration = request.form.get("duration", "").strip()

            if not course_code or not course_name:
                return render_template(
                    "add_course.html",
                    error="Course code and course name are required.",
                )

            conn = database.get_db()
            cursor = conn.cursor()
            try:
                cursor.execute("""
                    INSERT INTO courses
                    (course_code, course_name, department, duration)
                    VALUES (%s, %s, %s, %s)
                """, (course_code, course_name, department, duration))
                conn.commit()
            except mysql.connector.IntegrityError:
                conn.rollback()
                return render_template(
                    "add_course.html",
                    error="This course code already exists.",
                )
            finally:
                cursor.close()
                conn.close()

            return redirect(url_for("courses"))

        return render_template("add_course.html")

    @app.route("/courses/edit/<int:id>", methods=["GET", "POST"])
    def edit_course(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            if request.method == "POST":
                course_code = request.form["course_code"].strip()
                course_name = request.form["course_name"].strip()
                department = request.form.get("department", "").strip()
                duration = request.form.get("duration", "").strip()

                if not course_code or not course_name:
                    cursor.execute("SELECT * FROM courses WHERE id = %s", (id,))
                    course = cursor.fetchone()
                    if course is None:
                        return "Course not found", 404
                    return render_template(
                        "edit_course.html",
                        course=course,
                        error="Course code and course name are required.",
                    )

                try:
                    cursor.execute("""
                        UPDATE courses
                        SET course_code = %s,
                            course_name = %s,
                            department = %s,
                            duration = %s
                        WHERE id = %s
                    """, (course_code, course_name, department, duration, id))

                    if cursor.rowcount == 0:
                        cursor.execute("SELECT id FROM courses WHERE id = %s", (id,))
                        if cursor.fetchone() is None:
                            return "Course not found", 404

                    conn.commit()
                except mysql.connector.IntegrityError:
                    conn.rollback()
                    cursor.execute("SELECT * FROM courses WHERE id = %s", (id,))
                    course = cursor.fetchone()
                    return render_template(
                        "edit_course.html",
                        course=course,
                        error="That course code is already in use.",
                    )

                return redirect(url_for("courses"))

            cursor.execute("SELECT * FROM courses WHERE id = %s", (id,))
            course = cursor.fetchone()
            if course is None:
                return "Course not found", 404
            return render_template("edit_course.html", course=course)
        finally:
            cursor.close()
            conn.close()

    @app.route("/courses/delete/<int:id>", methods=["POST"])
    def delete_course(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM courses WHERE id = %s", (id,))
            conn.commit()
            return redirect(url_for("courses"))
        finally:
            cursor.close()
            conn.close()

    @app.route("/reports")
    def reports():
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT COUNT(*) AS total FROM students")
            total_students = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM courses")
            total_courses = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM attendance")
            total_attendance_records = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM marks")
            total_marks_records = cursor.fetchone()["total"]

            cursor.execute("""
                SELECT
                    s.id,
                    s.student_id,
                    s.first_name,
                    s.last_name,
                    s.course,
                    s.year,
                    s.section,
                    COUNT(a.id) AS total_days,
                    COALESCE(SUM(a.status = 'Present'), 0) AS present_days,
                    COALESCE(SUM(a.status = 'Absent'), 0) AS absent_days,
                    COALESCE(SUM(a.status = 'Late'), 0) AS late_days,
                    CASE
                        WHEN COUNT(a.id) = 0 THEN 0
                        ELSE ROUND(
                            100.0 * SUM(a.status = 'Present') / COUNT(a.id),
                            2
                        )
                    END AS attendance_percentage
                FROM students s
                LEFT JOIN attendance a ON a.student_id = s.id
                GROUP BY
                    s.id, s.student_id, s.first_name, s.last_name,
                    s.course, s.year, s.section
                ORDER BY s.student_id
            """)
            student_reports = cursor.fetchall()

            cursor.execute("""
                SELECT
                    s.id,
                    ROUND(
                        100.0 * SUM(m.marks_obtained) /
                        NULLIF(SUM(m.max_marks), 0),
                        2
                    ) AS average_percentage,
                    COUNT(m.id) AS exam_count
                FROM students s
                LEFT JOIN marks m ON m.student_id = s.id
                GROUP BY s.id
            """)
            marks_by_student = {row["id"]: row for row in cursor.fetchall()}

            for student in student_reports:
                result = marks_by_student.get(student["id"], {})
                student["average_percentage"] = (
                    result.get("average_percentage") or 0
                )
                student["exam_count"] = result.get("exam_count") or 0

            return render_template(
                "reports.html",
                total_students=total_students,
                total_courses=total_courses,
                total_attendance_records=total_attendance_records,
                total_marks_records=total_marks_records,
                student_reports=student_reports,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/reports/export")
    def export_reports_csv():
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    s.id,
                    s.student_id,
                    s.first_name,
                    s.last_name,
                    s.course,
                    s.year,
                    s.section,
                    CASE
                        WHEN COUNT(a.id) = 0 THEN 0
                        ELSE ROUND(100.0 * SUM(a.status = 'Present') / COUNT(a.id), 2)
                    END AS attendance_percentage
                FROM students s
                LEFT JOIN attendance a ON a.student_id = s.id
                GROUP BY s.id, s.student_id, s.first_name, s.last_name, s.course, s.year, s.section
                ORDER BY s.student_id
            """)
            student_reports = cursor.fetchall()

            cursor.execute("""
                SELECT
                    s.id,
                    ROUND(100.0 * SUM(m.marks_obtained) / NULLIF(SUM(m.max_marks), 0), 2) AS average_percentage,
                    COUNT(m.id) AS exam_count
                FROM students s
                LEFT JOIN marks m ON m.student_id = s.id
                GROUP BY s.id
            """)
            marks_by_student = {row["id"]: row for row in cursor.fetchall()}

            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow([
                "Student ID", "Name", "Course", "Year", "Section",
                "Attendance %", "Average Marks %", "Exams",
            ])
            for s in student_reports:
                m = marks_by_student.get(s["id"], {})
                writer.writerow([
                    csv_cell(s["student_id"]),
                    csv_cell(f"{s['first_name']} {s['last_name']}"),
                    csv_cell(s["course"]),
                    csv_cell(s["year"]),
                    csv_cell(s["section"]),
                    csv_cell(s["attendance_percentage"]),
                    csv_cell(m.get("average_percentage") or 0),
                    csv_cell(m.get("exam_count") or 0),
                ])

            return Response(
                output.getvalue(),
                mimetype="text/csv; charset=utf-8",
                headers={"Content-Disposition": "attachment; filename=reports.csv"},
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/reports/student/<int:id>")
    def student_report(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute("SELECT * FROM students WHERE id = %s", (id,))
            student = cursor.fetchone()
            if not student:
                return "Student not found.", 404

            cursor.execute("""
                SELECT attendance_date, status
                FROM attendance
                WHERE student_id = %s
                ORDER BY attendance_date DESC
            """, (id,))
            attendance_records = cursor.fetchall()

            cursor.execute("""
                SELECT
                    c.course_code,
                    c.course_name,
                    m.exam_name,
                    m.marks_obtained,
                    m.max_marks,
                    m.exam_date,
                    ROUND(
                        100.0 * m.marks_obtained /
                        NULLIF(m.max_marks, 0),
                        2
                    ) AS percentage
                FROM marks m
                JOIN courses c ON c.id = m.course_id
                WHERE m.student_id = %s
                ORDER BY m.exam_date DESC, m.exam_name
            """, (id,))
            marks_records = cursor.fetchall()

            total_days = len(attendance_records)
            present_days = sum(1 for row in attendance_records if row["status"] == "Present")
            absent_days = sum(1 for row in attendance_records if row["status"] == "Absent")
            late_days = sum(1 for row in attendance_records if row["status"] == "Late")

            attendance_percentage = (
                round(present_days * 100 / total_days, 2) if total_days else 0
            )
            total_obtained = sum(float(row["marks_obtained"]) for row in marks_records)
            total_maximum = sum(float(row["max_marks"]) for row in marks_records)
            average_percentage = (
                round(total_obtained * 100 / total_maximum, 2) if total_maximum else 0
            )

            return render_template(
                "student_report.html",
                student=student,
                attendance_records=attendance_records,
                marks_records=marks_records,
                total_days=total_days,
                present_days=present_days,
                absent_days=absent_days,
                late_days=late_days,
                attendance_percentage=attendance_percentage,
                average_percentage=average_percentage,
            )
        finally:
            cursor.close()
            conn.close()

    @app.route("/results/student/<int:student_db_id>")
    def admin_student_results(student_db_id):
        access = role_required("admin")
        if access:
            return access
        return show_student_results(student_db_id)

    @app.route("/teachers")
    def teachers_list():
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("""
                SELECT
                    t.id,
                    t.teacher_code,
                    t.first_name,
                    t.last_name,
                    t.email,
                    t.phone,
                    u.username
                FROM teachers t
                LEFT JOIN users u
                    ON u.teacher_id = t.id AND u.role = 'teacher'
                ORDER BY t.id DESC
            """)
            teachers = cursor.fetchall()
            return render_template("teachers.html", teachers=teachers)
        finally:
            cursor.close()
            conn.close()

    @app.route("/teachers/add", methods=["GET", "POST"])
    def add_teacher():
        access = role_required("admin")
        if access:
            return access

        if request.method == "GET":
            return render_template("add_teacher.html")

        teacher_code = request.form.get("teacher_code", "").strip().upper()
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip() or None

        if not all([first_name, last_name, email]):
            return render_template(
                "add_teacher.html",
                error="First name, last name, and email are required.",
            ), 400

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)
        try:
            if not teacher_code:
                cursor.execute("SELECT COUNT(*) AS total FROM teachers")
                next_num = cursor.fetchone()["total"] + 1
                teacher_code = f"TCH{next_num:03d}"

            cursor.execute("""
                INSERT INTO teachers (teacher_code, first_name, last_name, email, phone)
                VALUES (%s, %s, %s, %s, %s)
            """, (teacher_code, first_name, last_name, email, phone))
            teacher_db_id = cursor.lastrowid

            teacher_username = teacher_code
            teacher_password = generate_student_password()
            password_hash = generate_password_hash(teacher_password)

            cursor.execute("""
                INSERT INTO users (username, password_hash, role, teacher_id)
                VALUES (%s, %s, 'teacher', %s)
            """, (teacher_username, password_hash, teacher_db_id))

            conn.commit()
            return render_template(
                "add_teacher.html",
                success="Teacher created successfully!",
                generated_teacher_code=teacher_code,
                generated_username=teacher_username,
                generated_password=teacher_password,
            )
        except mysql.connector.IntegrityError:
            conn.rollback()
            return render_template(
                "add_teacher.html",
                error="Teacher code or email already exists.",
            ), 400
        except mysql.connector.Error:
            conn.rollback()
            app.logger.exception("Teacher creation failed")
            return render_template(
                "add_teacher.html",
                error="Could not create teacher. Check application logs.",
            ), 500
        finally:
            cursor.close()
            conn.close()

    @app.route("/teachers/delete/<int:id>", methods=["POST"])
    def delete_teacher(id):
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "DELETE FROM users WHERE teacher_id = %s AND role = 'teacher'",
                (id,),
            )
            cursor.execute("DELETE FROM teachers WHERE id = %s", (id,))
            conn.commit()
            return redirect(url_for("teachers_list"))
        except mysql.connector.Error:
            conn.rollback()
            app.logger.exception("Teacher deletion failed")
            return "Unable to delete teacher.", 500
        finally:
            cursor.close()
            conn.close()

    @app.route("/admin/teacher-assignments", methods=["GET", "POST"])
    def manage_teacher_assignments():
        access = role_required("admin")
        if access:
            return access

        conn = database.get_db()
        cursor = conn.cursor(dictionary=True)

        try:
            if request.method == "POST":
                teacher_id = request.form.get("teacher_id", "").strip()
                course_code = request.form.get("course_code", "").strip()
                academic_year = request.form.get("academic_year", "").strip()
                section = request.form.get("section", "").strip().upper()

                if not all([teacher_id, course_code, academic_year, section]):
                    flash("Please complete all assignment fields.", "error")
                else:
                    try:
                        teacher_id = int(teacher_id)
                        academic_year = int(academic_year)
                        if academic_year not in (1, 2, 3, 4):
                            raise ValueError
                        if section not in ("A", "B", "C", "D"):
                            raise ValueError
                    except ValueError:
                        flash("Invalid academic year or section.", "error")
                    else:
                        cursor.execute(
                            "SELECT id FROM teachers WHERE id = %s",
                            (teacher_id,),
                        )
                        teacher = cursor.fetchone()

                        cursor.execute(
                            "SELECT course_code FROM courses WHERE course_code = %s",
                            (course_code,),
                        )
                        course = cursor.fetchone()

                        if not teacher or not course:
                            flash("Selected teacher or course does not exist.", "error")
                        else:
                            cursor.execute("""
                                INSERT INTO teacher_class_assignments
                                    (teacher_id, course_code, academic_year, section)
                                VALUES (%s, %s, %s, %s)
                            """, (teacher_id, course_code, academic_year, section))
                            conn.commit()
                            flash("Teacher assigned successfully.", "success")

            cursor.execute("""
                SELECT id, teacher_code, first_name, last_name
                FROM teachers
                ORDER BY first_name, last_name
            """)
            teachers = cursor.fetchall()

            cursor.execute("""
                SELECT course_code, course_name
                FROM courses
                ORDER BY course_name
            """)
            courses = cursor.fetchall()

            cursor.execute("""
                SELECT
                    a.id,
                    t.first_name,
                    t.last_name,
                    c.course_name,
                    a.course_code,
                    a.academic_year,
                    a.section
                FROM teacher_class_assignments a
                JOIN teachers t ON t.id = a.teacher_id
                JOIN courses c ON c.course_code = a.course_code
                ORDER BY t.first_name, c.course_name, a.academic_year
            """)
            assignments = cursor.fetchall()

            return render_template(
                "teacher_assignments.html",
                teachers=teachers,
                courses=courses,
                assignments=assignments,
            )
        except Exception:
            conn.rollback()
            app.logger.exception("Error managing teacher assignments")
            flash("Could not load teacher assignments.", "error")
            return "Could not load teacher assignments. Check the Flask terminal.", 500
        finally:
            cursor.close()
            conn.close()
