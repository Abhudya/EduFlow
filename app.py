import os
import secrets
from dotenv import load_dotenv
from flask import Flask, render_template
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

from routes.academics import register_academic_routes
from routes.admin import register_admin_routes
from routes.auth import register_auth_routes
from routes.student import register_student_routes
from routes.teacher import register_teacher_routes
from utils import _get_fernet


def create_app():
    flask_app = Flask(__name__)
    flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_proto=1, x_host=1)

    secret_key = os.environ.get("SECRET_KEY")
    if not secret_key:
        if os.environ.get("FLASK_DEBUG", "false").lower() == "true":
            secret_key = secrets.token_hex(32)
        else:
            raise RuntimeError("SECRET_KEY is not configured")

    # Fail fast at startup if the Fernet key is missing or malformed.
    _get_fernet()

    flask_app.secret_key = secret_key
    flask_app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get(
            "SESSION_COOKIE_SECURE", "false"
        ).lower() == "true",
    )

    CSRFProtect(flask_app)
    limiter = Limiter(
        key_func=get_remote_address,
        app=flask_app,
        default_limits=[],
        storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
    )

    register_auth_routes(flask_app, limiter)
    register_admin_routes(flask_app)
    register_academic_routes(flask_app)
    register_student_routes(flask_app)
    register_teacher_routes(flask_app)

    @flask_app.errorhandler(403)
    def forbidden(error):
        return render_template("403.html"), 403

    @flask_app.errorhandler(404)
    def not_found(error):
        return render_template("404.html"), 404

    @flask_app.errorhandler(429)
    def too_many_requests(error):
        return render_template(
            "index.html",
            error="Too many login attempts. Please wait a minute and try again.",
        ), 429

    @flask_app.errorhandler(500)
    def server_error(error):
        return render_template("500.html"), 500

    return flask_app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", 5001)),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )
