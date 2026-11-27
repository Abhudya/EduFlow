import mysql.connector
from flask import flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import db as database
from utils import role_required


def register_auth_routes(app, limiter):
    @app.route("/", methods=["GET", "POST"])
    @limiter.limit("10 per minute", methods=["POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            conn = database.get_db()
            cursor = conn.cursor(dictionary=True)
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
                conn.close()

            if user and check_password_hash(user["password_hash"], password):
                if user["role"] == "teacher" and not user["teacher_id"]:
                    return render_template(
                        "index.html",
                        error="Teacher account is not linked to a teacher record.",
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
                if user["role"] == "teacher":
                    return redirect(url_for("teacher_dashboard"))
                if user["role"] == "student":
                    return redirect(url_for("student_profile"))

            return render_template(
                "index.html",
                error="Invalid username or password",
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

            conn = database.get_db()
            cursor = conn.cursor(dictionary=True)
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
                conn.commit()
                flash("Password changed successfully.", "success")
                return redirect(url_for("student_profile"))
            except mysql.connector.Error:
                conn.rollback()
                app.logger.exception("Student password change failed")
                flash("Unable to change your password. Please try again.", "error")
                return redirect(url_for("student_change_password"))
            finally:
                cursor.close()
                conn.close()

        return render_template("student_change_password.html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))
