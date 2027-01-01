"""Kalam Pay Gateway - app-controlled UPI payment links.

Everything (settings, orders, API, confirmation) lives in the Android app.
The website only shows the customer payment page: QR + exact amount +
countdown, then Payment Success after the app verifies the payment by
SMS/notification and securely tells this server. No website register,
login, dashboard or Gmail setup. Payments go directly to the UPI ID
saved in the app. Not affiliated with FamPay or Google.
"""
import base64, csv, hashlib, hmac, io, imaplib, json, os, re, secrets, threading, time, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email import message_from_bytes
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, func, inspect, text
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
import qrcode

APP_NAME = os.getenv("APP_NAME", "Kalam Pay Gateway")
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./kalam_pay.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
EMBEDDED_WORKER = os.getenv("EMBEDDED_WORKER", "1") == "1"
WORKER_INTERVAL = int(os.getenv("WORKER_INTERVAL_SECONDS", "20"))

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()

def utcnow(): return datetime.now(timezone.utc).replace(tzinfo=None)
def iso(dt): return (dt.isoformat() + "Z") if dt else None
def paise_to_str(p): return f"{p//100}.{p%100:02d}"

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    username = Column(String(60), unique=True, nullable=False, index=True)
    email = Column(String(200), unique=True, nullable=False, index=True)
    password_hash = Column(String(300), nullable=False)
    is_admin = Column(Boolean, default=False)
    is_disabled = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utcnow)

class WalletSettings(Base):
    __tablename__ = "wallet_settings"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    upi_id = Column(String(120), default="")
    payee_name = Column(String(120), default="")
    gmail_address = Column(String(200), default="")
    gmail_app_password_enc = Column(Text, default="")
    auto_verify_enabled = Column(Boolean, default=False)
    webhook_url = Column(String(500), default="")
    webhook_secret_enc = Column(Text, default="")
    order_expiry_minutes = Column(Integer, default=15)
    gmail_last_checked_at = Column(DateTime, nullable=True)
    gmail_last_error = Column(String(300), default="")
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

class ApiKey(Base):
    __tablename__ = "api_keys"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(80), default="Default")
    key_hash = Column(String(80), unique=True, nullable=False, index=True)
    key_prefix = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=utcnow)
    last_used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)

class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key", name="uq_order_idem"),)
    id = Column(String(60), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    amount_paise = Column(Integer, nullable=False)
    payable_paise = Column(Integer, nullable=False, index=True)
    status = Column(String(20), default="PENDING", index=True)  # PENDING SUCCESS EXPIRED FAILED
    customer_name = Column(String(120), default="")
    customer_email = Column(String(200), default="")
    redirect_url = Column(String(500), default="")
    webhook_url = Column(String(500), default="")
    note = Column(String(200), default="")
    reference = Column(String(120), default="")
    idempotency_key = Column(String(120), nullable=True)
    upi_id_snapshot = Column(String(120), default="")
    payee_name_snapshot = Column(String(120), default="")
    utr = Column(String(40), default="", index=True)
    payer_name = Column(String(160), default="")
    verification_source = Column(String(60), default="")
    matched_email_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    expires_at = Column(DateTime, nullable=False)
    paid_at = Column(DateTime, nullable=True)
    # App-only flow (additive): which app account owns this order and where
    # it came from: "website" (app-created pay link) or "api" (other website).
    app_account_id = Column(String(100), nullable=True, index=True)
    source = Column(String(20), default="")

class AppAccount(Base):
    """One Android app installation. Only hashes of its secret/API key are
    stored; the raw values never leave the phone except over TLS to register."""
    __tablename__ = "app_accounts"
    id = Column(String(100), primary_key=True)          # app-generated id
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    secret_hash = Column(String(80), nullable=False)
    api_key_hash = Column(String(80), unique=True, nullable=False, index=True)
    upi_id = Column(String(120), default="")
    payee_name = Column(String(120), default="")
    # Payment-page customization, set only from the app (additive).
    brand_name = Column(String(120), default="")
    theme_color = Column(String(20), default="")       # #RRGGBB or ""
    success_message = Column(String(200), default="")
    logo_mime = Column(String(40), default="")
    logo_b64 = Column(Text, default="")                 # small logo, base64
    created_at = Column(DateTime, default=utcnow)
    last_seen_at = Column(DateTime, default=utcnow)

class ProcessedEmail(Base):
    __tablename__ = "processed_emails"
    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="uq_processed_email"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    dedupe_key = Column(String(200), nullable=False)
    utr = Column(String(40), default="", index=True)
    amount_paise = Column(Integer, nullable=True)
    result = Column(String(40), default="")
    order_id = Column(String(60), default="")
    email_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow)

class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id = Column(String(60), default="", index=True)
    event = Column(String(60), nullable=False)
    url = Column(String(500), nullable=False)
    payload = Column(Text, nullable=False)
    signature = Column(String(100), default="")
    status = Column(String(20), default="PENDING", index=True)  # PENDING DELIVERED FAILED
    attempts = Column(Integer, default=0)
    last_status_code = Column(Integer, nullable=True)
    last_error = Column(String(300), default="")
    next_retry_at = Column(DateTime, default=utcnow)
    created_at = Column(DateTime, default=utcnow)
    delivered_at = Column(DateTime, nullable=True)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=True, index=True)
    action = Column(String(80), nullable=False)
    detail = Column(String(300), default="")
    created_at = Column(DateTime, default=utcnow)

class RunnerClaim(Base):
    __tablename__ = "runner_claim"
    id = Column(Integer, primary_key=True)
    owner = Column(String(80), default="")
    heartbeat_at = Column(DateTime, nullable=True)

Base.metadata.create_all(engine)

def _additive_migrations():
    """Add new columns to existing tables without touching existing data."""
    insp = inspect(engine)
    if "orders" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("orders")}
        with engine.begin() as conn:
            if "app_account_id" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN app_account_id VARCHAR(100)"))
            if "source" not in cols:
                conn.execute(text("ALTER TABLE orders ADD COLUMN source VARCHAR(20) DEFAULT ''"))
    if "app_accounts" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("app_accounts")}
        with engine.begin() as conn:
            for col, ddl in (
                    ("brand_name", "VARCHAR(120) DEFAULT ''"),
                    ("theme_color", "VARCHAR(20) DEFAULT ''"),
                    ("success_message", "VARCHAR(200) DEFAULT ''"),
                    ("logo_mime", "VARCHAR(40) DEFAULT ''"),
                    ("logo_b64", "TEXT DEFAULT ''")):
                if col not in cols:
                    conn.execute(text(f"ALTER TABLE app_accounts ADD COLUMN {col} {ddl}"))

_additive_migrations()

# ---------- crypto / auth helpers ----------
_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(SECRET_KEY.encode()).digest()))
def encrypt_text(s): return _fernet.encrypt(s.encode()).decode() if s else ""
def decrypt_text(s):
    if not s: return ""
    try: return _fernet.decrypt(s.encode()).decode()
    except InvalidToken: return ""

def hash_password(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"
def verify_password(pw, stored):
    try:
        _, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt_b64), 200_000)
        return hmac.compare_digest(base64.b64encode(dk).decode(), dk_b64)
    except Exception: return False

