from flask import Flask, render_template, request, redirect, url_for, session, flash, get_flashed_messages, abort
from flask_wtf.csrf import CSRFProtect
import mysql.connector
from datetime import date, datetime
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
import os
from dotenv import load_dotenv
from cryptography.fernet import Fernet
import secrets
import string

load_dotenv()

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    if os.environ.get("FLASK_DEBUG", "false").lower() == "true":
        secret_key = secrets.token_hex(32)
    else:
        raise RuntimeError("SECRET_KEY is not configured")

app.secret_key = secret_key
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
)
csrf = CSRFProtect(app)


def get_db():
    return mysql.connector.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", 3306)),
        user=os.environ.get("DB_USER", "root"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "eduflow")
    )
def generate_student_password(student_id):
    return student_id

encryption_key = os.environ.get("EDUFLOW_ENCRYPTION_KEY")

if not encryption_key:
    raise RuntimeError("EDUFLOW_ENCRYPTION_KEY is not configured")

fernet = Fernet(encryption_key.encode())


def encrypt_student_password(password):
    return fernet.encrypt(password.encode()).decode()


def decrypt_student_password(encrypted_password):
    return fernet.decrypt(encrypted_password.encode()).decode()
# ==========================================
# CHECK SECTION CAPACITY
# ==========================================
def check_section_capacity(joining_year, course, section):

    db = get_db()
    cursor = db.cursor()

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
        db.close()


# ==========================================
# GENERATE STUDENT ID
# ==========================================

def generate_student_id(joining_year, course, section):

    course_code = "".join(
        word[0:3] for word in course.upper().split()
        
    )

    db = get_db()
    cursor = db.cursor()

    try:
        cursor.execute("""
            SELECT COUNT(*)
            FROM students
            WHERE joining_year = %s
              AND course = %s
        """, (joining_year, course))

        next_number = cursor.fetchone()[0] + 1

        return (
            f"{joining_year}"
            f"{course_code}"
            f"{next_number:03d}"
        )

    finally:
        cursor.close()
        db.close()

# ==========================================
# STUDENT RESULT CALCULATIONS
# ==========================================

def calculate_grade(percentage):
    if percentage >= 90:
        return "O", "Pass"
    elif percentage >= 80:
        return "A+", "Pass"
    elif percentage >= 70:
        return "A", "Pass"
    elif percentage >= 60:
        return "B+", "Pass"
    elif percentage >= 50:
        return "B", "Pass"
    elif percentage >= 40:
        return "C", "Pass"
    else:
        return "F", "Fail"


def prepare_results(marks_records):
    results = []

    for record in marks_records:
        maximum = float(record["max_marks"])
        obtained = float(record["marks_obtained"])

        percentage = (
            obtained / maximum * 100
            if maximum > 0 else 0
        )

        grade, status = calculate_grade(percentage)

        results.append({
            **record,
            "percentage": round(percentage, 2),
            "grade": grade,
            "status": status
        })

    return results
# =========================
# LOGIN REQUIRED
# =========================

def login_required():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    return None
# =========================
# role_required
# =========================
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
    db = get_db()
    cursor = db.cursor()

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
        db.close()


def get_teacher_classes(teacher_id):
    """Return only classes assigned to this teacher."""
    db = get_db()
    cursor = db.cursor(dictionary=True)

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
        db.close()
# =========================
# LOGIN
# =========================


