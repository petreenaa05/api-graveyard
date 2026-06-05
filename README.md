# API Graveyard 🪦

> Monitor which APIs are alive — and which are dead.

A full-stack web app that pings your list of API endpoints every 5 minutes and shows uptime %, response time, and error history on a live dashboard.

---

## Features

| Feature          | How it's implemented                                                |
| ---------------- | ------------------------------------------------------------------- |
| Authentication   | JWT tokens via `flask-jwt-extended`, passwords hashed with `bcrypt` |
| Protected routes | `@jwt_required()` decorator on every API route                      |
| Background jobs  | `APScheduler` pings all APIs every 5 minutes automatically          |
| API calls        | `requests` library with 5s timeout                                  |
| Error handling   | Classifies `Timeout`, `ConnectionError`, 4xx, and 5xx separately    |
| CRUD             | Add / delete monitored APIs, all scoped to the logged-in user       |
| Database         | SQLite with 3 tables: users, monitored_apis, ping_logs              |

---

## Project structure

```
api_graveyard/
├── app.py              ← Flask app, all routes, scheduler, ping logic
├── requirements.txt
├── graveyard.db        ← auto-created on first run
├── templates/
│   ├── index.html      ← login / register page
│   └── dashboard.html  ← main dashboard (auto-refreshes every 30s)
└── static/
    └── css/
        └── style.css
```

---

## Setup (2 minutes)

```bash
# 1. Clone / download the project folder
cd api_graveyard

# 2. Create a virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run
python app.py
```

Open http://localhost:5000 in your browser.

---

## How it works

1. **Register / Login** — creates a JWT token stored in `localStorage`
2. **Add an API** — paste any public URL (e.g. `https://httpbin.org/status/200`)
3. **Immediate ping** — the app pings it right away and shows the result
4. **Background scheduler** — pings every API every 5 minutes automatically
5. **Dashboard** — shows uptime %, avg response time, last 10 pings as colored dots

### Error classification

```
GET url (timeout=5s)
├── Timeout          → status: "dead",         error: "Request timed out after 5s"
├── ConnectionError  → status: "dead",         error: "Could not connect (unreachable)"
├── 2xx response     → status: "alive",        logs response_ms
├── 4xx response     → status: "client_error", error: "HTTP 404"
└── 5xx response     → status: "server_error", error: "HTTP 500"
```

---

## Deploy to Render (free)

1. Push to GitHub
2. Go to render.com → New Web Service → connect your repo
3. Build command: `pip install -r requirements.txt`
4. Start command: `python app.py`
5. Done — live URL in ~2 minutes

---

#

## Test URLs to add on the dashboard

| Name          | URL                                 | Expected           |
| ------------- | ----------------------------------- | ------------------ |
| HTTPBin OK    | https://httpbin.org/status/200      | alive              |
| HTTPBin 404   | https://httpbin.org/status/404      | client_error       |
| HTTPBin 500   | https://httpbin.org/status/500      | server_error       |
| Slow response | https://httpbin.org/delay/6         | dead (timeout)     |
| Bad URL       | https://this-does-not-exist-xyz.com | dead (unreachable) |
