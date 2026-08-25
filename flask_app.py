# Market Analysis Dashboard - Flask Application
# Cleaned and refactored to focus only on market analysis functionality

import os
import json
import logging
import re
import threading
import time
import hmac
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional, List, Dict, Any

from functools import wraps
from flask import Flask, request, jsonify, session, render_template, render_template_string, redirect, url_for

from werkzeug.security import check_password_hash

# CSRF protection
try:
    from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf
    _SECURITY_EXTENSIONS_AVAILABLE = True
except ImportError as _security_import_error:
    CSRFProtect = None
    CSRFError = None
    generate_csrf = None
    _SECURITY_EXTENSIONS_AVAILABLE = False
    logging.warning(
        "flask-wtf not installed (%s) — CSRF protection is DISABLED. "
        "Run: pip install flask-wtf",
        _security_import_error,
    )

from rate_limiter import limiter
from kiteconnect import KiteConnect
import instrument_cache
from common_lib import IST, get_ist_now
import configparser


# ---------------------------------------------------------------------------
# Logging Setup
# ---------------------------------------------------------------------------

class _ISTFormatter(logging.Formatter):
    """Logging formatter that stamps records in IST (UTC+5:30)."""

    def formatTime(self, record: logging.LogRecord, datefmt: Optional[str] = None) -> str:
        ist_dt = datetime.fromtimestamp(record.created, tz=IST)
        return ist_dt.strftime(datefmt or "%Y-%m-%d %H:%M:%S") + f",{record.msecs:03.0f}"


_handler = logging.StreamHandler()
_handler.setFormatter(_ISTFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler], force=True)
logging.getLogger("urllib3").setLevel(logging.WARNING)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PORT = 5010
HOST = "127.0.0.1"

base_dir = os.path.dirname(os.path.abspath(__file__))
config_path = os.path.join(base_dir, "configfile.ini")

config = configparser.ConfigParser()
config.read(config_path)

if "kite_login_details" in config:
    kite_api_key = config["kite_login_details"]["api_key"]
    kite_api_secret = config["kite_login_details"]["api_secret"]
else:
    kite_api_key = "kite_api_key"
    kite_api_secret = "kite_api_secret"
    logging.error("kite_login_details not found in configfile.ini")

if "gatekeeper" in config:
    APP_USERNAME = config["gatekeeper"]["username"]
    APP_PASSWORD = config["gatekeeper"]["password"]
else:
    APP_USERNAME = "admin"
    APP_PASSWORD = "password"
    logging.warning("gatekeeper credentials not found in configfile.ini, using defaults")


# ---------------------------------------------------------------------------
# Password Verification
# ---------------------------------------------------------------------------

_PASSWORD_HASH_PREFIXES = ("pbkdf2:", "scrypt:", "argon2")


def verify_gatekeeper_password(submitted_password: str) -> bool:
    """Verify a submitted dashboard password against the configured value."""
    if not submitted_password:
        return False
    if APP_PASSWORD.startswith(_PASSWORD_HASH_PREFIXES):
        return check_password_hash(APP_PASSWORD, submitted_password)
    logging.warning(
        "Gatekeeper password is stored in plaintext; migrate to a hash via "
        "werkzeug.security.generate_password_hash and update configfile.ini."
    )
    return hmac.compare_digest(submitted_password, APP_PASSWORD)


# ---------------------------------------------------------------------------
# Login Rate Limiting
# ---------------------------------------------------------------------------

_LOGIN_MAX_ATTEMPTS = 5
_LOGIN_LOCKOUT_SECONDS = 15 * 60
_login_attempts: dict[str, dict[str, float]] = {}
_login_attempts_lock = threading.Lock()


def _login_is_locked(client_ip: str) -> tuple[bool, int]:
    """Return whether the client IP is currently locked out."""
    now = time.time()
    with _login_attempts_lock:
        record = _login_attempts.get(client_ip)
        if not record:
            return False, 0
        if record["count"] < _LOGIN_MAX_ATTEMPTS:
            return False, 0
        unlock_at = record["last"] + _LOGIN_LOCKOUT_SECONDS
        if now >= unlock_at:
            _login_attempts.pop(client_ip, None)
            return False, 0
        return True, int(unlock_at - now)


def _record_login_failure(client_ip: str) -> None:
    """Increment the failed-attempt counter for a client IP."""
    now = time.time()
    with _login_attempts_lock:
        record = _login_attempts.get(client_ip)
        if not record or now - record["last"] > _LOGIN_LOCKOUT_SECONDS:
            _login_attempts[client_ip] = {"count": 1, "last": now}
        else:
            record["count"] += 1
            record["last"] = now