@app.route("/", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        cursor = db.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT
                    id,
                    username,
                    password_hash,
                    role,
                    student_id,
                    teacher_id,
                    is_active
                FROM users
                WHERE username = %s
                  AND is_active = TRUE
            """, (username,))

            user = cursor.fetchone()

        finally:
            cursor.close()
            db.close()

        if user and check_password_hash(
            user["password_hash"],
            password
        ):

            # A teacher must be linked to a teacher record.
            if user["role"] == "teacher" and not user["teacher_id"]:
                return render_template(
                    "index.html",
                    error="Teacher account is not linked to a teacher record."
                )

            session.clear()

            session["logged_in"] = True
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["student_id"] = user["student_id"]
            session["teacher_id"] = user["teacher_id"]

            if user["role"] == "admin":
                return redirect(url_for("dashboard"))

            elif user["role"] == "teacher":
                return redirect(url_for("teacher_dashboard"))

            elif user["role"] == "student":
                return redirect(url_for("student_profile"))

        return render_template(
            "index.html",
            error="Invalid username or password"
        )

    return render_template("index.html")

@app.route("/student/change-password", methods=["GET", "POST"])
def student_change_password():
    access = role_required("student")
    if access:
        return access

    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_password or not new_password or not confirm_password:
            flash("Please fill in all password fields.", "error")
            return redirect(url_for("student_change_password"))

        if len(new_password) < 8:
            flash("Your new password must be at least 8 characters long.", "error")
            return redirect(url_for("student_change_password"))

        if new_password != confirm_password:
            flash("The new passwords do not match.", "error")
            return redirect(url_for("student_change_password"))

        if current_password == new_password:
            flash("Choose a password different from your current password.", "error")
            return redirect(url_for("student_change_password"))

        db = get_db()
        cursor = db.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT password_hash
                FROM users
                WHERE id = %s
                  AND role = 'student'
                  AND is_active = TRUE
            """, (user_id,))

            user = cursor.fetchone()

            if not user or not check_password_hash(
                user["password_hash"], current_password
            ):
                flash("Your current password is incorrect.", "error")
                return redirect(url_for("student_change_password"))

            new_password_hash = generate_password_hash(new_password)

            cursor.execute("""
                UPDATE users
                SET password_hash = %s
                WHERE id = %s
                  AND role = 'student'
                  AND is_active = TRUE
            """, (new_password_hash, user_id))

            db.commit()
            flash("Password changed successfully.", "success")
            return redirect(url_for("student_profile"))

        except mysql.connector.Error:
            db.rollback()
            app.logger.exception("Student password change failed")
            flash("Unable to change your password. Please try again.", "error")
            return redirect(url_for("student_change_password"))

        finally:
            cursor.close()
            db.close()

    return render_template("student_change_password.html")

# =========================
# DASHBOARD
# =========================
@app.route("/dashboard")
@app.route("/dashboard.html")
def dashboard():

    access = role_required("admin")

    if access:
        return access

    db = get_db()
    cursor = db.cursor()

    cursor.execute("SELECT COUNT(*) FROM students")
    student_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM courses")
    course_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM attendance")
    attendance_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM marks")
    marks_count = cursor.fetchone()[0]

    cursor.close()
    db.close()

    return render_template(
        "dashboard.html",
        student_count=student_count,
        course_count=course_count,
        attendance_count=attendance_count,
        marks_count=marks_count
    )
