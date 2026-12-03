import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from ai import AIError, transcribe_audio, summarize_text
from database import MeetingStore

AUDIO_TYPES = {".mp3", ".wav", ".m4a", ".mp4", ".ogg", ".webm", ".flac", ".aac"}
TEXT_LIMIT = 80_000


def create_app():
    app = Flask(__name__)
    hosted = os.getenv("RENDER") == "true"
    access_code = os.getenv("APP_ACCESS_CODE", "")
    database_url = os.getenv("DATABASE_URL", "")
    encryption_key = os.getenv("MEETING_ENCRYPTION_KEY", "")
    secret_key = os.getenv("FLASK_SECRET_KEY", "")
    if hosted and (len(access_code) < 24 or len(secret_key) < 32 or not database_url or not encryption_key):
        raise RuntimeError("Render vereist APP_ACCESS_CODE, FLASK_SECRET_KEY, DATABASE_URL en MEETING_ENCRYPTION_KEY.")

    store = MeetingStore(database_url, encryption_key)
    upload_limit = 24 * 1024 * 1024 if hosted else 1024 * 1024 * 1024
    app.config.update(
        SECRET_KEY=secret_key or secrets.token_hex(32),
        SESSION_COOKIE_SECURE=hosted,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=upload_limit,
        MAX_FORM_PARTS=8,
        MAX_FORM_MEMORY_SIZE=64 * 1024,
    )

    @app.before_request
    def guard_request():
        if request.endpoint in {"health", "static"}:
            return
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            request.max_content_length = upload_limit if request.endpoint == "transcribe" else 1024 * 1024
            provided = request.headers.get("X-CSRF-Token") or (
                request.form.get("csrf") if request.endpoint in {"login", "logout"} else ""
            )
            expected = session.get("csrf")
            if not expected or not secrets.compare_digest(expected.encode(), (provided or "").encode()):
                return jsonify(error="Deze aanvraag is verlopen. Vernieuw de pagina."), 403
        if access_code and request.endpoint != "login" and not session.get("authenticated"):
            if request.endpoint == "home":
                return redirect(url_for("login"))
            return jsonify(error="Log in om verder te gaan."), 401

    @app.after_request
    def protect_response(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if hosted:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    def text_field(field, limit):
        data = request.get_json(silent=True)
        value = data.get(field) if isinstance(data, dict) else None
        return value.strip() if isinstance(value, str) and len(value) <= limit else ""

    @app.errorhandler(413)
    def too_large(_error):
        message = (
            f"Het bestand mag maximaal {upload_limit // (1024 * 1024)} MB groot zijn."
            if request.endpoint == "transcribe" else "De aanvraag is te groot."
        )
        return jsonify(error=message), 413

    @app.errorhandler(500)
    def internal_error(_error):
        return jsonify(error="Er is een serverfout opgetreden. Probeer het opnieuw."), 500

    @app.errorhandler(AIError)
    def ai_error(error):
        return jsonify(error=str(error)), error.status

    @app.get("/healthz")
    def health():
        if hosted and not Path(__file__).with_name("whisper-model").joinpath("model.bin").is_file():
            return jsonify(ok=False), 503
        return jsonify(ok=True)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not access_code or session.get("authenticated"):
            return redirect(url_for("home"))
        invalid = request.method == "POST"
        if invalid and secrets.compare_digest(access_code.encode(), request.form.get("code", "").encode()):
            session.clear()
            session.permanent = True
            session["authenticated"] = True
            return redirect(url_for("home"), code=303)
        return render_template("login.html", csrf=csrf_token(), invalid=invalid), 401 if invalid else 200

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"), code=303)

    @app.get("/")
    def home():
        return render_template(
            "index.html", csrf=csrf_token(), hosted=hosted,
            locked=bool(access_code), has_gemini_key=bool(os.getenv("GEMINI_API_KEY")),
        )

    @app.post("/transcribe")
    def transcribe():
        audio = request.files.get("audio")
        if not audio or not audio.filename:
            return jsonify(error="Selecteer een audiobestand."), 400
        if Path(audio.filename).suffix.lower() not in AUDIO_TYPES:
            return jsonify(error="Bestandstype niet ondersteund."), 400
        return jsonify(transcript=transcribe_audio(audio, hosted))

    @app.post("/summarize")
    def summarize():
        transcript = text_field("transcript", TEXT_LIMIT)
        api_key = text_field("key", 256) or os.getenv("GEMINI_API_KEY")
        if not transcript or not api_key:
            return jsonify(error="Vul een transcriptie en een Gemini API-sleutel in."), 400
        if not api_key.isascii() or not all(char.isprintable() for char in api_key):
            return jsonify(error="De Gemini API-sleutel is ongeldig."), 400
        return jsonify(summary=summarize_text(transcript, api_key))

    @app.route("/meetings", methods=["GET", "POST"])
    def meetings():
        if request.method == "GET":
            return jsonify(store.list())
        title = text_field("title", 200)
        transcript = text_field("transcript", TEXT_LIMIT)
        summary = text_field("summary", TEXT_LIMIT)
        if not title or not transcript or not summary:
            return jsonify(error="Vul een titel (maximaal 200 tekens), transcriptie en AI-analyse in."), 400
        return jsonify(id=store.save(title, transcript, summary)), 201

    @app.route("/meetings/<int:meeting_id>", methods=["GET", "DELETE"])
    def meeting(meeting_id):
        if meeting_id <= (2**63 - 1):
            if request.method == "DELETE":
                if store.delete(meeting_id):
                    return jsonify(ok=True)
            else:
                result = store.get(meeting_id)
                if result:
                    return jsonify(result)
        return jsonify(error="Vergadering niet gevonden."), 404

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