def _clear_login_failures(client_ip: str) -> None:
    """Reset the failed-attempt counter after a successful login."""
    with _login_attempts_lock:
        _login_attempts.pop(client_ip, None)


# ---------------------------------------------------------------------------
# Flask App Setup
# ---------------------------------------------------------------------------

redirect_url = f"http://{HOST}:{PORT}/login"
login_url = f"https://kite.trade/connect/login?api_key={kite_api_key}"
console_url = f"https://developers.kite.trade/apps/{kite_api_key}"

app = Flask(__name__)

# Persistent secret key
SECRET_KEY_FILE = os.path.join(base_dir, ".flask_secret")
if os.path.exists(SECRET_KEY_FILE):
    with open(SECRET_KEY_FILE, "rb") as f:
        app.secret_key = f.read()
else:
    app.secret_key = os.urandom(24)
    with open(SECRET_KEY_FILE, "wb") as f:
        f.write(app.secret_key)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
)

# CSRF Protection
if _SECURITY_EXTENSIONS_AVAILABLE and CSRFProtect is not None:
    csrf = CSRFProtect(app)
    app.config["WTF_CSRF_CHECK_DEFAULT"] = False

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        logging.warning("CSRF error: %s — request to %s", e.description, request.path)
        return jsonify({"error": "CSRF validation failed. Please refresh and try again."}), 400

# Rate limiter
limiter.init_app(app)


# ---------------------------------------------------------------------------
# Kite Session Caching
# ---------------------------------------------------------------------------

_kite_session_cache: dict[str, tuple[bool, float]] = {}
_kite_session_cache_lock = threading.Lock()
_KITE_SESSION_CACHE_TTL_SECONDS: float = 300.0


def _probe_kite_session(access_token: str) -> tuple[bool, bool]:
    """Check whether the current Kite access token is valid."""
    token_prefix = access_token[:8]

    with _kite_session_cache_lock:
        if token_prefix in _kite_session_cache:
            cached_authenticated, expires_at = _kite_session_cache[token_prefix]
            if cached_authenticated and time.monotonic() < expires_at:
                return True, False

    kite = KiteConnect(api_key=kite_api_key)
    kite.set_access_token(access_token)
    try:
        kite.profile()
        with _kite_session_cache_lock:
            _kite_session_cache[token_prefix] = (True, time.monotonic() + _KITE_SESSION_CACHE_TTL_SECONDS)
        return True, False
    except Exception as exc:
        error_msg = str(exc).lower()
        is_auth_failure = "token" in error_msg or "invalid" in error_msg or "session" in error_msg
        return False, is_auth_failure


def _get_restored_kite_token() -> Optional[str]:
    """Restore a saved Kite token from the database if available and valid."""
    saved_token = instrument_cache.get_kite_token()
    if not saved_token:
        return None
    authenticated, is_auth_failure = _probe_kite_session(saved_token)
    if authenticated:
        return saved_token
    if is_auth_failure:
        instrument_cache.delete_kite_token()
    return None


# ---------------------------------------------------------------------------
# Kite Session Management
# ---------------------------------------------------------------------------

def _set_kite_session(access_token: str):
    """Store Kite access_token in both Flask session and server-side DB."""
    session["access_token"] = access_token
    session.permanent = True
    try:
        instrument_cache.save_kite_token(access_token)
    except Exception as e:
        logging.error(f"Failed to auto-save Kite token to DB: {e}")

    import common_lib
    if hasattr(common_lib, "kite") and common_lib.kite is not None:
        common_lib.kite.set_access_token(access_token)


def get_kite_client():
    """Returns a Kite client object."""
    kite = KiteConnect(api_key=kite_api_key)
    if "access_token" in session:
        kite.set_access_token(session["access_token"])
    return kite


def get_authenticated_kite_client(data: dict) -> KiteConnect:
    """Return an authenticated KiteConnect client using data or session."""
    request_token = data.get("request_token")
    kite = KiteConnect(api_key=kite_api_key)

    if request_token:
        try:
            auth_data = kite.generate_session(request_token, api_secret=kite_api_secret)
            _set_kite_session(auth_data["access_token"])
            kite.set_access_token(auth_data["access_token"])
            logging.info("Generated fresh session with provided request_token")
        except Exception as e:
            if "access_token" in session:
                kite.set_access_token(session["access_token"])
                logging.warning(f"Failed to generate session with token, using existing session: {e}")
            else:
                raise e
    elif "access_token" in session:
        kite.set_access_token(session["access_token"])
    elif session.get("app_authenticated"):
        saved_token = _get_restored_kite_token()
        if saved_token:
            logging.info("Restoring access_token from DB in get_authenticated_kite_client")
            session["access_token"] = saved_token
            kite.set_access_token(saved_token)
        else:
            raise RuntimeError("Authentication required. Please connect Kite in the header.")
    else:
        raise RuntimeError("Authentication required. Please connect Kite in the header.")

    return kite