#=========================
#STUDENT MANAGEMENT
#=========================
@app.route("/students")
def students():
    access = role_required("admin" , "teacher")
    if access:
        return access

    search = request.args.get("search", "").strip()
    course = request.args.get("course", "").strip()
    year = request.args.get("year", "").strip()
    section = request.args.get("section", "").strip()

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        query = """
            SELECT *
            FROM students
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
            f"%{search}%"
        ]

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
            selected_section=section
        )

    finally:
        cursor.close()
        db.close()
@app.route("/students/add", methods=["GET", "POST"])
def add_student():
    access = role_required("admin")

    if access:
        return access

    # Load courses for the dropdown
    if request.method == "GET":
        db = get_db()
        cursor = db.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT id, course_code, course_name
                FROM courses
                ORDER BY course_name
            """)
            courses = cursor.fetchall()

            return render_template(
                "add_student.html",
                courses=courses
            )
        finally:
            cursor.close()
            db.close()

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

    db = None
    cursor = None

    try:
        # Validate required fields
        if not all([
            joining_year, first_name, last_name, email,
            phone, course, year, section, gender
        ]):
            return render_template(
                "add_student.html",
                courses=get_courses(),
                error="Please fill in all required fields."
            )

        joining_year = int(joining_year)
        year = int(year)

        if year < 1 or year > 4:
            return render_template(
                "add_student.html",
                courses=get_courses(),
                error="Academic year must be between 1 and 4."
            )

        # Check section capacity
        if not check_section_capacity(
            joining_year, course, section
        ):
            return render_template(
                "add_student.html",
                courses=get_courses(),
                error="This section already has 60 students."
            )

        # Generate Student ID
        student_id = generate_student_id(
            joining_year, course, section
        )

        db = get_db()
        cursor = db.cursor()

        # 1. Insert student record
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
            date_of_birth, address
        ))

        # Internal database ID, not the visible Student ID
        student_db_id = cursor.lastrowid

        # 2. Generate student login credentials
        student_username = student_id
        student_password = generate_student_password(student_id)

       

        # 3. Hash password for login and encrypt it for admin viewing
        password_hash = generate_password_hash(student_password)
        password_encrypted = encrypt_student_password(student_password
        )

        # 4. Insert student login account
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
                    student_db_id
                ))

        # 5. Commit both inserts together
        db.commit()

        # Reload courses for the page
        courses = get_courses()

        # 6. Show credentials after successful registration
        return render_template(
            "add_student.html",
            courses=courses,
            success="Student created successfully!",
            generated_student_id=student_id,
            generated_username=student_username,
            generated_password=student_password
        )

    except (ValueError, mysql.connector.Error) as e:
        if db:
            db.rollback()

        app.logger.exception("Student creation failed")

        return render_template(
            "add_student.html",
            courses=get_courses(),
            error=f"Student could not be created: {str(e)}"
        ), 400

    except Exception:
        if db:
            db.rollback()

        app.logger.exception("Unexpected student creation error")

        return render_template(
            "add_student.html",
            courses=get_courses(),
            error="Student creation failed. Check the Flask terminal."
        ), 500

    finally:
        if cursor:
            cursor.close()

        if db and db.is_connected():
            db.close()


def get_courses():
    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT id, course_code, course_name
            FROM courses
            ORDER BY course_name
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()
#####
#
#####
@app.route("/students/edit/<int:id>", methods=["GET", "POST"])
def edit_student(id):
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        # Load available courses for the dropdown
        cursor.execute("""
            SELECT course_code, course_name
            FROM courses
            ORDER BY course_name
        """)
        courses = cursor.fetchall()

        # Find the student
        cursor.execute("""
            SELECT *
            FROM students
            WHERE id = %s
        """, (id,))
        student = cursor.fetchone()

        if not student:
            return "Student not found", 404

        # Display the edit form
        if request.method == "GET":
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses
            )

        # Get submitted form values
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

        # Validate required fields
        if not all([
            first_name, last_name, email,
            joining_year, course, year, section
        ]):
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses,
                error="Please fill in all required fields."
            )

        try:
            joining_year = int(joining_year)
            year = int(year)
        except ValueError:
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses,
                error="Joining year and academic year must be valid numbers."
            )

        if year < 1 or year > 4:
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses,
                error="Academic year must be between 1 and 4."
            )

        if section not in ["A", "B", "C", "D"]:
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses,
                error="Please select a valid section."
            )

        # Confirm that the selected course exists
        cursor.execute("""
            SELECT course_code
            FROM courses
            WHERE course_code = %s
        """, (course,))

        if not cursor.fetchone():
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses,
                error="Please select a valid course."
            )

        # Check whether another student already uses this email
        cursor.execute("""
            SELECT id
            FROM students
            WHERE email = %s AND id != %s
        """, (email, id))

        if cursor.fetchone():
            return render_template(
                "edit_student.html",
                student=student,
                courses=courses,
                error="This email address is already registered."
            )

        # Check section capacity, excluding the current student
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
                error="This section already has 60 students."
            )

        # Update student details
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
            first_name,
            last_name,
            email,
            phone or None,
            joining_year,
            course,
            year,
            section,
            gender,
            date_of_birth,
            address,
            id
        ))

        db.commit()

        return redirect(url_for("students"))

    except Exception:
        db.rollback()
        raise

    finally:
        cursor.close()
        db.close()

