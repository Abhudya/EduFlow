# EduFlow — Student Management System

A role-based Flask + MySQL Student Management System supporting **Admin**, **Teacher**, and **Student** portals for managing students, courses, attendance, marks, and academic reports.

## Features

- **Admin Portal:** Manage students, courses, teacher class assignments, marks, attendance, and student reports.
- **Teacher Portal:** View assigned classes, mark attendance, and record/view class marks.
- **Student Portal:** View profile, enrolled courses, attendance history, exam results, and change password.

## Local Setup

1. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   ```bash
   cp .env.example .env
   ```
   Generate secure keys for `SECRET_KEY` and `EDUFLOW_ENCRYPTION_KEY`:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Update `.env` with those keys and your MySQL credentials.

3. **Initialize the MySQL database:**
   ```bash
   mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS eduflow;"
   mysql -u root -p eduflow < database.sql
   ```

4. **Create an initial Admin user:**
   ```bash
   python3 -c "from werkzeug.security import generate_password_hash; print(generate_password_hash('ChangeThisPassword123'))"
   ```
   Insert the generated hash into `users`:
   ```sql
   INSERT INTO users (username, password_hash, role, is_active)
   VALUES ('admin', '<generated_hash>', 'admin', 1);
   ```

5. **Run locally:**
   ```bash
   python3 app.py
   ```

## Hosting / Production

- Start command: `gunicorn app:app` (included in `Procfile`).
- Set all variables from `.env.example` in your hosting provider (Render, Railway, Fly.io, PythonAnywhere, or VPS) with `FLASK_DEBUG=false` and `SESSION_COOKIE_SECURE=true` over HTTPS.
- Import `database.sql` into your managed MySQL database.
- To connect EduFlow to your main website, point a subdomain (e.g., `eduflow.yourdomain.com`) to your hosted app and link to it from your site.

## Project Structure & Testing

- `app.py`: Flask application factory, security headers, CSRF, rate limiting, and error handlers (`403`, `404`, `429`, `500`).
- `db.py` & `utils.py`: MySQL connection pooling, encryption, grading, and access-control helpers.
- `routes/`: Modular route handlers (`auth.py`, `admin.py`, `academics.py`, `student.py`, `teacher.py`).
- Run tests locally with:
  ```bash
  pip install -r requirements-dev.txt
  pytest -v
  ```