# ---------------------------------------------------------------------------
# Instrument DB Startup
# ---------------------------------------------------------------------------

def _startup_integrity_check() -> None:
    """Run once at startup to ensure the instruments table is never empty."""
    try:
        instrument_cache.init_db()
        restored = instrument_cache.restore_from_backup()
        if restored:
            logging.warning("[startup] instruments table was empty — restored from backup")
        else:
            stats = instrument_cache.get_db_stats()
            logging.info("[startup] instruments table OK: %d rows", stats.get("total_count", 0))
    except Exception as exc:
        logging.error("[startup] instruments integrity check failed: %s", exc)


_startup_integrity_check()


def _startup_auto_sync_if_needed() -> None:
    """Kick off a background instrument sync at boot if the table is empty."""
    try:
        stats = instrument_cache.get_db_stats()
        if stats.get("total_count", 0) > 0:
            return
    except Exception:
        return

    saved_token = instrument_cache.get_kite_token()
    if not saved_token:
        logging.info("[startup] instruments table needs sync but no stored Kite token is available yet — will sync automatically on first login.")
        return

    def _bg_sync():
        try:
            authenticated, _ = _probe_kite_session(saved_token)
            if not authenticated:
                logging.warning("[startup] saved Kite token is invalid — skipping auto-sync")
                instrument_cache.delete_kite_token()
                return
            kite = KiteConnect(api_key=kite_api_key)
            kite.set_access_token(saved_token)
            logging.info("[startup] launching background instrument sync (table was empty)")
            instrument_cache.sync_instruments(kite)
        except Exception as e:
            logging.error("[startup] background instrument sync failed: %s", e)

    threading.Thread(target=_bg_sync, daemon=True).start()


_startup_auto_sync_if_needed()


# ---------------------------------------------------------------------------
# Authentication Middleware
# ---------------------------------------------------------------------------

@app.before_request
def enforce_auth():
    """Enforce authentication for all routes except login and static."""
    if request.endpoint == "disclaimer":
        return

    if request.endpoint in ("app_login", "static", "login"):
        return
    
    # Allow session status checks and login URL without app authentication
    # These are needed for the header to display connection status
    if request.endpoint in (
        "api_session_status",
        "kite_session_status", 
        "api_get_login_url",
        "api_trading_mode",
        "establish_session",
        "csrf_token",
        "notifications_active",
    ):
        return

    if 'app_authenticated' not in session:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication required"}), 401
        return redirect(url_for('app_login', next=request.url))


# ---------------------------------------------------------------------------
# Login/Logout Routes
# ---------------------------------------------------------------------------

@app.route("/app_login", methods=["GET", "POST"])
def app_login():
    """Gatekeeper login page and form handler."""
    client_ip = request.remote_addr or "unknown"
    locked, remaining_seconds = _login_is_locked(client_ip)
    if locked:
        return render_template(
            "app_login.html",
            error=f"Too many failed attempts. Try again in {remaining_seconds // 60} minute(s).",
        ), 429

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if username == APP_USERNAME and verify_gatekeeper_password(password):
            _clear_login_failures(client_ip)
            session["app_authenticated"] = True
            session.permanent = True

            saved_token = _get_restored_kite_token()
            if saved_token:
                session["access_token"] = saved_token

            next_url = request.args.get("next") or url_for("home_page")
            return redirect(next_url)

        _record_login_failure(client_ip)
        return render_template("app_login.html", error="Invalid username or password")

    return render_template("app_login.html")


@app.route("/app_logout")
def app_logout():
    """Clear the app session and redirect to login."""
    session.clear()
    return redirect(url_for("app_login"))


@app.route("/disclaimer")
def disclaimer():
    """Render the legal disclaimer page."""
    return render_template("disclaimer.html")


# ---------------------------------------------------------------------------
# CSRF Token Route
# ---------------------------------------------------------------------------

@app.route("/api/csrf-token")
def csrf_token():
    """Return a fresh CSRF token for JavaScript fetch calls."""
    if generate_csrf is None:
        return jsonify({"csrf_token": None, "warning": "CSRF protection disabled"})
    return jsonify({"csrf_token": generate_csrf()})


# ---------------------------------------------------------------------------
# Kite OAuth Routes
# ---------------------------------------------------------------------------