@app.route("/students/delete/<int:id>", methods=["POST"])
def delete_student(id):

    access = role_required("admin")

    if access:
        return access

    db = get_db()
    cursor = db.cursor()

    cursor.execute(
        "DELETE FROM students WHERE id = %s",
        (id,)
    )

    db.commit()

    cursor.close()
    db.close()

    return redirect(url_for("students"))
#ASSIGN COURSE TO STUDENT
@app.route("/students/<int:student_id>/assign-course",
           methods=["GET", "POST"])
def assign_course(student_id):

    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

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
                    error="Please select a valid course."
                )

            cursor.execute(
                "SELECT id FROM courses WHERE id = %s",
                (int(course_id),)
            )
            if not cursor.fetchone():
                return render_template(
                    "assign_course.html",
                    student=student,
                    courses=courses,
                    error="Selected course does not exist."
                )

            cursor.execute("""
                INSERT INTO student_courses (student_id, course_id)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE
                    course_id = VALUES(course_id)
            """, (student_id, int(course_id)))

            db.commit()
            return redirect(url_for("assign_course", student_id=student_id))

        return render_template(
            "assign_course.html",
            student=student,
            courses=courses
        )

    except mysql.connector.Error:
        db.rollback()
        app.logger.exception("Course assignment failed")
        return "Unable to assign course. Check the application log.", 500

    finally:
        cursor.close()
        db.close()


@app.route("/students/<int:student_id>/remove-course/<int:course_id>",
           methods=["POST"])
def remove_student_course(student_id, course_id):
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor()

    try:
        cursor.execute("""
            DELETE FROM student_courses
            WHERE student_id = %s AND course_id = %s
        """, (student_id, course_id))

        db.commit()
        return redirect(url_for("student_profile", id=student_id))

    except mysql.connector.Error:
        db.rollback()
        app.logger.exception("Course removal failed")
        return "Unable to remove course.", 500

    finally:
        cursor.close()
        db.close()

# =========================
# ATTENDANCE
# =========================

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

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        # Teachers only see assigned courses.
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
            attendance_date=attendance_date
        )

    finally:
        cursor.close()
        db.close()