def b64url(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def make_token(user):
    header = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = b64url(json.dumps({"sub": user.id, "exp": int(time.time()) + 7*24*3600}).encode())
    sig = b64url(hmac.new(SECRET_KEY.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"
def parse_token(token):
    try:
        header, payload, sig = token.split(".")
        expect = b64url(hmac.new(SECRET_KEY.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expect): return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["exp"] < time.time(): return None
        return int(data["sub"])
    except Exception: return None

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

def audit(db, user_id, action, detail=""):
    db.add(AuditLog(user_id=user_id, action=action, detail=detail[:300]))

def current_user(request: Request, db=Depends(get_db)):
    auth = request.headers.get("authorization", "")
    uid = parse_token(auth[7:]) if auth.startswith("Bearer ") else None
    user = db.get(User, uid) if uid else None
    if not user: raise HTTPException(401, "Login required")
    if user.is_disabled: raise HTTPException(403, "Account disabled")
    return user

def admin_user(user=Depends(current_user)):
    if not user.is_admin: raise HTTPException(403, "Admin only")
    return user

def get_settings(db, user_id):
    s = db.query(WalletSettings).filter_by(user_id=user_id).first()
    if not s:
        s = WalletSettings(user_id=user_id, webhook_secret_enc=encrypt_text("whsec_" + secrets.token_urlsafe(24)))
        db.add(s); db.commit(); db.refresh(s)
    return s

def user_public(u):
    return {"id": u.id, "name": u.name, "username": u.username, "email": u.email,
            "is_admin": bool(u.is_admin), "is_disabled": bool(u.is_disabled), "created_at": iso(u.created_at)}

def settings_public(s):
    return {"upi_id": s.upi_id or "", "payee_name": s.payee_name or "",
            "gmail_address": s.gmail_address or "",
            "gmail_connected": bool(s.gmail_app_password_enc),
            "auto_verify_enabled": bool(s.auto_verify_enabled),
            "webhook_url": s.webhook_url or "", "webhook_secret_set": bool(s.webhook_secret_enc),
            "order_expiry_minutes": s.order_expiry_minutes or 15,
            "gmail_last_checked_at": iso(s.gmail_last_checked_at), "gmail_last_error": s.gmail_last_error or ""}

# ---------- rate limiting (in-memory, per instance) ----------
_hits = {}
def rate_limit(request, bucket, limit, window=60):
    # Behind Render's proxy request.client.host may be the proxy for
    # everyone; prefer the first X-Forwarded-For hop + app id so one
    # customer's polling cannot starve another's mark-success.
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = fwd or (request.client.host if request.client else "unknown")
    subject = request.headers.get("x-app-id", "") or ip
    key = (bucket, subject); now = time.time()
    lst = [t for t in _hits.get(key, []) if now - t < window]
    if len(lst) >= limit: raise HTTPException(429, "Too many requests, please wait")
    lst.append(now); _hits[key] = lst

def valid_url(u, required=False):
    if not u: return not required
    p = urlparse(u)
    return p.scheme in ("http", "https") and bool(p.netloc) and len(u) <= 500

def parse_amount_paise(amount):
    try: d = Decimal(str(amount))
    except (InvalidOperation, ValueError): raise HTTPException(422, "Invalid amount")
    if d < Decimal("1") or d > Decimal("100000"): raise HTTPException(422, "Amount must be between 1 and 100000")
    paise = int((d * 100).to_integral_value())
    if Decimal(paise) != d * 100: raise HTTPException(422, "Amount can have at most 2 decimal places")
    return paise

def base_url(request=None):
    if PUBLIC_BASE_URL: return PUBLIC_BASE_URL
    if request is not None: return str(request.base_url).rstrip("/")
    return ""

def upi_intent(order):
    return (f"upi://pay?pa={quote(order.upi_id_snapshot)}&pn={quote(order.payee_name_snapshot or 'Payee')}"
            f"&am={paise_to_str(order.payable_paise)}&cu=INR&tn={quote(order.id)}")

def order_public(order, request=None, detail=False):
    b = base_url(request)
    d = {"success": True, "order_id": order.id, "amount": float(paise_to_str(order.amount_paise)),
         "payable_amount": float(paise_to_str(order.payable_paise)), "status": order.status,
         "payment_url": f"{b}/pay/{order.id}", "qr_code_url": f"{b}/api/pay/{order.id}/qr.png",
         "upi_intent": upi_intent(order), "expires_at": iso(order.expires_at), "created_at": iso(order.created_at),
         "paid_at": iso(order.paid_at), "utr": order.utr or None, "note": order.note or "",
         "title": order.note or "", "source": getattr(order, "source", "") or "",
         "reference": order.reference or ""}
    if detail:
        d.update({"customer_name": order.customer_name, "customer_email": order.customer_email,
                  "redirect_url": order.redirect_url, "webhook_url": order.webhook_url,
                  "payer_name": order.payer_name, "verification_source": order.verification_source,
                  "matched_email_at": iso(order.matched_email_at)})
    return d

# ---------- email parsing (conservative) ----------
AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.I)
UTR_RE = re.compile(r"\b(?:utr|rrn|ref(?:erence)?(?:\s*(?:no|number|id))?|transaction\s*id|txn\s*id)[:\s#]*([0-9]{6,22}|[A-Z0-9]{10,22})\b", re.I)
CREDIT_WORDS = ("credited", "received", "credit", "added to your", "payment received", "money received", "deposited")
DEBIT_WORDS = ("debited", "debit", "paid to", "sent to", "withdrawn", "payment of ₹", "you paid")

def parse_payment_email(subject, body):
    """Return {amount_paise, utr, payer_name} or None. Never guesses."""
    text = f"{subject or ''}\n{body or ''}"
    low = text.lower()
    if not any(w in low for w in CREDIT_WORDS): return None
    if any(w in low for w in ("debited", "withdrawn", "you paid", "sent to")) and "credited" not in low and "received" not in low:
        return None
    amounts = []
    for m in AMOUNT_RE.finditer(text):
        try:
            paise = int((Decimal(m.group(1).replace(",", "")) * 100).to_integral_value())
            if paise > 0: amounts.append(paise)
        except InvalidOperation: pass
    unique_amounts = sorted(set(amounts))
    if len(unique_amounts) != 1: return None  # ambiguous -> no match
    utr = ""
    m = UTR_RE.search(text)
    if m: utr = m.group(1).strip()
    payer = ""
    m = re.search(r"\bfrom\s+([A-Za-z][A-Za-z .]{1,60}?)(?:\s+via|\s+on|\s+using|\.|,|\n|$)", text)
    if m: payer = m.group(1).strip()
    return {"amount_paise": unique_amounts[0], "utr": utr, "payer_name": payer}

def enqueue_webhook(db, order, event):
    settings = get_settings(db, order.user_id)
    url = order.webhook_url or settings.webhook_url
    if not url: return None
    payload = {"event": event, "order_id": order.id, "status": order.status,
               "amount": float(paise_to_str(order.amount_paise)),
               "payable_amount": float(paise_to_str(order.payable_paise)),
               "utr": order.utr or None, "reference": order.reference or "",
               "note": order.note or "", "customer_name": order.customer_name,
               "customer_email": order.customer_email, "paid_at": iso(order.paid_at),
               "expires_at": iso(order.expires_at), "timestamp": iso(utcnow())}
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    secret = decrypt_text(settings.webhook_secret_enc)
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest() if secret else ""
    delivery = WebhookDelivery(user_id=order.user_id, order_id=order.id, event=event, url=url,
                               payload=body, signature=sig, next_retry_at=utcnow())
    db.add(delivery)
    return delivery

def mark_order_success(db, order, utr="", payer_name="", source="gmail", email_at=None):
    if order.status == "SUCCESS": return False
    updated = (db.query(Order)
               .filter(Order.id == order.id, Order.status != "SUCCESS")
               .update({"status": "SUCCESS", "paid_at": utcnow(),
                        "utr": utr or order.utr or "",
                        "payer_name": payer_name or order.payer_name or "",
                        "verification_source": source,
                        "matched_email_at": email_at},
                       synchronize_session=False))
    if not updated:
        db.expire_all(); return False
    db.expire_all()
    order = db.get(Order, order.id)
    enqueue_webhook(db, order, "payment.success")
    return True

def process_parsed_email(db, user_id, parsed, dedupe_key, email_at=None):
    """Match a parsed credit email to exactly one order. Returns result string."""
    email_at = email_at or utcnow()
    if db.query(ProcessedEmail).filter_by(user_id=user_id, dedupe_key=dedupe_key).first():
        return "duplicate_email"
    utr = parsed.get("utr") or ""
    result, matched = "no_match", None
    if utr and db.query(Order).filter(Order.user_id == user_id, Order.utr == utr, Order.status == "SUCCESS").first():
        result = "duplicate_utr"
    else:
        candidates = []
        orders = db.query(Order).filter(Order.user_id == user_id,
                                        Order.payable_paise == parsed["amount_paise"],
                                        Order.status.in_(["PENDING", "EXPIRED"])).all()
        for o in orders:
            if o.created_at - timedelta(minutes=2) <= email_at <= o.expires_at + timedelta(minutes=15):
                if o.status == "PENDING" or utcnow() <= o.expires_at + timedelta(minutes=60):
                    candidates.append(o)
        if len(candidates) == 1:
            matched = candidates[0]
            if mark_order_success(db, matched, utr, parsed.get("payer_name", ""), "gmail", email_at):
                result = "matched"
        elif len(candidates) > 1:
            result = "ambiguous"
    db.add(ProcessedEmail(user_id=user_id, dedupe_key=dedupe_key, utr=utr,
                          amount_paise=parsed["amount_paise"], result=result,
                          order_id=matched.id if matched else "", email_at=email_at))
    db.commit()
    return result

def expire_orders(db):
    """Expire PENDING orders atomically: the status guard in the UPDATE
    means a concurrent mark-success can never be overwritten back to
    EXPIRED (that race stranded paid pages on Payment Expired)."""
    now = utcnow(); count = 0
    ids = [row[0] for row in db.query(Order.id).filter(
        Order.status == "PENDING", Order.expires_at < now).all()]
    for oid in ids:
        updated = (db.query(Order)
                   .filter(Order.id == oid, Order.status == "PENDING")
                   .update({"status": "EXPIRED"}, synchronize_session=False))
        if updated:
            db.expire_all()
            o = db.get(Order, oid)
            if o and o.status == "EXPIRED":
                enqueue_webhook(db, o, "payment.expired"); count += 1
    if count: db.commit()
    return count

def send_webhook_http(url, body, signature, event):
    req = urllib.request.Request(url, data=body.encode(), method="POST", headers={
        "Content-Type": "application/json", "X-KalamPay-Event": event,
        "X-KalamPay-Signature": f"sha256={signature}", "X-KalamPay-Timestamp": str(int(time.time())),
        "User-Agent": "KalamPayGateway/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp: return resp.status, ""
    except urllib.error.HTTPError as e: return e.code, f"HTTP {e.code}"
    except Exception as e: return None, type(e).__name__

def deliver_due_webhooks(db, limit=20):
    now = utcnow(); done = 0
    due = (db.query(WebhookDelivery).filter(WebhookDelivery.status == "PENDING",
           WebhookDelivery.next_retry_at <= now).order_by(WebhookDelivery.id).limit(limit).all())
    for d in due:
        code, err = send_webhook_http(d.url, d.payload, d.signature, d.event)
        d.attempts += 1; d.last_status_code = code; d.last_error = err
        if code and 200 <= code < 300:
            d.status = "DELIVERED"; d.delivered_at = utcnow()
        elif d.attempts >= 5:
            d.status = "FAILED"
        else:
            d.next_retry_at = utcnow() + timedelta(seconds=min(3600, 30 * (2 ** d.attempts)))
        done += 1
    if done: db.commit()
    return done

# ---------- Gmail IMAP ----------
def imap_connect(gmail, app_password):
    conn = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=20)
    conn.login(gmail, app_password.replace(" ", ""))
    return conn

def email_text(msg):
    parts = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                try: parts.append(part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore"))
                except Exception: pass
    else:
        try:
            payload = msg.get_payload(decode=True)
            if payload: parts.append(payload.decode(msg.get_content_charset() or "utf-8", "ignore"))
        except Exception: pass
    return "\n".join(parts)[:20000]

def poll_user_gmail(db, settings):
    gmail = settings.gmail_address; pw = decrypt_text(settings.gmail_app_password_enc)
    if not gmail or not pw: return 0
    matched = 0
    conn = imap_connect(gmail, pw)
    try:
        conn.select("INBOX", readonly=True)
        since = (utcnow() - timedelta(days=2)).strftime("%d-%b-%Y")
        status, data = conn.search(None, f'(SINCE "{since}")')
        if status != "OK": return 0
        ids = data[0].split()[-50:]
        for msg_id in ids:
            status, fetched = conn.fetch(msg_id, "(BODY.PEEK[])")
            if status != "OK" or not fetched or not isinstance(fetched[0], tuple): continue
            msg = message_from_bytes(fetched[0][1])
            subject = msg.get("Subject", "")
            parsed = parse_payment_email(subject, email_text(msg))
            if not parsed: continue
            try:
                email_at = parsedate_to_datetime(msg.get("Date"))
                if email_at.tzinfo: email_at = email_at.astimezone(timezone.utc).replace(tzinfo=None)
            except Exception: email_at = utcnow()
            dedupe = (msg.get("Message-ID") or "").strip() or hashlib.sha256(
                f"{settings.user_id}|{msg_id.decode()}|{email_at}|{parsed['amount_paise']}|{parsed['utr']}".encode()).hexdigest()
            if process_parsed_email(db, settings.user_id, parsed, dedupe[:200], email_at) == "matched":
                matched += 1
        settings.gmail_last_checked_at = utcnow(); settings.gmail_last_error = ""; db.commit()
    finally:
        try: conn.logout()
        except Exception: pass
    return matched

# ---------- worker (single-runner claim; web fallback + separate worker) ----------
RUNNER_ID = secrets.token_hex(8)
def try_claim(db):
    claim = db.get(RunnerClaim, 1)
    if not claim:
        claim = RunnerClaim(id=1, owner="", heartbeat_at=None); db.add(claim); db.commit()
    now = utcnow()
    fresh = claim.heartbeat_at and (now - claim.heartbeat_at).total_seconds() < 90
    if claim.owner == RUNNER_ID or not fresh:
        claim.owner = RUNNER_ID; claim.heartbeat_at = now; db.commit(); return True
    return False

def run_worker_cycle():
    db = SessionLocal()
    try:
        if not try_claim(db): return {"skipped": True}
        matched = 0
        # App-only flow: verification happens in the Android app (SMS /
        # notification). Gmail polling stays OFF unless explicitly enabled.
        enabled = (db.query(WalletSettings).filter_by(auto_verify_enabled=True).all()
                   if os.getenv("ENABLE_GMAIL_WORKER") == "1" else [])
        for s in enabled:
            if not s.gmail_app_password_enc: continue
            user = db.get(User, s.user_id)
            if not user or user.is_disabled: continue
            try: matched += poll_user_gmail(db, s)
            except Exception as e:
                s.gmail_last_error = type(e).__name__; s.gmail_last_checked_at = utcnow(); db.commit()
        expired = expire_orders(db)
        delivered = deliver_due_webhooks(db)
        claim = db.get(RunnerClaim, 1)
        if claim and claim.owner == RUNNER_ID:
            claim.heartbeat_at = utcnow(); db.commit()
        return {"matched": matched, "expired": expired, "webhooks": delivered}
    finally: db.close()

def worker_loop():
    while True:
        try: run_worker_cycle()
        except Exception: pass
        time.sleep(WORKER_INTERVAL)

# ---------- FastAPI app ----------
app = FastAPI(title=APP_NAME)
app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",")],
                   allow_methods=["*"], allow_headers=["*"])

@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    path = request.url.path
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif path.startswith("/download"):
        resp.headers["Cache-Control"] = "public, max-age=3600"
    elif path.startswith("/assets/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        # index.html must never be heuristically cached, or phones keep
        # running an old payment-page bundle after a deploy.
        resp.headers["Cache-Control"] = "no-cache"
    return resp

LEGACY_BLOCKED_PREFIXES = ("/api/auth/", "/api/settings", "/api/api-keys",
                           "/api/dashboard", "/api/test-order", "/api/webhooks",
                           "/api/audit", "/api/admin/")

@app.middleware("http")
async def app_only_guard(request, call_next):
    path = request.url.path
    if path.startswith(LEGACY_BLOCKED_PREFIXES) or path in ("/api/orders", "/api/orders/export.csv"):
        return JSONResponse(
            {"detail": "Website dashboard removed. Everything is in the "
                       "Kalam Pay Gateway app; this website only shows payment pages."},
            status_code=410)
    return await call_next(request)

@app.on_event("startup")
def startup():
    Base.metadata.create_all(engine)
    if os.getenv("ENABLE_LEGACY_ADMIN") == "1" and ADMIN_EMAIL and ADMIN_PASSWORD:
        db = SessionLocal()
        try:
            admin = db.query(User).filter_by(email=ADMIN_EMAIL).first()
            if not admin:
                admin = User(name="Admin", username=ADMIN_EMAIL.split("@")[0][:50], email=ADMIN_EMAIL,
                             password_hash=hash_password(ADMIN_PASSWORD), is_admin=True)
                db.add(admin); db.commit(); get_settings(db, admin.id)
            elif not admin.is_admin:
                admin.is_admin = True; db.commit()
        finally: db.close()
    if EMBEDDED_WORKER and os.getenv("DISABLE_EMBEDDED_WORKER") != "1":
        threading.Thread(target=worker_loop, daemon=True).start()

# ---------- hosted Android APK (homepage Download APK button) ----------
# Stored base64 in backend/apk/ because the GitHub snapshot push carries
# UTF-8 text only. Update with: python3 tools/update_apk.py <apk> \
#   --version-name X.Y --version-code N   (see README)
APK_DIR = os.path.join(os.path.dirname(__file__), "apk")
_apk_cache = {}

def _hosted_apk():
    """(metadata dict, apk bytes) or (None, None) if not present."""
    if "meta" not in _apk_cache:
        try:
            with open(os.path.join(APK_DIR, "apk.json")) as f:
                meta = json.load(f)
            with open(os.path.join(APK_DIR, "kalam-pay-gateway.apk.b64")) as f:
                data = base64.b64decode(f.read())
            if len(data) != meta["size_bytes"] or \
                    hashlib.sha256(data).hexdigest() != meta["sha256"]:
                raise ValueError("hosted APK does not match apk.json")
            _apk_cache["meta"], _apk_cache["data"] = meta, data
        except Exception:
            _apk_cache["meta"], _apk_cache["data"] = None, None
    return _apk_cache["meta"], _apk_cache["data"]

@app.get("/api/health")
def health():
    meta, _ = _hosted_apk()
    return {"ok": True, "app": APP_NAME, "mode": "app-only-payment-page",
            "version": "2.5", "apk_version": meta["version_name"] if meta else None}

@app.get("/api/app-info")
def app_info():
    meta, _ = _hosted_apk()
    if not meta:
        raise HTTPException(404, "APK not available")
    return {"app": APP_NAME, "version_name": meta["version_name"],
            "version_code": meta["version_code"], "filename": meta["filename"],
            "size_bytes": meta["size_bytes"], "sha256": meta["sha256"],
            "download_url": "/download/apk"}

@app.get("/download/apk")
@app.get("/download")
def download_apk():
    meta, data = _hosted_apk()
    if not meta:
        raise HTTPException(404, "APK not available")
    return Response(content=data,
                    media_type="application/vnd.android.package-archive",
                    headers={
                        "Content-Disposition":
                            f'attachment; filename="{meta["filename"]}"',
                        "Content-Length": str(len(data)),
                        "ETag": f'"{meta["sha256"]}"',
                    })

class RegisterIn(BaseModel):
    name: str; username: str; email: str; password: str; accept_terms: bool = False
class LoginIn(BaseModel):
    email: str; password: str
class PasswordIn(BaseModel):
    current_password: str; new_password: str

@app.post("/api/auth/register")
def register(data: RegisterIn, request: Request, db=Depends(get_db)):
    rate_limit(request, "register", 10, 3600)
    email = data.email.strip().lower(); username = data.username.strip().lower()
    if not data.accept_terms: raise HTTPException(422, "Please accept the Terms (under-18 users need parent/guardian consent)")
    if len(data.name.strip()) < 2: raise HTTPException(422, "Enter your name")
    if not re.fullmatch(r"[a-z0-9_]{3,30}", username): raise HTTPException(422, "Username: 3-30 letters, numbers or underscore")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email): raise HTTPException(422, "Invalid email")
    if len(data.password) < 8: raise HTTPException(422, "Password must be at least 8 characters")
    if db.query(User).filter((User.email == email) | (User.username == username)).first():
        raise HTTPException(409, "Email or username already registered")
    user = User(name=data.name.strip(), username=username, email=email, password_hash=hash_password(data.password))
    db.add(user); db.commit(); db.refresh(user); get_settings(db, user.id)
    audit(db, user.id, "account.registered"); db.commit()
    return {"token": make_token(user), "user": user_public(user)}

@app.post("/api/auth/login")
def login(data: LoginIn, request: Request, db=Depends(get_db)):
    rate_limit(request, "login", 20, 300)
    user = db.query(User).filter_by(email=data.email.strip().lower()).first()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    if user.is_disabled: raise HTTPException(403, "Account disabled. Contact support.")
    return {"token": make_token(user), "user": user_public(user)}

@app.get("/api/auth/me")
def me(user=Depends(current_user)): return {"user": user_public(user)}

@app.post("/api/auth/change-password")
def change_password(data: PasswordIn, user=Depends(current_user), db=Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash): raise HTTPException(401, "Current password is wrong")
    if len(data.new_password) < 8: raise HTTPException(422, "Password must be at least 8 characters")
    user.password_hash = hash_password(data.new_password)
    audit(db, user.id, "account.password_changed"); db.commit()
    return {"ok": True}

@app.delete("/api/auth/account")
def delete_account(user=Depends(current_user), db=Depends(get_db)):
    uid = user.id
    for model in (WebhookDelivery, ProcessedEmail, ApiKey, Order, WalletSettings):
        db.query(model).filter_by(user_id=uid).delete()
    db.delete(user); audit(db, uid, "account.deleted"); db.commit()
    return {"ok": True}

class SettingsIn(BaseModel):
    upi_id: str = ""; payee_name: str = ""; gmail_address: str = ""
    gmail_app_password: str = ""  # only sent when connecting/changing
    auto_verify_enabled: bool = False; webhook_url: str = ""; order_expiry_minutes: int = 15

@app.get("/api/settings")
def read_settings(user=Depends(current_user), db=Depends(get_db)):
    return settings_public(get_settings(db, user.id))

@app.put("/api/settings")
def update_settings(data: SettingsIn, user=Depends(current_user), db=Depends(get_db)):
    s = get_settings(db, user.id)
    upi = data.upi_id.strip()
    if upi and not re.fullmatch(r"[A-Za-z0-9._-]{2,}@[A-Za-z0-9.-]{2,}", upi):
        raise HTTPException(422, "Invalid UPI ID (example: name@okhdfcbank)")
    if data.webhook_url and not valid_url(data.webhook_url): raise HTTPException(422, "Invalid webhook URL")
    if not (5 <= data.order_expiry_minutes <= 120): raise HTTPException(422, "Expiry must be 5-120 minutes")
    gmail_changed = data.gmail_address.strip().lower() != (s.gmail_address or "")
    s.upi_id = upi; s.payee_name = data.payee_name.strip()[:120]
    s.webhook_url = data.webhook_url.strip(); s.order_expiry_minutes = data.order_expiry_minutes
    s.auto_verify_enabled = data.auto_verify_enabled
    if data.gmail_address.strip():
        if not re.fullmatch(r"[^@\s]+@gmail\.com", data.gmail_address.strip().lower()):
            raise HTTPException(422, "Gmail address must end with @gmail.com")
        s.gmail_address = data.gmail_address.strip().lower()
    if data.gmail_app_password.strip():
        s.gmail_app_password_enc = encrypt_text(data.gmail_app_password.strip())
        audit(db, user.id, "gmail.connected", s.gmail_address)
    elif gmail_changed and s.gmail_app_password_enc:
        audit(db, user.id, "gmail.address_changed", s.gmail_address)
    audit(db, user.id, "settings.updated")
    db.commit()
    return settings_public(s)

@app.post("/api/settings/gmail/test")
def gmail_test(user=Depends(current_user), db=Depends(get_db)):
    s = get_settings(db, user.id)
    pw = decrypt_text(s.gmail_app_password_enc)
    if not s.gmail_address or not pw: raise HTTPException(422, "Connect Gmail first")
    try:
        conn = imap_connect(s.gmail_address, pw); conn.select("INBOX", readonly=True); conn.logout()
    except Exception:
        s.gmail_last_error = "IMAP login failed"; db.commit()
        raise HTTPException(422, "Gmail IMAP login failed. Check IMAP is ON and the App Password is correct.")
    s.gmail_last_checked_at = utcnow(); s.gmail_last_error = ""; db.commit()
    return {"ok": True, "message": "Gmail connected successfully"}

@app.delete("/api/settings/gmail")
def gmail_disconnect(user=Depends(current_user), db=Depends(get_db)):
    s = get_settings(db, user.id)
    s.gmail_app_password_enc = ""; s.auto_verify_enabled = False
    audit(db, user.id, "gmail.disconnected"); db.commit()
    return settings_public(s)

@app.post("/api/settings/webhook-secret/regenerate")
def regenerate_webhook_secret(user=Depends(current_user), db=Depends(get_db)):
    s = get_settings(db, user.id)
    secret = "whsec_" + secrets.token_urlsafe(24)
    s.webhook_secret_enc = encrypt_text(secret)
    audit(db, user.id, "webhook.secret_regenerated"); db.commit()
    return {"webhook_secret": secret, "note": "Copy it now - it will not be shown again"}

class ApiKeyIn(BaseModel):
    name: str = "Default"

@app.get("/api/api-keys")
def list_api_keys(user=Depends(current_user), db=Depends(get_db)):
    keys = db.query(ApiKey).filter_by(user_id=user.id).order_by(ApiKey.id.desc()).all()
    return {"keys": [{"id": k.id, "name": k.name, "masked": k.key_prefix + "••••••••",
                      "created_at": iso(k.created_at), "last_used_at": iso(k.last_used_at),
                      "revoked": bool(k.revoked_at)} for k in keys]}

@app.post("/api/api-keys")
def create_api_key(data: ApiKeyIn, user=Depends(current_user), db=Depends(get_db)):
    raw = "kpg_live_" + secrets.token_urlsafe(32)
    key = ApiKey(user_id=user.id, name=(data.name or "Default")[:80],
                 key_hash=hashlib.sha256(raw.encode()).hexdigest(), key_prefix=raw[:16])
    db.add(key); audit(db, user.id, "api_key.created", key.name); db.commit(); db.refresh(key)
    return {"id": key.id, "api_key": raw, "note": "Copy it now - it will not be shown again"}

@app.delete("/api/api-keys/{key_id}")
def revoke_api_key(key_id: int, user=Depends(current_user), db=Depends(get_db)):
    key = db.query(ApiKey).filter_by(id=key_id, user_id=user.id).first()
    if not key: raise HTTPException(404, "API key not found")
    key.revoked_at = utcnow(); audit(db, user.id, "api_key.revoked", key.name); db.commit()
    return {"ok": True}

def user_from_api_key(request, db):
    raw = request.headers.get("x-api-key", "")
    if not raw: raise HTTPException(401, "X-Api-Key header required")
    key = db.query(ApiKey).filter_by(key_hash=hashlib.sha256(raw.encode()).hexdigest()).first()
    if not key or key.revoked_at: raise HTTPException(401, "Invalid or revoked API key")
    user = db.get(User, key.user_id)
    if not user or user.is_disabled: raise HTTPException(403, "Account disabled")
    key.last_used_at = utcnow(); db.commit()
    return user

def create_order_for_user(db, user, amount, customer_name="", customer_email="",
                          redirect_url="", webhook_url="", note="", reference="", idempotency_key=None,
                          source="", app_account_id=None, expiry_minutes=None):
    settings = get_settings(db, user.id)
    if not settings.upi_id: raise HTTPException(422, "Save your UPI ID in the app Settings first")
    if redirect_url and not valid_url(redirect_url): raise HTTPException(422, "Invalid redirect_url")
    if webhook_url and not valid_url(webhook_url): raise HTTPException(422, "Invalid webhook_url")
    if idempotency_key:
        existing = db.query(Order).filter_by(user_id=user.id, idempotency_key=idempotency_key).first()
        if existing: return existing
    amount_paise = parse_amount_paise(amount)
    # Kalam's rule: the amount set is the exact amount paid.
    # Rs.1 set means Rs.1 only - no paise offset is ever added.
    payable = amount_paise
    order = Order(id="ord_" + secrets.token_urlsafe(18), user_id=user.id,
                  amount_paise=amount_paise, payable_paise=payable, status="PENDING",
                  customer_name=(customer_name or "")[:120], customer_email=(customer_email or "")[:200],
                  redirect_url=redirect_url or "", webhook_url=webhook_url or "",
                  note=(note or "")[:200], reference=(reference or "")[:120],
                  idempotency_key=idempotency_key or None,
                  upi_id_snapshot=settings.upi_id, payee_name_snapshot=settings.payee_name or user.name,
                  app_account_id=app_account_id, source=source or "",
                  expires_at=utcnow() + timedelta(minutes=expiry_minutes or settings.order_expiry_minutes or 15))
    db.add(order); db.commit(); db.refresh(order)
    return order

class CreateOrderIn(BaseModel):
    amount: float
    customer_name: str = ""; customer_email: str = ""; redirect_url: str = ""
    webhook_url: str = ""; note: str = ""; reference: str = ""; idempotency_key: str = ""

@app.post("/api/create-order")
def api_create_order(data: CreateOrderIn, request: Request, db=Depends(get_db)):
    rate_limit(request, "create-order", 60, 60)
    user = user_from_api_key(request, db)
    idem = request.headers.get("idempotency-key") or data.idempotency_key or None
    account = db.query(AppAccount).filter_by(user_id=user.id).first()
    order = create_order_for_user(db, user, data.amount, data.customer_name, data.customer_email,
                                  data.redirect_url, data.webhook_url, data.note, data.reference, idem,
                                  source="api",
                                  app_account_id=account.id if account else None)
    return order_public(order, request)

class TestOrderIn(BaseModel):
    amount: float = 10

@app.post("/api/test-order")
def test_order(data: TestOrderIn, request: Request, user=Depends(current_user), db=Depends(get_db)):
    order = create_order_for_user(db, user, data.amount, user.name, user.email, note="Test order")
    return order_public(order, request)

@app.get("/api/dashboard")
def dashboard(user=Depends(current_user), db=Depends(get_db)):
    expire_orders(db)
    today_start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    orders = db.query(Order).filter_by(user_id=user.id)
    total = orders.count()
    success = orders.filter_by(status="SUCCESS")
    success_count = success.count()
    finished = orders.filter(Order.status.in_(["SUCCESS", "EXPIRED", "FAILED"])).count()
    s = get_settings(db, user.id)
    recent = orders.order_by(Order.created_at.desc()).limit(8).all()
    return {
        "stats": {
            "today_orders": orders.filter(Order.created_at >= today_start).count(),
            "total_orders": total,
            "success_amount": float(paise_to_str(db.query(func.coalesce(func.sum(Order.payable_paise), 0))
                                    .filter_by(user_id=user.id, status="SUCCESS").scalar())),
            "success_rate": round(100 * success_count / finished, 1) if finished else 0,
            "pending": orders.filter_by(status="PENDING").count(),
        },
        "setup": {"upi_set": bool(s.upi_id), "gmail_connected": bool(s.gmail_app_password_enc),
                  "auto_verify": bool(s.auto_verify_enabled),
                  "api_key_created": db.query(ApiKey).filter_by(user_id=user.id, revoked_at=None).count() > 0,
                  "webhook_set": bool(s.webhook_url)},
        "recent_orders": [order_public(o, detail=True) for o in recent],
    }

@app.get("/api/orders")
def list_orders(status: str = "", q: str = "", page: int = 1, user=Depends(current_user), db=Depends(get_db)):
    expire_orders(db)
    query = db.query(Order).filter_by(user_id=user.id)
    if status: query = query.filter_by(status=status.upper())
    if q:
        like = f"%{q}%"
        query = query.filter((Order.id.like(like)) | (Order.customer_name.like(like)) |
                             (Order.customer_email.like(like)) | (Order.utr.like(like)) | (Order.reference.like(like)))
    total = query.count(); page = max(1, page); per = 20
    rows = query.order_by(Order.created_at.desc()).offset((page - 1) * per).limit(per).all()
    return {"orders": [order_public(o, detail=True) for o in rows], "total": total, "page": page, "pages": max(1, (total + per - 1) // per)}

@app.get("/api/orders/export.csv")
def export_orders(user=Depends(current_user), db=Depends(get_db)):
    rows = db.query(Order).filter_by(user_id=user.id).order_by(Order.created_at.desc()).limit(5000).all()
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["order_id", "status", "amount", "payable_amount", "customer_name", "customer_email", "utr", "reference", "created_at", "paid_at"])
    for o in rows:
        w.writerow([o.id, o.status, paise_to_str(o.amount_paise), paise_to_str(o.payable_paise),
                    o.customer_name, o.customer_email, o.utr, o.reference, iso(o.created_at), iso(o.paid_at)])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=orders.csv"})

@app.get("/api/orders/{order_id}")
def get_order(order_id: str, request: Request, db=Depends(get_db)):
    expire_orders(db)
    if request.headers.get("x-api-key"):
        user = user_from_api_key(request, db)
    else:
        user = current_user(request, db)
    order = db.query(Order).filter_by(id=order_id, user_id=user.id).first()
    if not order: raise HTTPException(404, "Order not found")
    result = order_public(order, request, detail=True)
    deliveries = db.query(WebhookDelivery).filter_by(order_id=order.id, user_id=user.id).order_by(WebhookDelivery.id.desc()).all()
    result["webhook_attempts"] = [{"event": d.event, "status": d.status, "attempts": d.attempts,
                                   "last_status_code": d.last_status_code, "created_at": iso(d.created_at)} for d in deliveries]
    return result

@app.get("/api/webhooks")
def list_webhooks(user=Depends(current_user), db=Depends(get_db)):
    rows = db.query(WebhookDelivery).filter_by(user_id=user.id).order_by(WebhookDelivery.id.desc()).limit(50).all()
    return {"deliveries": [{"id": d.id, "order_id": d.order_id, "event": d.event, "url": d.url,
                            "status": d.status, "attempts": d.attempts, "last_status_code": d.last_status_code,
                            "last_error": d.last_error, "created_at": iso(d.created_at)} for d in rows]}

@app.post("/api/webhooks/test")
def test_webhook(user=Depends(current_user), db=Depends(get_db)):
    s = get_settings(db, user.id)
    if not s.webhook_url: raise HTTPException(422, "Set a webhook URL first")
    fake = Order(id="ord_test", user_id=user.id, amount_paise=1000, payable_paise=1000,
                 status="SUCCESS", expires_at=utcnow() + timedelta(minutes=15))
    delivery = enqueue_webhook(db, fake, "payment.success")
    db.commit()
    deliver_due_webhooks(db)
    db.refresh(delivery)
    return {"ok": delivery.status == "DELIVERED", "status": delivery.status,
            "last_status_code": delivery.last_status_code, "last_error": delivery.last_error}

@app.get("/api/audit")
def audit_list(user=Depends(current_user), db=Depends(get_db)):
    rows = db.query(AuditLog).filter_by(user_id=user.id).order_by(AuditLog.id.desc()).limit(50).all()
    return {"logs": [{"action": r.action, "detail": r.detail, "created_at": iso(r.created_at)} for r in rows]}


# ---------- app-only flow (Android app controls everything) ----------
def _sha256_hex(value):
    return hashlib.sha256(value.encode()).hexdigest()

class AppRegisterIn(BaseModel):
    app_id: str
    app_secret: str
    api_key: str
    upi_id: str = ""
    payee_name: str = ""

class AppPayLinkIn(BaseModel):
    amount: float
    title: str = ""
    customer_name: str = ""
    reference: str = ""
    upi_id: str = ""
    payee_name: str = ""
    expiry_minutes: int = 15

class AppMarkSuccessIn(BaseModel):
    source: str = "SMS"
    reference: str = ""   # masked reference only, never message body

def _sync_app_api_key_row(db, account, raw_api_key):
    """Keep the existing api_keys table in sync so POST /api/create-order
    with X-Api-Key works for other websites. Hashes only."""
    key_hash = _sha256_hex(raw_api_key)
    for k in db.query(ApiKey).filter_by(user_id=account.user_id).all():
        if k.key_hash != key_hash and not k.revoked_at:
            k.revoked_at = utcnow()
    if not db.query(ApiKey).filter_by(key_hash=key_hash).first():
        db.add(ApiKey(user_id=account.user_id, name="App API key",
                      key_hash=key_hash, key_prefix=raw_api_key[:16]))

def _apply_app_upi(db, account, upi_id, payee_name):
    upi = (upi_id or "").strip()
    if upi and not re.fullmatch(r"[A-Za-z0-9._-]{2,}@[A-Za-z0-9.-]{2,}", upi):
        raise HTTPException(422, "Invalid UPI ID (example: name@okhdfcbank)")
    if upi:
        account.upi_id = upi
        settings = get_settings(db, account.user_id)
        settings.upi_id = upi
        if (payee_name or "").strip():
            settings.payee_name = payee_name.strip()[:120]
    if (payee_name or "").strip():
        account.payee_name = payee_name.strip()[:120]

@app.post("/api/app/register")
def app_register(data: AppRegisterIn, request: Request, db=Depends(get_db)):
    """App auto-registers itself. No website account, no Gmail, no password.
    Re-registering with the same app_id + secret updates UPI/API key hash
    (this is also how API key regeneration works)."""
    rate_limit(request, "app-register", 30, 3600)
    app_id = data.app_id.strip()
    if not re.fullmatch(r"app_[A-Za-z0-9_-]{16,80}", app_id):
        raise HTTPException(422, "Invalid app id")
    if len(data.app_secret) < 32:
        raise HTTPException(422, "App secret too short")
    if len(data.api_key.strip()) < 20:
        raise HTTPException(422, "API key too short")
    if (data.upi_id or "").strip() and not re.fullmatch(
            r"[A-Za-z0-9._-]{2,}@[A-Za-z0-9.-]{2,}", data.upi_id.strip()):
        raise HTTPException(422, "Invalid UPI ID (example: name@okhdfcbank)")
    secret_hash = _sha256_hex(data.app_secret)
    api_key_hash = _sha256_hex(data.api_key.strip())
    account = db.get(AppAccount, app_id)
    if account:
        if not hmac.compare_digest(account.secret_hash, secret_hash):
            raise HTTPException(403, "App secret does not match this app id")
    else:
        clash = db.query(AppAccount).filter_by(api_key_hash=api_key_hash).first()
        if clash:
            # Same secret + API key, new app id (partial restore): adopt
            # the existing account so its orders stay reachable. The app
            # saves the canonical app_id returned below. API key alone
            # is never enough (it is shared with other websites).
            if not hmac.compare_digest(clash.secret_hash, secret_hash):
                raise HTTPException(409, "API key already used by another app")
            account = clash
            app_id = account.id
    if not account:
        suffix = _sha256_hex(app_id)[:20]
        user = User(name=(data.payee_name or "Kalam Pay App")[:120],
                    username=f"app_{suffix}", email=f"app_{suffix}@app.local",
                    password_hash=hash_password(secrets.token_urlsafe(32)))
        db.add(user); db.flush()
        account = AppAccount(id=app_id, user_id=user.id, secret_hash=secret_hash,
                             api_key_hash=api_key_hash)
        db.add(account); db.flush()
        get_settings(db, user.id)
    clash = db.query(AppAccount).filter(AppAccount.api_key_hash == api_key_hash,
                                        AppAccount.id != app_id).first()
    if clash:
        raise HTTPException(409, "API key already used by another app")
    account.api_key_hash = api_key_hash
    account.last_seen_at = utcnow()
    _apply_app_upi(db, account, data.upi_id, data.payee_name)
    _sync_app_api_key_row(db, account, data.api_key.strip())
    audit(db, account.user_id, "app.registered", app_id[:40])
    db.commit()
    return {"ok": True, "app_id": app_id, "mode": "app-only-payment-page"}

def app_from_secret(request, db):
    app_id = request.headers.get("x-app-id", "").strip()
    secret = request.headers.get("x-app-secret", "")
    account = db.get(AppAccount, app_id) if app_id else None
    if not account or not secret or not hmac.compare_digest(
            account.secret_hash, _sha256_hex(secret)):
        raise HTTPException(401, "Invalid app credentials")
    account.last_seen_at = utcnow(); db.commit()
    return account

class AppCustomizeIn(BaseModel):
    brand_name: str = ""
    theme_color: str = ""          # #RRGGBB or "" for default premium look
    success_message: str = ""
    logo_base64: str = ""          # "" = keep current logo
    logo_mime: str = ""
    remove_logo: bool = False

_LOGO_MAX_BYTES = 300 * 1024
_LOGO_MAGIC = {
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/webp": [b"RIFF"],  # + WEBP at offset 8, checked below
}

def _validate_logo(logo_b64, logo_mime):
    """Return (canonical_b64, mime) or raise 422. Size + type + magic."""
    mime = (logo_mime or "").strip().lower()
    if mime not in _LOGO_MAGIC:
        raise HTTPException(422, "Logo must be PNG, JPG or WebP")
    raw_b64 = (logo_b64 or "").strip()
    if raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[-1]
    if len(raw_b64) > (_LOGO_MAX_BYTES * 4 // 3 + 1024):
        raise HTTPException(422, "Logo is too big (max 300 KB)")
    try:
        data = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(422, "Logo image data is invalid")
    if not data or len(data) > _LOGO_MAX_BYTES:
        raise HTTPException(422, "Logo is too big (max 300 KB)")
    if not any(data.startswith(m) for m in _LOGO_MAGIC[mime]):
        raise HTTPException(422, "Logo file type does not match the image")
    if mime == "image/webp" and data[8:12] != b"WEBP":
        raise HTTPException(422, "Logo file type does not match the image")
    return base64.b64encode(data).decode(), mime

def _customize_public(account):
    return {"brand_name": account.brand_name or "",
            "theme_color": account.theme_color or "",
            "success_message": account.success_message or "",
            "has_logo": bool(account.logo_b64),
            "logo_url": f"/api/app/logo/{account.id}" if account.logo_b64 else ""}

@app.post("/api/app/customize")
def app_customize(data: AppCustomizeIn, request: Request, db=Depends(get_db)):
    """Payment-page customization, set only from the app: brand/shop name,
    logo, theme colour and success message shown on his /pay pages."""
    rate_limit(request, "app-customize", 60, 3600)
    account = app_from_secret(request, db)
    brand = re.sub(r"\s+", " ", (data.brand_name or "")).strip()[:120]
    message = re.sub(r"\s+", " ", (data.success_message or "")).strip()[:200]
    color = (data.theme_color or "").strip()
    if color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise HTTPException(422, "Theme colour must look like #1565D8")
    account.brand_name = brand
    account.success_message = message
    account.theme_color = color.upper() if color else ""
    if data.remove_logo:
        account.logo_b64 = ""; account.logo_mime = ""
    elif (data.logo_base64 or "").strip():
        account.logo_b64, account.logo_mime = _validate_logo(
            data.logo_base64, data.logo_mime)
    audit(db, account.user_id, "app.customize", brand[:60])
    db.commit()
    return {"ok": True, **_customize_public(account)}

@app.get("/api/app/customize")
def app_customize_get(request: Request, db=Depends(get_db)):
    account = app_from_secret(request, db)
    return {"ok": True, **_customize_public(account)}

@app.get("/api/app/logo/{app_id}")
def app_logo(app_id: str, db=Depends(get_db)):
    """Public logo image for the payment page (app id is unguessable)."""
    account = db.get(AppAccount, app_id)
    if not account or not account.logo_b64:
        raise HTTPException(404, "No logo")
    try:
        data = base64.b64decode(account.logo_b64)
    except Exception:
        raise HTTPException(404, "No logo")
    return Response(data, media_type=account.logo_mime or "image/png",
                    headers={"Cache-Control": "public, max-age=300"})

@app.post("/api/app/pay-links")
def app_create_pay_link(data: AppPayLinkIn, request: Request, db=Depends(get_db)):
    """App creates a website payment link. The website only shows the
    /pay/{id} page; confirmation comes back from the app."""
    rate_limit(request, "app-pay-links", 60, 60)
    account = app_from_secret(request, db)
    if not (5 <= data.expiry_minutes <= 120):
        raise HTTPException(422, "Expiry must be 5-120 minutes")
    _apply_app_upi(db, account, data.upi_id, data.payee_name)
    db.commit()
    user = db.get(User, account.user_id)
    order = create_order_for_user(
        db, user, data.amount, customer_name=data.customer_name,
        note=data.title, reference=data.reference,
        source="website", app_account_id=account.id,
        expiry_minutes=data.expiry_minutes)
    return order_public(order, request)

@app.get("/api/app/orders/pending")
def app_pending_orders(request: Request, db=Depends(get_db)):
    """Pending orders created by other websites via the API key, for the
    app to import and verify by SMS/notification."""
    rate_limit(request, "app-pending", 120, 60)
    account = app_from_secret(request, db)
    expire_orders(db)
    rows = (db.query(Order)
            .filter(Order.source == "api", Order.status == "PENDING",
                    (Order.app_account_id == account.id)
                    | ((Order.app_account_id.is_(None))
                       & (Order.user_id == account.user_id)))
            .order_by(Order.created_at.desc()).limit(50).all())
    for o in rows:
        if not o.app_account_id:
            o.app_account_id = account.id
    db.commit()
    return {"orders": [order_public(o, request, detail=True) for o in rows]}

@app.post("/api/app/orders/{order_id}/mark-success")
def app_mark_success(order_id: str, data: AppMarkSuccessIn, request: Request,
                     db=Depends(get_db)):
    """Only the owning app, after strict SMS/notification exact-amount
    verification on the phone, may flip its payment page to SUCCESS.
    A click on the payment page can never do this."""
    rate_limit(request, "app-mark-success", 120, 60)
    account = app_from_secret(request, db)
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "Order not found for this app")
    if order.app_account_id != account.id:
        # Ownership repair: same underlying account user but a stale/
        # missing app link. Re-link so the page can flip. (UPI match is
        # NOT proof — UPI ids are public on the pay page.)
        if order.user_id != account.user_id:
            raise HTTPException(404, "Order not found for this app")
        order.app_account_id = account.id
        if not order.source:
            order.source = "website"
    if order.status == "SUCCESS":
        db.commit()
        return {"ok": True, "order_id": order.id, "status": "SUCCESS", "already": True}
    # FAILED is not terminal against a phone-verified real payment.
    # A payment the app verified by SMS/notification is real money even if
    # the sync arrives late (Render sleep, phone offline, retry queue):
    # never reject it for expiry, or the customer page stays stuck.
    source = re.sub(r"[^A-Za-z /-]", "", data.source or "SMS")[:40] or "SMS"
    ref = re.sub(r"[^A-Za-z0-9*._-]", "", data.reference or "")[:40]
    mark_order_success(db, order, utr="", payer_name="",
                       source=f"app-{source.lower()}", email_at=None)
    if ref:
        order.utr = ref
    audit(db, account.user_id, "app.payment_confirmed", order.id)
    db.commit()
    return {"ok": True, "order_id": order.id, "status": "SUCCESS"}

# ---------- public payment page data ----------
@app.get("/api/pay/{order_id}")
def public_pay(order_id: str, request: Request, db=Depends(get_db)):
    rate_limit(request, "pay-status", 600, 60)
    expire_orders(db)
    order = db.get(Order, order_id)
    if not order: raise HTTPException(404, "Payment not found")
    account = db.get(AppAccount, order.app_account_id) if order.app_account_id else None
    brand = _customize_public(account) if account else {
        "brand_name": "", "theme_color": "", "success_message": "",
        "has_logo": False, "logo_url": ""}
    return JSONResponse({"order_id": order.id, "status": order.status,
            "brand_name": brand["brand_name"],
            "theme_color": brand["theme_color"],
            "success_message": brand["success_message"],
            "logo_url": brand["logo_url"],
            "amount": float(paise_to_str(order.amount_paise)),
            "payable_amount": float(paise_to_str(order.payable_paise)),
            "payee_name": order.payee_name_snapshot, "upi_id": order.upi_id_snapshot,
            "upi_intent": upi_intent(order), "qr_code_url": f"/api/pay/{order.id}/qr.png",
            "expires_at": iso(order.expires_at), "redirect_url": order.redirect_url or "",
            "note": order.note or "", "title": order.note or "",
            "server_time": iso(utcnow()),
            "customer_name": order.customer_name},
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"})

@app.get("/api/pay/{order_id}/qr.png")
def public_qr(order_id: str, db=Depends(get_db)):
    order = db.get(Order, order_id)
    if not order: raise HTTPException(404, "Payment not found")
    img = qrcode.make(upi_intent(order))
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")

# ---------- super admin (never exposes secrets) ----------
@app.get("/api/admin/stats")
def admin_stats(admin=Depends(admin_user), db=Depends(get_db)):
    return {"users": db.query(User).count(), "orders": db.query(Order).count(),
            "success_orders": db.query(Order).filter_by(status="SUCCESS").count(),
            "pending_orders": db.query(Order).filter_by(status="PENDING").count(),
            "success_amount": float(paise_to_str(db.query(func.coalesce(func.sum(Order.payable_paise), 0))
                                    .filter_by(status="SUCCESS").scalar()))}

@app.get("/api/admin/users")
def admin_users(admin=Depends(admin_user), db=Depends(get_db)):
    return {"users": [user_public(u) for u in db.query(User).order_by(User.id.desc()).limit(200).all()]}

@app.post("/api/admin/users/{user_id}/disable")
def admin_disable(user_id: int, admin=Depends(admin_user), db=Depends(get_db)):
    u = db.get(User, user_id)
    if not u: raise HTTPException(404, "User not found")
    if u.id == admin.id: raise HTTPException(422, "You cannot disable yourself")
    u.is_disabled = True; audit(db, admin.id, "admin.user_disabled", str(user_id)); db.commit()
    return {"ok": True}

@app.post("/api/admin/users/{user_id}/enable")
def admin_enable(user_id: int, admin=Depends(admin_user), db=Depends(get_db)):
    u = db.get(User, user_id)
    if not u: raise HTTPException(404, "User not found")
    u.is_disabled = False; audit(db, admin.id, "admin.user_enabled", str(user_id)); db.commit()
    return {"ok": True}

@app.get("/api/admin/orders")
def admin_orders(admin=Depends(admin_user), db=Depends(get_db)):
    rows = db.query(Order).order_by(Order.created_at.desc()).limit(100).all()
    return {"orders": [{**order_public(o, detail=True), "user_id": o.user_id} for o in rows]}

# ---------- serve frontend ----------
FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
if os.path.isdir(os.path.join(FRONTEND_DIST, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    index = os.path.join(FRONTEND_DIST, "index.html")
    if os.path.isfile(index): return FileResponse(index)
    return JSONResponse({"app": APP_NAME, "message": "Frontend not built yet. Run: cd frontend && npm install && npm run build"})