index_template = """
    <div>Make sure your app with api_key - <b>{api_key}</b> has set redirect to <b>{redirect_url}</b>.</div>
    <div>If not you can set it from your <a href="{console_url}">Kite Connect developer console here</a>.</div>
    <a href="{login_url}"><h1>Login to generate access token.</h1></a>"""


@app.route("/")
def index():
    return index_template.format(
        api_key=kite_api_key,
        redirect_url=redirect_url,
        console_url=console_url,
        login_url=login_url
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    """Handle Kite OAuth callback with request_token."""
    request_token = request.args.get("request_token") or request.form.get("request_token")
    logging.info("[LOGIN] /login called via %s. request_token present: %s", request.method, bool(request_token))

    if not request_token:
        logging.warning("[LOGIN] No request_token in query params")
        return """<span style="color: red">Error while generating request token.</span><a href='/'>Try again.<a>"""

    return render_template_string("""<!DOCTYPE html>
<html><head><title>Kite Login</title></head>
<body style="background:#0f1117;color:#48bb78;font-family:sans-serif;display:flex;
             align-items:center;justify-content:center;height:100vh;margin:0">
  <div style="text-align:center">
    <div style="font-size:32px;margin-bottom:8px">&#10003;</div>
    <div style="font-size:16px">Connected to Kite</div>
    <div style="font-size:12px;color:#718096;margin-top:4px">This window will close automatically</div>
  </div>
  <script>
    var token = {{ request_token | tojson }};
    if (window.opener) {
      window.opener.postMessage({type: 'ZERODHA_TOKEN', token: token}, '*');
      setTimeout(function() { window.close(); }, 800);
    } else {
      fetch('/api/csrf-token')
        .then(function(r) { return r.json(); })
        .then(function(data) {
          var csrfToken = data && data.csrf_token ? data.csrf_token : '';
          return fetch('/api/establish_session', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrfToken},
            body: JSON.stringify({request_token: token})
          });
        })
        .then(function() { window.location.href = '/home'; })
        .catch(function() { window.location.href = '/home'; });
    }
  </script>
</body></html>""", request_token=request_token)


@app.route("/api/establish_session", methods=["POST"])
def establish_session():
    """Exchange request_token for access_token and store in session."""
    payload = request.get_json(silent=True) or {}
    request_token = payload.get("request_token", "").strip()

    if not request_token:
        return jsonify({"error": "request_token is required"}), 400

    try:
        kite = KiteConnect(api_key=kite_api_key)
        auth_data = kite.generate_session(request_token, api_secret=kite_api_secret)
        _set_kite_session(auth_data["access_token"])

        try:
            stats = instrument_cache.get_db_stats()
            if stats.get("total_count", 0) == 0:
                threading.Thread(
                    target=lambda: instrument_cache.sync_instruments(kite), daemon=True
                ).start()
        except Exception:
            pass

        return jsonify({"success": True})
    except Exception as exc:
        logging.error("establish_session failed: %s", exc)
        return jsonify({"error": str(exc)}), 400


@app.route("/api/kite_session_status")
def kite_session_status():
    """Return JSON indicating whether the Kite access_token is valid."""
    access_token = session.get("access_token")
    if not access_token:
        return jsonify({"authenticated": False, "reason": "no_token"})

    authenticated, is_auth_failure = _probe_kite_session(access_token)
    if authenticated:
        return jsonify({"authenticated": True})

    if is_auth_failure:
        session.pop("access_token", None)
        instrument_cache.delete_kite_token()
        return jsonify({"authenticated": False, "reason": "invalid_token"})

    return jsonify({"authenticated": False, "reason": "probe_failed"})


@app.route("/api/session_status")
def api_session_status():
    """Alias for kite_session_status - called by header partial."""
    return kite_session_status()


@app.route("/api/get_login_url")
def api_get_login_url():
    """Return the Kite OAuth login URL for the Connect button."""
    return jsonify({"login_url": login_url})


@app.route("/api/trading_mode")
def api_trading_mode():
    """Return whether live trading is enabled (for header badge)."""
    import common_lib
    return jsonify({"live_trading": common_lib.is_live_trading_enabled()})


# ---------------------------------------------------------------------------
# Notifications Stub (module was removed)
# ---------------------------------------------------------------------------

@app.route("/notifications/active")
def notifications_active():
    """Stub endpoint - notifications module was removed."""
    return jsonify({"notifications": []})


@app.route("/notifications/update-status", methods=["POST"])
def notifications_update_status():
    """Stub endpoint - notifications module was removed."""
    return jsonify({"ok": True})


@app.route("/notifications/page")
def notifications_page():
    """Stub endpoint - notifications module was removed."""
    return render_template_string("""<!DOCTYPE html>
<html><head><title>Notifications</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
</head>
<body style="background:#0f1117;color:#e2e8f0;font-family:sans-serif;padding:40px">
{% include '_header_partial.html' %}
<div style="max-width:800px;margin:40px auto;text-align:center">
<h2 style="color:#f6ad55">Notifications</h2>
<p style="color:#718096">Notifications module is not currently enabled.</p>
</div>
</body></html>""")


# ---------------------------------------------------------------------------
# Home Page
# ---------------------------------------------------------------------------

@app.route("/home")
def home_page() -> str:
    """Render the home page with links to all modules."""
    return render_template("home.html")


# ---------------------------------------------------------------------------
# Market Timing Helper
# ---------------------------------------------------------------------------

def get_market_timing_status() -> dict:
    """Return the current market status based on IST time."""
    now = datetime.now(IST)
    weekday = now.weekday()
    current_time = now.time()

    from datetime import time as dt_time
    market_open = dt_time(9, 15)
    market_close = dt_time(15, 30)

    if weekday >= 5:
        return {"status": "closed", "message": "Market is closed on weekends"}

    if current_time < market_open:
        return {"status": "pre-market", "message": f"Market opens at 09:15 IST"}

    if current_time > market_close:
        return {"status": "closed", "message": "Market is closed for the day"}

    return {"status": "open", "message": "Market is open"}


# ---------------------------------------------------------------------------
# Market Analysis Routes
# ---------------------------------------------------------------------------

@app.route("/market-analysis")
def market_analysis_dashboard() -> str:
    """Render the market analysis dashboard."""
    return render_template("market_analysis_dashboard.html")


@app.route("/market-analysis/option")
def market_analysis_option_detail() -> str:
    """Render the detailed option analysis view."""
    return render_template("market_analysis_option_detail.html")


@app.route("/api/market-analysis/option")
def market_analysis_option_detail_api():
    """Return the selected option snapshot and chart-ready analysis payload."""
    if "access_token" not in session:
        return jsonify({"error": "Kite session required. Please connect Kite from the app header first."}), 401

    underlying = request.args.get("underlying", "NIFTY").upper()
    option_type = request.args.get("option_type", "CE").upper()
    strike = request.args.get("strike")
    if not strike:
        return jsonify({"error": "strike required"}), 400

    try:
        from market_analysis import build_option_detail, coerce_market_analysis_payload
        import common_lib

        if underlying not in {"NIFTY", "BANKNIFTY", "SENSEX"}:
            underlying = "NIFTY"

        market_map = {
            "NIFTY": (common_lib.get_nifty_current_quote, "NIFTY 50"),
            "BANKNIFTY": (common_lib.get_bank_nifty_current_quote, "BANKNIFTY"),
            "SENSEX": (common_lib.get_sensex_current_quote, "SENSEX"),
        }
        quote_fn, _ = market_map[underlying]
        quote = quote_fn()
        spot_price = float(quote.get("last_price", 0.0) or 0.0)
        candles = []
        token = quote.get("instrument_token")
        if token:
            try:
                now = datetime.now(common_lib.IST)
                from_dt = (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
                to_dt = now.strftime("%Y-%m-%d %H:%M:%S")
                raw = common_lib.kite.historical_data(token, from_dt, to_dt, "5minute")
                candles = [
                    {
                        "timeframe": "5m",
                        "open": float(item.get("open", 0.0) or 0.0),
                        "high": float(item.get("high", 0.0) or 0.0),
                        "low": float(item.get("low", 0.0) or 0.0),
                        "close": float(item.get("close", 0.0) or 0.0),
                        "volume": float(item.get("volume", 0) or 0),
                    }
                    for item in (raw or [])[-200:]
                ]
            except Exception:
                candles = []

        segment_map = {"NIFTY": "NFO-OPT", "BANKNIFTY": "NFO-OPT", "SENSEX": "BFO-OPT"}
        expiry = None
        option_chain = []
        try:
            conn = instrument_cache.get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT DISTINCT expiry
                FROM instruments
                WHERE name = ? AND segment = ? AND expiry >= date('now')
                ORDER BY expiry ASC
                LIMIT 1
                """,
                (underlying, segment_map[underlying]),
            )
            row = cursor.fetchone()
            conn.close()
            if row:
                expiry = row["expiry"]
                option_chain = instrument_cache.get_option_chain_for_expiry(underlying, expiry)
        except Exception:
            option_chain = []

        payload = coerce_market_analysis_payload(
            market_name=market_map[underlying][1],
            spot_price=spot_price,
            candles=candles,
            option_chain=option_chain,
            gift_nifty=None,
            previous_nifty_close=spot_price,
        )
        payload["selected_option"] = build_option_detail(
            underlying=underlying,
            option_type=option_type,
            strike=float(strike),
            spot_price=spot_price,
            candles=candles,
            option_chain=option_chain,
        )
        payload["underlying"] = underlying
        payload["underlying_display"] = market_map[underlying][1]
        payload["expiry"] = expiry
        payload["chart"] = {"candles": candles}
        return jsonify(payload)
    except Exception as exc:
        logging.exception("market analysis option detail error")
        return jsonify({"error": str(exc)}), 500


@app.route("/api/market-analysis")
def market_analysis_api():
    """Return comprehensive market analysis snapshot for the dashboard.
    
    Data pipeline:
    1. Kite Authentication
    2. Live Underlying Price
    3. Instrument Master
    4. Nearest Valid Expiry
    5. ATM Calculation
    6. 3 Nearest CE + 3 Nearest PE
    7. Live Option Quotes (OI, Volume, Bid/Ask)
    8. Liquidity Calculation
    9. 5M + 15M Candles
    10. Indicators
    11. Support/Resistance
    12. Option Chain Analysis
    13. Decision Engine → CE / PE / WAIT
    """
    # Step 1: Check Kite authentication
    if "access_token" not in session:
        return jsonify({
            "error": "Kite session required",
            "error_code": "AUTH_REQUIRED",
            "error_detail": "Please connect your Kite account using the 'Connect Kite' button in the header.",
        }), 401

    try:
        from market_analysis import build_market_analysis_payload
        from options.chain_builder import build_option_chain, get_atm_strike, get_nearest_options, calculate_strike_gap
        from liquidity.calculator import calculate_liquidity_score
        from indicators.technical import calculate_indicators, calculate_pivot_points
        from analysis.decision_engine import get_market_decision
        import common_lib

        underlying = request.args.get("underlying", "NIFTY").upper()
        if underlying not in {"NIFTY", "BANKNIFTY", "SENSEX"}:
            underlying = "NIFTY"

        expiry = request.args.get("expiry")

        market_map = {
            "NIFTY": ("NSE:NIFTY 50", "NIFTY 50", 50),
            "BANKNIFTY": ("NSE:NIFTY BANK", "BANKNIFTY", 100),
            "SENSEX": ("BSE:SENSEX", "SENSEX", 100),
        }
        spot_symbol, market_name, strike_gap = market_map[underlying]

        # Check market timing
        market_timing = get_market_timing_status()
        expiries = instrument_cache.get_upcoming_expiries(underlying, 8)
        
        base_response = {
            "underlying": underlying,
            "market_name": market_name,
            "expiry": expiry or (expiries[0] if expiries else None),
            "expiries": expiries,
            "live_updated_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
        }
        
        if market_timing["status"] != "open":
            return jsonify({
                **base_response,
                "market_status": market_timing["status"],
                "market_message": market_timing["message"],
                "spot_price": 0,
                "previous_nifty_close": 0,
                "gift_nifty": None,
                "decision": {
                    "signal": "WAIT",
                    "confidence": "N/A",
                    "summary": "🟡 Market Closed",
                    "reason": market_timing["message"],
                    "confirmations": [],
                    "conflicts": ["Market not in regular session"],
                },
                "indicators": {"5m": {}, "15m": {}},
                "pivots": {},
                "nearest_options": {"CE": [], "PE": [], "atm_strike": 0},
                "option_chain": [],
                "liquidity": {"score": 0, "label": "N/A", "details": "Market closed"},
                "refresh_interval_seconds": 60,
            })

        # Step 2: Get authenticated Kite client
        kite = get_kite_client()
        
        # Step 2: Fetch live spot price
        try:
            quote = kite.quote(spot_symbol)
            quote_data = quote.get(spot_symbol, {})
            spot_price = float(quote_data.get("last_price", 0) or 0)
            previous_close = float(quote_data.get("ohlc", {}).get("close", spot_price) or spot_price)
            instrument_token = quote_data.get("instrument_token")
            
            if spot_price <= 0:
                return jsonify({
                    **base_response,
                    "market_status": "open",
                    "error": "Unable to fetch live spot price",
                    "error_code": "SPOT_PRICE_UNAVAILABLE",
                    "error_detail": f"Kite returned no price for {spot_symbol}. The API may be temporarily unavailable.",
                    "spot_price": 0,
                    "decision": {"signal": "WAIT", "confidence": "N/A", "reason": "Spot price unavailable"},
                }), 200
        except Exception as exc:
            logging.warning("Failed to fetch spot price for %s: %s", spot_symbol, exc)
            return jsonify({
                **base_response,
                "error": "Spot price fetch failed",
                "error_code": "KITE_API_ERROR",
                "error_detail": str(exc),
            }), 200

        # Step 3: Fetch GIFT NIFTY for opening bias (NIFTY only)
        gift_nifty = None
        if underlying == "NIFTY":
            try:
                gift_quote = kite.quote("NSE:NIFTY GS")
                gift_data = gift_quote.get("NSE:NIFTY GS", {})
                gift_nifty = float(gift_data.get("last_price", 0) or 0)
            except Exception:
                pass

        # Step 4: Get expiry
        if not expiry:
            expiry = expiries[0] if expiries else None
        
        if not expiry:
            return jsonify({
                **base_response,
                "market_status": "open",
                "spot_price": spot_price,
                "previous_nifty_close": previous_close,
                "error": "No expiry dates available",
                "error_code": "NO_EXPIRY",
                "error_detail": f"No option expiries found for {underlying}. Please sync instruments first.",
                "decision": {"signal": "WAIT", "confidence": "N/A", "reason": "No expiry available"},
            }), 200

        # Step 5: Calculate ATM strike
        atm_strike = get_atm_strike(spot_price, strike_gap)
        
        # Step 6 & 7: Get option chain with live quotes
        try:
            raw_chain = instrument_cache.get_option_chain_for_expiry(underlying, expiry)
            
            if not raw_chain:
                return jsonify({
                    **base_response,
                    "market_status": "open",
                    "spot_price": spot_price,
                    "previous_nifty_close": previous_close,
                    "atm_strike": atm_strike,
                    "error": "Option chain unavailable",
                    "error_code": "NO_INSTRUMENTS",
                    "error_detail": f"No instruments found for {underlying} expiry {expiry}. Try syncing instruments.",
                    "decision": {"signal": "WAIT", "confidence": "N/A", "reason": "Option chain unavailable"},
                }), 200
            
            # Filter to nearby strikes (ATM ± 10 strikes)
            nearby_strikes = set()
            for i in range(-10, 11):
                nearby_strikes.add(atm_strike + i * strike_gap)
            
            filtered_chain = [inst for inst in raw_chain if inst.get("strike") in nearby_strikes]
            
            # Fetch live quotes for the filtered chain
            enriched_chain = build_option_chain(kite, underlying, expiry, filtered_chain)
            
        except Exception as exc:
            logging.warning("Option chain build failed: %s", exc)
            enriched_chain = []

        # Step 8: Get nearest options with liquidity scores
        nearest_options = get_nearest_options(enriched_chain, spot_price, strike_gap, count=3)
        
        # Add liquidity scores to each option
        for opt_type in ["CE", "PE"]:
            for opt in nearest_options.get(opt_type, []):
                liq = calculate_liquidity_score(
                    volume=opt.get("volume", 0),
                    oi=opt.get("oi", 0),
                    bid=opt.get("bid", 0),
                    ask=opt.get("ask", 0),
                    ltp=opt.get("ltp", 0),
                    bid_qty=opt.get("bid_qty", 0),
                    ask_qty=opt.get("ask_qty", 0),
                )
                opt["liquidity_score"] = liq.get("score", 0)
                opt["liquidity_label"] = liq.get("label", "")
        
        # Calculate overall liquidity (from ATM CE)
        atm_ce = next((o for o in nearest_options.get("CE", []) if o.get("strike") == atm_strike), None)
        if atm_ce:
            overall_liquidity = calculate_liquidity_score(
                volume=atm_ce.get("volume", 0),
                oi=atm_ce.get("oi", 0),
                bid=atm_ce.get("bid", 0),
                ask=atm_ce.get("ask", 0),
                ltp=atm_ce.get("ltp", 0),
                bid_qty=atm_ce.get("bid_qty", 0),
                ask_qty=atm_ce.get("ask_qty", 0),
            )
        else:
            overall_liquidity = {"score": 0, "label": "N/A", "details": "ATM CE not found"}

        # Step 9: Fetch candles for indicators (5m and 15m)
        candles_5m = []
        candles_15m = []
        
        if instrument_token:
            try:
                now = datetime.now(IST)
                from_dt = (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
                to_dt = now.strftime("%Y-%m-%d %H:%M:%S")
                
                # Fetch 5-minute candles
                raw_5m = kite.historical_data(instrument_token, from_dt, to_dt, "5minute")
                candles_5m = [
                    {"open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"], "volume": c["volume"]}
                    for c in (raw_5m or [])[-100:]
                ]
                
                # Fetch 15-minute candles
                raw_15m = kite.historical_data(instrument_token, from_dt, to_dt, "15minute")
                candles_15m = [
                    {"open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"], "volume": c["volume"]}
                    for c in (raw_15m or [])[-50:]
                ]
            except Exception as exc:
                logging.warning("Failed to fetch historical candles: %s", exc)

        # Step 10: Calculate indicators
        indicators_5m = calculate_indicators(candles_5m, spot_price) if candles_5m else {}
        indicators_15m = calculate_indicators(candles_15m, spot_price) if candles_15m else {}
        
        # Step 11: Calculate pivot points
        pivots = calculate_pivot_points(candles_15m) if candles_15m else {}
        
        # Step 12 & 13: Run decision engine
        try:
            decision = get_market_decision(
                spot_price=spot_price,
                candles_5m=candles_5m,
                candles_15m=candles_15m,
                option_chain=enriched_chain,
                atm_strike=atm_strike,
                indicators_5m=indicators_5m,
                indicators_15m=indicators_15m,
            )
        except Exception as exc:
            logging.warning("Decision engine failed: %s", exc)
            decision = {
                "signal": "WAIT",
                "confidence": "Low",
                "summary": "🟡 Analysis incomplete",
                "reason": f"Decision engine error: {exc}",
                "confirmations": [],
                "conflicts": [str(exc)],
            }

        # Mark ATM row in option chain
        for row in enriched_chain:
            row["is_atm"] = row.get("strike") == atm_strike

        # Build response
        return jsonify({
            **base_response,
            "market_status": "open",
            "market_message": "Market is open. Live data available.",
            "spot_price": spot_price,
            "previous_nifty_close": previous_close,
            "gift_nifty": gift_nifty,
            "atm_strike": atm_strike,
            "decision": decision,
            "indicators": {
                "5m": indicators_5m,
                "15m": indicators_15m,
            },
            "pivots": pivots,
            "nearest_options": nearest_options,
            "option_chain": enriched_chain[:11],  # ATM ± 5 strikes
            "liquidity": overall_liquidity,
            "refresh_interval_seconds": 15,
        })
        
    except Exception as exc:
        logging.exception("market analysis endpoint error")
        return jsonify({
            "error": "Internal server error",
            "error_code": "SERVER_ERROR",
            "error_detail": str(exc),
        }), 500


# ---------------------------------------------------------------------------
# Admin Instruments Routes
# ---------------------------------------------------------------------------

INSTRUMENTS_MAP = {}


def get_instrument_lookup(kite):
    """Get or load the instrument lookup map."""
    global INSTRUMENTS_MAP
    if not INSTRUMENTS_MAP:
        INSTRUMENTS_MAP = instrument_cache.get_all_fut_opt_instruments_by_symbol()
        logging.info(f"Loaded {len(INSTRUMENTS_MAP)} F&O instruments into memory map")
    return INSTRUMENTS_MAP


@app.route("/admin/instruments")
def admin_instruments():
    """Diagnostic page for instrument database."""
    stats = instrument_cache.get_db_stats()
    return render_template("admin_instruments.html", stats=stats)


@app.route("/admin/instruments/clear", methods=["POST"])
def admin_instruments_clear():
    """Wipes the instrument database for testing."""
    instrument_cache.clear_db()
    global INSTRUMENTS_MAP
    INSTRUMENTS_MAP = {}
    return redirect(url_for('admin_instruments'))


@app.route("/api/sync_instruments", methods=["POST"])
@limiter.limit("10 per minute")
def sync_instruments_route():
    """Manually trigger instrument sync from Zerodha."""
    try:
        kite = get_kite_client()
        if not session.get("access_token"):
            return jsonify({"success": False, "error": "No active session. Please login first."}), 401

        logging.info("Manual instrument sync triggered...")
        success = instrument_cache.sync_instruments(kite)

        if success:
            global INSTRUMENTS_MAP
            INSTRUMENTS_MAP.clear()
            return jsonify({"success": True, "message": "Instruments synced successfully."})
        else:
            return jsonify({"success": False, "error": "Sync failed. Check logs."}), 500

    except Exception as e:
        logging.error(f"Error in manual sync: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


# ---------------------------------------------------------------------------
# Utility API Routes
# ---------------------------------------------------------------------------

@app.route("/holdings.json")
def holdings():
    kite = get_kite_client()
    return jsonify(holdings=kite.holdings())


@app.route("/orders.json")
def orders():
    kite = get_kite_client()
    return jsonify(orders=kite.orders())


# ---------------------------------------------------------------------------
# Server Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from waitress import serve
    print(login_url)
    print("-" * 25)
    logging.info("Starting server: http://%s:%s", HOST, PORT)
    serve(app, host=HOST, port=PORT, threads=8)