#========================
#student attendance
#========================
@app.route("/student/attendance")
def student_attendance():
    access = role_required("student")
    if access:
        return access

    student_db_id = session.get("student_id")
    if not student_db_id:
        return redirect(url_for("login"))

    selected_month = request.args.get("month", "").strip()

    # Validate the optional YYYY-MM month filter.
    if selected_month:
        try:
            datetime.strptime(selected_month, "%Y-%m")
        except ValueError:
            selected_month = ""

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        # Overall attendance summary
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
            round(summary["present"] * 100 / total, 2)
            if total else 0
        )

        # Attendance history, optionally filtered by month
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
            selected_month=selected_month
        )

    finally:
        cursor.close()
        db.close()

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

    # Authorization check happens before writing to the database.
    if teacher_id is not None and not teacher_has_class(
        teacher_id, course, year, section
    ):
        return "You are not assigned to this class.", 403

    db = get_db()
    cursor = db.cursor(dictionary=True)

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
            """, (
                student_id, attendance_date, status, status
            ))

        db.commit()

        return redirect(url_for(
            "attendance",
            course=course,
            year=year,
            section=section,
            attendance_date=attendance_date
        ))

    except Exception:
        db.rollback()
        app.logger.exception("Attendance save failed")
        raise

    finally:
        cursor.close()
        db.close()
# =========================
# ADD /COURSE
# =========================
@app.route("/courses")
def courses():
    access = role_required("admin", "teacher")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    cursor.execute("SELECT * FROM courses ORDER BY id DESC")
    courses_list = cursor.fetchall()

    cursor.close()
    db.close()

    return render_template(
        "courses.html",
        courses=courses_list
    )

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
                error="Course code and course name are required."
            )

        db = get_db()
        cursor = db.cursor()

        try:
            cursor.execute("""
                INSERT INTO courses
                (course_code, course_name, department, duration)
                VALUES (%s, %s, %s, %s)
            """, (course_code, course_name, department, duration))

            db.commit()

        except mysql.connector.IntegrityError:
            db.rollback()
            cursor.close()
            db.close()

            return render_template(
                "add_course.html",
                error="This course code already exists."
            )

        cursor.close()
        db.close()

        return redirect(url_for("courses"))

    return render_template("add_course.html")


# =========================
# EDIT COURSE
# =========================
@app.route("/courses/edit/<int:id>", methods=["GET", "POST"])
def edit_course(id):
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    if request.method == "POST":
        course_code = request.form["course_code"].strip()
        course_name = request.form["course_name"].strip()
        department = request.form.get("department", "").strip()
        duration = request.form.get("duration", "").strip()

        if not course_code or not course_name:
            cursor.execute("SELECT * FROM courses WHERE id = %s", (id,))
            course = cursor.fetchone()
            cursor.close()
            db.close()

            if course is None:
                return "Course not found", 404

            return render_template(
                "edit_course.html",
                course=course,
                error="Course code and course name are required."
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
                    cursor.close()
                    db.close()
                    return "Course not found", 404

            db.commit()

        except mysql.connector.IntegrityError:
            db.rollback()
            cursor.execute("SELECT * FROM courses WHERE id = %s", (id,))
            course = cursor.fetchone()
            cursor.close()
            db.close()

            return render_template(
                "edit_course.html",
                course=course,
                error="That course code is already in use."
            )

        cursor.close()
        db.close()
        return redirect(url_for("courses"))

    cursor.execute("SELECT * FROM courses WHERE id = %s", (id,))
    course = cursor.fetchone()

    cursor.close()
    db.close()

    if course is None:
        return "Course not found", 404

    return render_template("edit_course.html", course=course)


# =========================
# DELETE COURSE
# =========================
@app.route("/courses/delete/<int:id>", methods=["POST"])
def delete_course(id):
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor()

    cursor.execute("DELETE FROM courses WHERE id = %s", (id,))
    db.commit()

    cursor.close()
    db.close()

    return redirect(url_for("courses"))
# ========================
#MARKS MANAGEMENT
# =========================
@app.route("/marks")
def marks():
    access = role_required("admin", "teacher")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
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
        """)
        marks_list = cursor.fetchall()

        return render_template("marks.html", marks=marks_list)

    finally:
        cursor.close()
        db.close()



@app.route("/marks/add", methods=["GET", "POST"])
def add_marks():
    access = role_required("admin", "teacher")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        # Load students and courses for the form.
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
                record=None
            )

        # Read submitted form values.
        student_id = request.form.get("student_id", "").strip()
        course_id = request.form.get("course_id", "").strip()
        exam_name = request.form.get("exam_name", "").strip()
        obtained = request.form.get("marks_obtained", "").strip()
        maximum = request.form.get("max_marks", "100").strip()
        exam_date = request.form.get("exam_date", "").strip() or None

        if not all([
            student_id, course_id, exam_name, obtained, maximum
        ]):
            return render_template(
                "marks_form.html",
                students=students,
                courses=courses,
                record=None,
                error="Please fill in all required fields."
            ), 400

        # Validate IDs and marks.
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
                error="Enter valid marks, maximum marks, and exam date."
            ), 400

        # Fetch the selected student.
        cursor.execute("""
            SELECT id, course, year, section
            FROM students
            WHERE id = %s
        """, (student_id,))
        selected_student = cursor.fetchone()

        if not selected_student:
            return "Student not found.", 404

        # Fetch the selected course, including its course code.
        cursor.execute("""
            SELECT id, course_code, course_name
            FROM courses
            WHERE id = %s
        """, (course_id,))
        selected_course = cursor.fetchone()

        if not selected_course:
            return "Course not found.", 404

        # Verify that the course matches the student's primary course.
        if selected_student["course"] != selected_course["course_code"]:
            return "The selected course does not match this student.", 400

        # Enforce teacher permissions.
        if session.get("role") == "teacher":
            teacher_id = get_teacher_id()

            if teacher_id is None:
                session.clear()
                return redirect(url_for("login"))

            if not teacher_has_class(
                teacher_id,
                selected_student["course"],
                selected_student["year"],
                selected_student["section"]
            ):
                return "You are not assigned to this class.", 403

        # Insert or update the exam record.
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
            exam_date
        ))

        db.commit()
        flash("Marks saved successfully.", "success")
        return redirect(url_for("marks"))

    except mysql.connector.Error:
        db.rollback()
        app.logger.exception("Marks save failed")
        return "Unable to save marks. Check the application log.", 500

    finally:
        cursor.close()
        db.close()


