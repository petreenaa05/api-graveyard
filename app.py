from flask import Flask, request, jsonify, render_template, redirect, url_for
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
from flask_bcrypt import Bcrypt
from apscheduler.schedulers.background import BackgroundScheduler
import sqlite3, requests as req, os
from datetime import datetime, timedelta

app = Flask(__name__)
app.config["JWT_SECRET_KEY"] = "change-this-in-production-use-env-var"
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=24)
app.config["JWT_TOKEN_LOCATION"] = ["headers", "cookies"]
app.config["JWT_COOKIE_SECURE"] = False

jwt = JWTManager(app)
bcrypt = Bcrypt(app)
DB = "graveyard.db"

# ── Database ──────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS monitored_apis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                url TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS ping_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                api_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                response_ms INTEGER,
                error TEXT,
                checked_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (api_id) REFERENCES monitored_apis(id)
            );
        """)

# ── Ping logic (core of the project) ─────────────────────────────────────────

def ping_api(url):
    result = {"status": None, "response_ms": None, "error": None}
    try:
        r = req.get(url, timeout=5)
        result["response_ms"] = int(r.elapsed.total_seconds() * 1000)
        if r.status_code < 300:
            result["status"] = "alive"
        elif r.status_code < 500:
            result["status"] = "client_error"
            result["error"] = f"HTTP {r.status_code}"
        else:
            result["status"] = "server_error"
            result["error"] = f"HTTP {r.status_code}"
    except req.Timeout:
        result["status"] = "dead"
        result["error"] = "Request timed out after 5s"
    except req.ConnectionError:
        result["status"] = "dead"
        result["error"] = "Could not connect (unreachable)"
    except req.RequestException as e:
        result["status"] = "dead"
        result["error"] = str(e)
    return result

def ping_all_apis():
    """Runs every 5 minutes via APScheduler"""
    with get_db() as conn:
        apis = conn.execute("SELECT id, url FROM monitored_apis").fetchall()
        for api in apis:
            result = ping_api(api["url"])
            conn.execute(
                "INSERT INTO ping_logs (api_id, status, response_ms, error) VALUES (?,?,?,?)",
                (api["id"], result["status"], result["response_ms"], result["error"])
            )

# ── Pages (HTML) ──────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")

# ── Auth API ──────────────────────────────────────────────────────────────────

@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400

    hashed = bcrypt.generate_password_hash(password).decode("utf-8")
    try:
        with get_db() as conn:
            conn.execute("INSERT INTO users (email, password) VALUES (?,?)", (email, hashed))
        return jsonify({"message": "Account created successfully"}), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "Email already registered"}), 409

@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()

    if not user or not bcrypt.check_password_hash(user["password"], password):
        return jsonify({"error": "Invalid email or password"}), 401

    token = create_access_token(identity=str(user["id"]))
    return jsonify({"token": token, "email": user["email"]}), 200

# ── APIs CRUD ─────────────────────────────────────────────────────────────────

@app.route("/api/apis", methods=["GET"])
@jwt_required()
def get_apis():
    user_id = get_jwt_identity()
    with get_db() as conn:
        apis = conn.execute(
            "SELECT * FROM monitored_apis WHERE user_id=? ORDER BY created_at DESC",
            (user_id,)
        ).fetchall()

        result = []
        for api in apis:
            logs = conn.execute(
                "SELECT status, response_ms, error, checked_at FROM ping_logs WHERE api_id=? ORDER BY checked_at DESC LIMIT 10",
                (api["id"],)
            ).fetchall()

            total = len(logs)
            alive = sum(1 for l in logs if l["status"] == "alive")
            uptime = round((alive / total * 100) if total else 0, 1)
            avg_ms = round(
                sum(l["response_ms"] for l in logs if l["response_ms"]) /
                max(sum(1 for l in logs if l["response_ms"]), 1)
            )
            last = logs[0] if logs else None

            result.append({
                "id": api["id"],
                "name": api["name"],
                "url": api["url"],
                "uptime": uptime,
                "avg_ms": avg_ms,
                "last_status": last["status"] if last else "pending",
                "last_error": last["error"] if last else None,
                "last_checked": last["checked_at"] if last else None,
                "history": [{"status": l["status"], "checked_at": l["checked_at"]} for l in reversed(logs)]
            })
    return jsonify(result), 200

@app.route("/api/apis", methods=["POST"])
@jwt_required()
def add_api():
    user_id = get_jwt_identity()
    data = request.get_json()
    name = data.get("name", "").strip()
    url = data.get("url", "").strip()

    if not name or not url:
        return jsonify({"error": "Name and URL are required"}), 400
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "URL must start with http:// or https://"}), 400

    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO monitored_apis (user_id, name, url) VALUES (?,?,?)",
            (user_id, name, url)
        )
        api_id = cur.lastrowid

    # Ping immediately on add
    result = ping_api(url)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO ping_logs (api_id, status, response_ms, error) VALUES (?,?,?,?)",
            (api_id, result["status"], result["response_ms"], result["error"])
        )

    return jsonify({"message": "API added and pinged", "id": api_id, "first_ping": result}), 201

@app.route("/api/apis/<int:api_id>", methods=["DELETE"])
@jwt_required()
def delete_api(api_id):
    user_id = get_jwt_identity()
    with get_db() as conn:
        api = conn.execute(
            "SELECT * FROM monitored_apis WHERE id=? AND user_id=?",
            (api_id, user_id)
        ).fetchone()
        if not api:
            return jsonify({"error": "API not found or access denied"}), 404
        conn.execute("DELETE FROM ping_logs WHERE api_id=?", (api_id,))
        conn.execute("DELETE FROM monitored_apis WHERE id=?", (api_id,))
    return jsonify({"message": "Deleted"}), 200

@app.route("/api/apis/<int:api_id>/ping", methods=["POST"])
@jwt_required()
def manual_ping(api_id):
    user_id = get_jwt_identity()
    with get_db() as conn:
        api = conn.execute(
            "SELECT * FROM monitored_apis WHERE id=? AND user_id=?",
            (api_id, user_id)
        ).fetchone()
        if not api:
            return jsonify({"error": "API not found or access denied"}), 404

    result = ping_api(api["url"])
    with get_db() as conn:
        conn.execute(
            "INSERT INTO ping_logs (api_id, status, response_ms, error) VALUES (?,?,?,?)",
            (api_id, result["status"], result["response_ms"], result["error"])
        )
    return jsonify(result), 200

# ── Start ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    scheduler = BackgroundScheduler()
    scheduler.add_job(ping_all_apis, "interval", minutes=5)
    scheduler.start()
    app.run(debug=True)
