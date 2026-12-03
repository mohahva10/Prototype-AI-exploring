import os
import secrets
from hashlib import sha256
from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from ai import AIError, transcribe_audio, summarize_text
from database import MeetingStore

AUDIO_TYPES = {".mp3", ".wav", ".m4a", ".mp4", ".ogg", ".webm", ".flac", ".aac"}
TEXT_LIMIT = 80_000
GEMINI_DAILY_LIMIT = 20


def create_app():
    app = Flask(__name__)
    hosted = os.getenv("RENDER") == "true"
    database_url = os.getenv("DATABASE_URL", "")
    encryption_key = os.getenv("MEETING_ENCRYPTION_KEY", "")
    secret_key = os.getenv("FLASK_SECRET_KEY", "")
    if hosted and (len(secret_key) < 32 or not database_url or not encryption_key):
        raise RuntimeError("Render vereist FLASK_SECRET_KEY, DATABASE_URL en MEETING_ENCRYPTION_KEY.")

    store = MeetingStore(database_url, encryption_key)
    upload_limit = 100 * 1024 * 1024 if hosted else 1024 * 1024 * 1024
    app.config.update(
        SECRET_KEY=secret_key or secrets.token_hex(32),
        SESSION_COOKIE_SECURE=hosted,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(days=365),
        MAX_CONTENT_LENGTH=upload_limit + 65536,
        MAX_FORM_PARTS=8,
        MAX_FORM_MEMORY_SIZE=256 * 1024,
    )

    @app.before_request
    def guard_request():
        if request.endpoint in {"health", "static"}:
            return
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            request.max_content_length = upload_limit + 65536 if request.endpoint == "transcribe" else 1024 * 1024
            supplied = request.headers.get("X-CSRF-Token", "")
            expected = session.get("csrf")
            if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
                return jsonify(error="Deze aanvraag is verlopen. Vernieuw de pagina."), 403

    def browser_owner():
        browser_id = session.get("browser_id")
        if not browser_id:
            browser_id = secrets.token_urlsafe(32)
            session["browser_id"] = browser_id
            session.permanent = True
        return sha256(browser_id.encode()).hexdigest()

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

    @app.get("/login")
    def old_login():
        return redirect(url_for("home"))

    @app.get("/")
    def home():
        browser_owner()
        return render_template(
            "index.html", csrf=csrf_token(), hosted=hosted, upload_limit=upload_limit,
            upload_mb=upload_limit // (1024 * 1024),
            has_gemini_key=bool(os.getenv("GEMINI_API_KEY")),
        )

    @app.post("/transcribe")
    def transcribe():
        audio = request.files.get("audio")
        if not audio or not audio.filename:
            return jsonify(error="Selecteer een audiobestand."), 400
        if Path(audio.filename).suffix.lower() not in AUDIO_TYPES:
            return jsonify(error="Bestandstype niet ondersteund."), 400
        size = audio.stream.seek(0, os.SEEK_END)
        audio.stream.seek(0)
        if size > upload_limit:
            return too_large(None)
        return jsonify(transcript=transcribe_audio(audio, hosted))

    @app.post("/summarize")
    def summarize():
        transcript = text_field("transcript", TEXT_LIMIT)
        personal_key = text_field("key", 256)
        api_key = personal_key or os.getenv("GEMINI_API_KEY")
        if not transcript or not api_key:
            return jsonify(error="Vul een transcriptie en een Gemini API-sleutel in."), 400
        if not api_key.isascii() or not all(char.isprintable() for char in api_key):
            return jsonify(error="De Gemini API-sleutel is ongeldig."), 400
        if hosted and not personal_key and not store.reserve_gemini_use(GEMINI_DAILY_LIMIT):
            return jsonify(error="Het dagelijkse Gemini-limiet is bereikt. Probeer het morgen opnieuw of vul je eigen Gemini API-sleutel in."), 429
        return jsonify(summary=summarize_text(transcript, api_key))

    @app.route("/meetings", methods=["GET", "POST"])
    def meetings():
        if request.method == "GET":
            return jsonify(store.list(browser_owner()))
        title = text_field("title", 200)
        transcript = text_field("transcript", TEXT_LIMIT)
        summary = text_field("summary", TEXT_LIMIT)
        if not title or not transcript or not summary:
            return jsonify(error="Vul een titel (maximaal 200 tekens), transcriptie en AI-analyse in."), 400
        return jsonify(id=store.save(browser_owner(), title, transcript, summary)), 201

    @app.route("/meetings/<int:meeting_id>", methods=["GET", "DELETE"])
    def meeting(meeting_id):
        if meeting_id <= (2**63 - 1):
            if request.method == "DELETE":
                if store.delete(browser_owner(), meeting_id):
                    return jsonify(ok=True)
            else:
                result = store.get(browser_owner(), meeting_id)
                if result:
                    return jsonify(result)
        return jsonify(error="Vergadering niet gevonden."), 404

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