@app.route("/marks/delete/<int:id>", methods=["POST"])
def delete_marks(id):
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor()

    try:
        cursor.execute("DELETE FROM marks WHERE id = %s", (id,))
        db.commit()
        return redirect(url_for("marks"))

    except mysql.connector.Error:
        db.rollback()
        app.logger.exception("Marks deletion failed")
        return "Unable to delete marks.", 500

    finally:
        cursor.close()
        db.close()


# =========================
# REPORTS DASHBOARD
# =========================
@app.route("/reports")
def reports():
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        # Overall totals
        cursor.execute("SELECT COUNT(*) AS total FROM students")
        total_students = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM courses")
        total_courses = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM attendance")
        total_attendance_records = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM marks")
        total_marks_records = cursor.fetchone()["total"]

        # Attendance summary for each student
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

        # Average marks percentage for each student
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
        marks_by_student = {
            row["id"]: row for row in cursor.fetchall()
        }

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
            student_reports=student_reports
        )

    finally:
        cursor.close()
        db.close()


@app.route("/reports/student/<int:id>")
def student_report(id):
    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT *
            FROM students
            WHERE id = %s
        """, (id,))
        student = cursor.fetchone()

        if not student:
            return "Student not found.", 404

        cursor.execute("""
            SELECT
                attendance_date,
                status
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
        present_days = sum(
            1 for row in attendance_records
            if row["status"] == "Present"
        )
        absent_days = sum(
            1 for row in attendance_records
            if row["status"] == "Absent"
        )
        late_days = sum(
            1 for row in attendance_records
            if row["status"] == "Late"
        )

        attendance_percentage = (
            round(present_days * 100 / total_days, 2)
            if total_days else 0
        )

        total_obtained = sum(
            float(row["marks_obtained"]) for row in marks_records
        )
        total_maximum = sum(
            float(row["max_marks"]) for row in marks_records
        )

        average_percentage = (
            round(total_obtained * 100 / total_maximum, 2)
            if total_maximum else 0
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
            average_percentage=average_percentage
        )

    finally:
        cursor.close()
        db.close()
#=========================
#student_profile
#=========================
@app.route("/student/profile")
def student_profile():
    access = role_required("student")
    if access:
        return access

    student_db_id = session.get("student_id")
    if not student_db_id:
        return redirect(url_for("login"))

    db = get_db()
    cursor = db.cursor(dictionary=True)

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

        # Attendance summary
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

        # Marks summary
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
                2
            )
            if marks_summary["total_maximum"] else 0
        )

        return render_template(
            "student_profile.html",
            student=student,
            attendance=attendance,
            attendance_percentage=attendance_percentage,
            marks_summary=marks_summary,
            marks_percentage=marks_percentage
        )

    finally:
        cursor.close()
        db.close()

@app.route("/student/courses")
def student_courses_page():
    access = role_required("student")
    if access:
        return access

    student_db_id = session.get("student_id")
    if not student_db_id:
        return redirect(url_for("login"))

    db = get_db()
    cursor = db.cursor(dictionary=True)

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

        return render_template(
            "student_courses.html",
            courses=courses
        )
    finally:
        cursor.close()
        db.close()

# ==========================================
# STUDENT: VIEW OWN RESULTS
# ==========================================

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


# ==========================================
# ADMIN: VIEW A STUDENT'S RESULTS
# ==========================================

@app.route("/results/student/<int:student_db_id>")
def admin_student_results(student_db_id):
    access = role_required("admin")
    if access:
        return access

    return show_student_results(student_db_id)


# ==========================================
# SHARED RESULTS QUERY
# ==========================================

def show_student_results(student_db_id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                id,
                student_id,
                first_name,
                last_name,
                course,
                year,
                section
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

        total_obtained = sum(
            float(record["marks_obtained"])
            for record in marks_records
        )

        total_maximum = sum(
            float(record["max_marks"])
            for record in marks_records
        )

        overall_percentage = (
            round(total_obtained / total_maximum * 100, 2)
            if total_maximum > 0 else 0
        )

        # Overall status is based on the aggregate percentage.
        overall_grade, overall_status = calculate_grade(
            overall_percentage
        )

        return render_template(
            "results.html",
            student=student,
            results=results,
            total_obtained=round(total_obtained, 2),
            total_maximum=round(total_maximum, 2),
            overall_percentage=overall_percentage,
            overall_grade=overall_grade,
            overall_status=overall_status
        )

    finally:
        cursor.close()
        db.close()
        
#teacher dashboard
@app.route("/teacher/dashboard")
def teacher_dashboard():
    access = role_required("teacher")
    if access:
        return access

    teacher_id = get_teacher_id()

    if teacher_id is None:
        session.clear()
        return redirect(url_for("login"))

    db = get_db()
    cursor = db.cursor(dictionary=True)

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
            total_students=sum(
                int(item["student_count"]) for item in classes
            )
        )

    finally:
        cursor.close()
        db.close()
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

    db = get_db()
    cursor = db.cursor(dictionary=True)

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
            section=section
        )

    finally:
        cursor.close()
        db.close()
# ==========================================
# ADMIN: MANAGE TEACHER ASSIGNMENTS
# ==========================================

@app.route("/admin/teacher-assignments", methods=["GET", "POST"])
def manage_teacher_assignments():

    access = role_required("admin")
    if access:
        return access

    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        if request.method == "POST":
            teacher_id = request.form.get("teacher_id", "").strip()
            course_code = request.form.get("course_code", "").strip()
            academic_year = request.form.get("academic_year", "").strip()
            section = request.form.get("section", "").strip().upper()

            if not all([
                teacher_id, course_code, academic_year, section
            ]):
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
                        (teacher_id,)
                    )
                    teacher = cursor.fetchone()

                    cursor.execute(
                        "SELECT course_code FROM courses WHERE course_code = %s",
                        (course_code,)
                    )
                    course = cursor.fetchone()

                    if not teacher or not course:
                        flash("Selected teacher or course does not exist.", "error")
                    else:
                        cursor.execute("""
                            INSERT INTO teacher_class_assignments
                                (teacher_id, course_code, academic_year, section)
                            VALUES (%s, %s, %s, %s)
                        """, (
                            teacher_id,
                            course_code,
                            academic_year,
                            section
                        ))

                        db.commit()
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
            assignments=assignments
        )

    except Exception:
        db.rollback()
        app.logger.exception("Error managing teacher assignments")
        flash("Could not load teacher assignments.", "error")
        return "Could not load teacher assignments. Check the Flask terminal.", 500

    finally:
        cursor.close()
        db.close()
@app.errorhandler(403)
def forbidden(error):
    return render_template("403.html"), 403
# =========================
# LOGOUT
# =========================
@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))
if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", 5001)),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    )