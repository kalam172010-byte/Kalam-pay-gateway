"""Kalam Pay Gateway tests — app-only flow.

Everything is in the Android app; the website only shows /pay/{id}.
The app auto-registers (hashes only on server), creates website pay
links, other websites create orders with the app API key, the app polls
pending API orders, verifies by SMS/notification on the phone, then
marks success with its app secret. No website register/login/dashboard.
"""
import hashlib, json, os, secrets, sys, tempfile
from datetime import timedelta

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["DISABLE_EMBEDDED_WORKER"] = "1"
os.environ["EMBEDDED_WORKER"] = "0"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import pytest
from fastapi.testclient import TestClient
import app as gw

client = TestClient(gw.app)

@pytest.fixture(autouse=True)
def clean():
    db = gw.SessionLocal()
    for model in (gw.WebhookDelivery, gw.ProcessedEmail, gw.AuditLog, gw.ApiKey,
                  gw.Order, gw.AppAccount, gw.WalletSettings, gw.User, gw.RunnerClaim):
        db.query(model).delete()
    db.commit(); db.close(); gw._hits.clear()
    yield

def make_app(upi="kalam@okhdfcbank", payee="Kalam Store"):
    app_id = "app_" + secrets.token_urlsafe(24)
    secret = secrets.token_urlsafe(48)
    api_key = "kpg_live_" + secrets.token_urlsafe(32)
    r = client.post("/api/app/register", json={
        "app_id": app_id, "app_secret": secret, "api_key": api_key,
        "upi_id": upi, "payee_name": payee})
    assert r.status_code == 200, r.text
    return {"app_id": app_id, "secret": secret, "api_key": api_key,
            "headers": {"X-App-Id": app_id, "X-App-Secret": secret}}

def create_link(app, amount=100, **kw):
    r = client.post("/api/app/pay-links", headers=app["headers"],
                    json={"amount": amount, "title": "Test", **kw})
    assert r.status_code == 200, r.text
    return r.json()

# ---- app registration ----
def test_app_register_hashes_only_and_reregister():
    app = make_app()
    db = gw.SessionLocal()
    account = db.get(gw.AppAccount, app["app_id"])
    assert account.secret_hash == hashlib.sha256(app["secret"].encode()).hexdigest()
    assert account.api_key_hash == hashlib.sha256(app["api_key"].encode()).hexdigest()
    assert app["secret"] not in account.secret_hash
    db.close()
    # Same app + secret can re-register (UPI update / key regeneration)
    new_key = "kpg_live_" + secrets.token_urlsafe(32)
    r = client.post("/api/app/register", json={
        "app_id": app["app_id"], "app_secret": app["secret"],
        "api_key": new_key, "upi_id": "new@okaxis", "payee_name": "New"})
    assert r.status_code == 200
    # Old API key revoked, new one works
    assert client.post("/api/create-order", headers={"X-Api-Key": app["api_key"]},
                       json={"amount": 10}).status_code == 401
    assert client.post("/api/create-order", headers={"X-Api-Key": new_key},
                       json={"amount": 10}).status_code == 200
    # Wrong secret for existing app id is rejected
    r = client.post("/api/app/register", json={
        "app_id": app["app_id"], "app_secret": secrets.token_urlsafe(48),
        "api_key": "kpg_live_" + secrets.token_urlsafe(32)})
    assert r.status_code == 403

def test_app_register_validation():
    assert client.post("/api/app/register", json={
        "app_id": "bad", "app_secret": "x" * 40, "api_key": "y" * 30}).status_code == 422
    assert client.post("/api/app/register", json={
        "app_id": "app_" + "a" * 20, "app_secret": "short",
        "api_key": "y" * 30}).status_code == 422

# ---- website pay link + pay page ----
def test_pay_link_exact_set_amount_no_paise_offset():
    app = make_app()
    # Kalam's rule: amount set is the exact amount paid (1 -> 1.00, 2 -> 2.00)
    for amt in (1, 2, 499):
        o = create_link(app, amt)
        assert o["amount"] == amt and o["payable_amount"] == amt
        assert f"am={amt}.00" in o["upi_intent"]
    o1 = create_link(app, 100)
    o2 = create_link(app, 100)
    assert o1["payable_amount"] == o2["payable_amount"] == 100
    assert o1["amount"] == 100 and o1["status"] == "PENDING"
    assert "/pay/" in o1["payment_url"] and o1["upi_intent"].startswith("upi://pay?")
    page = client.get(f"/api/pay/{o1['order_id']}")
    assert page.status_code == 200
    body = page.json()
    assert body["payable_amount"] == o1["payable_amount"]
    assert body["payee_name"] == "Kalam Store" and body["status"] == "PENDING"
    assert body["expires_at"] and body["server_time"]
    qr = client.get(f"/api/pay/{o1['order_id']}/qr.png")
    assert qr.status_code == 200 and qr.headers["content-type"] == "image/png"
    assert len(qr.content) > 200

def test_pay_link_requires_app_auth_and_upi():
    app = make_app()
    assert client.post("/api/app/pay-links", json={"amount": 10}).status_code == 401
    bad = {"X-App-Id": app["app_id"], "X-App-Secret": "wrong-secret-wrong-secret-wrong"}
    assert client.post("/api/app/pay-links", headers=bad,
                       json={"amount": 10}).status_code == 401
    no_upi = make_app(upi="", payee="")
    r = client.post("/api/app/pay-links", headers=no_upi["headers"], json={"amount": 10})
    assert r.status_code == 422
    # Amount validation is server-side
    for bad_amount in (0, 100001, 10.123):
        assert client.post("/api/app/pay-links", headers=app["headers"],
                           json={"amount": bad_amount}).status_code == 422

# ---- mark success: only owning app ----
def test_mark_success_only_owning_app():
    app = make_app()
    other = make_app(upi="other@okaxis")
    o = create_link(app, 50)
    # No auth / wrong secret / other app: never success
    assert client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                       json={"source": "SMS"}).status_code == 401
    assert client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                       headers={"X-App-Id": app["app_id"],
                                "X-App-Secret": "wrong-wrong-wrong-wrong-wrong"},
                       json={"source": "SMS"}).status_code == 401
    assert client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                       headers=other["headers"],
                       json={"source": "SMS"}).status_code == 404
    assert client.get(f"/api/pay/{o['order_id']}").json()["status"] == "PENDING"
    # Owning app after phone verification flips the page
    r = client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                    headers=app["headers"], json={"source": "SMS", "reference": "****1234"})
    assert r.status_code == 200 and r.json()["status"] == "SUCCESS"
    assert client.get(f"/api/pay/{o['order_id']}").json()["status"] == "SUCCESS"
    # Idempotent
    r = client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                    headers=app["headers"], json={"source": "SMS"})
    assert r.status_code == 200 and r.json()["already"] is True

def test_mark_success_expired_grace():
    app = make_app()
    o = create_link(app, 20)
    db = gw.SessionLocal()
    order = db.get(gw.Order, o["order_id"])
    order.expires_at = gw.utcnow() - timedelta(minutes=30); db.commit(); db.close()
    # Within 60-minute grace (late SMS): still confirmable
    r = client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                    headers=app["headers"], json={"source": "Notification"})
    assert r.status_code == 200
    o2 = create_link(app, 20)
    db = gw.SessionLocal()
    order = db.get(gw.Order, o2["order_id"])
    order.expires_at = gw.utcnow() - timedelta(minutes=90)
    order.status = "EXPIRED"; db.commit(); db.close()
    # Even long after expiry, a phone-verified payment is real money:
    # late sync (server sleep / offline retry) must still flip the page.
    r = client.post(f"/api/app/orders/{o2['order_id']}/mark-success",
                    headers=app["headers"], json={"source": "SMS"})
    assert r.status_code == 200 and r.json()["status"] == "SUCCESS"
    pay = client.get(f"/api/pay/{o2['order_id']}")
    assert pay.json()["status"] == "SUCCESS"
    assert "no-store" in pay.headers.get("cache-control", "")

# ---- API system for other websites ----
def test_api_key_order_poll_and_confirm():
    app = make_app()
    assert client.post("/api/create-order", json={"amount": 10}).status_code == 401
    r = client.post("/api/create-order", headers={"X-Api-Key": app["api_key"]},
                    json={"amount": 75, "customer_name": "Ravi", "reference": "ORDER-1"})
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["status"] == "PENDING" and "/pay/" in o["payment_url"]
    assert o["amount"] == 75 and o["payable_amount"] == 75  # no paise offset
    # App polls and sees the API order
    pending = client.get("/api/app/orders/pending", headers=app["headers"]).json()["orders"]
    assert [p["order_id"] for p in pending] == [o["order_id"]]
    assert pending[0]["payable_amount"] == o["payable_amount"]
    # Website pay-link orders are not in the API pending list
    create_link(app, 75)
    pending = client.get("/api/app/orders/pending", headers=app["headers"]).json()["orders"]
    assert len(pending) == 1
    # Status check with API key, then app confirms, status flips
    st = client.get(f"/api/orders/{o['order_id']}", headers={"X-Api-Key": app["api_key"]})
    assert st.json()["status"] == "PENDING"
    client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                headers=app["headers"], json={"source": "Notification"})
    st = client.get(f"/api/orders/{o['order_id']}", headers={"X-Api-Key": app["api_key"]})
    assert st.json()["status"] == "SUCCESS"
    assert client.get("/api/app/orders/pending",
                      headers=app["headers"]).json()["orders"] == []

def test_api_order_idempotency_and_validation():
    app = make_app()
    h = {"X-Api-Key": app["api_key"], "Idempotency-Key": "ref-1"}
    a = client.post("/api/create-order", headers=h, json={"amount": 50}).json()
    b = client.post("/api/create-order", headers=h, json={"amount": 50}).json()
    assert a["order_id"] == b["order_id"]
    for bad in ({"amount": 0}, {"amount": 100001},
                {"amount": 10, "redirect_url": "javascript:alert(1)"}):
        assert client.post("/api/create-order",
                           headers={"X-Api-Key": app["api_key"]},
                           json=bad).status_code == 422

def test_order_isolation_between_apps():
    app = make_app()
    other = make_app(upi="other@okaxis")
    o = create_link(app, 30)
    assert client.get(f"/api/orders/{o['order_id']}",
                      headers={"X-Api-Key": other["api_key"]}).status_code == 404
    assert client.get("/api/app/orders/pending",
                      headers=other["headers"]).json()["orders"] == []

# ---- website is payment page only ----
def test_legacy_website_dashboard_apis_removed():
    for method, path in [("POST", "/api/auth/register"), ("POST", "/api/auth/login"),
                         ("GET", "/api/auth/me"), ("GET", "/api/settings"),
                         ("PUT", "/api/settings"), ("GET", "/api/dashboard"),
                         ("GET", "/api/api-keys"), ("POST", "/api/test-order"),
                         ("GET", "/api/orders"), ("GET", "/api/admin/users"),
                         ("GET", "/api/webhooks"), ("GET", "/api/audit")]:
        r = client.request(method, path, json={})
        assert r.status_code == 410, (method, path, r.status_code)
    health = client.get("/api/health").json()
    assert health["ok"] is True and health["mode"] == "app-only-payment-page"

# ---- expiry + webhook queue still work ----
def test_expiry_and_webhook_queued_on_success():
    app = make_app()
    r = client.post("/api/create-order", headers={"X-Api-Key": app["api_key"]},
                    json={"amount": 40, "webhook_url": "https://example.com/hook"})
    o = r.json()
    client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                headers=app["headers"], json={"source": "SMS"})
    db = gw.SessionLocal()
    deliveries = db.query(gw.WebhookDelivery).filter_by(order_id=o["order_id"]).all()
    assert len(deliveries) == 1 and deliveries[0].event == "payment.success"
    assert deliveries[0].signature
    # Expiry
    o2 = create_link(app, 40)
    order = db.get(gw.Order, o2["order_id"])
    order.expires_at = gw.utcnow() - timedelta(minutes=1); db.commit()
    assert gw.expire_orders(db) == 1
    assert db.get(gw.Order, o2["order_id"]).status == "EXPIRED"
    db.close()
    assert client.get(f"/api/pay/{o2['order_id']}").json()["status"] == "EXPIRED"

# ---- legacy email parser kept harmless (worker off by default) ----
def test_email_parser_still_conservative():
    p = gw.parse_payment_email(
        "Money received",
        "₹100.01 credited to your FamPay account from Ravi Kumar via UPI. UTR: 123456789012")
    assert p == {"amount_paise": 10001, "utr": "123456789012", "payer_name": "Ravi Kumar"}
    assert gw.parse_payment_email("Debited", "₹100.00 debited. You paid to Shop.") is None
    assert gw.parse_payment_email("Hello", "Your OTP is 123456") is None

# ---- payment-page customization from the app ----
# 1x1 transparent PNG
_PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
            "Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")

def test_customize_brand_colour_message_logo_on_pay_page():
    app = make_app()
    # No auth -> rejected
    assert client.post("/api/app/customize", json={
        "brand_name": "Kamaraj"}).status_code == 401
    r = client.post("/api/app/customize", headers=app["headers"], json={
        "brand_name": "Kamaraj Blue Metal", "theme_color": "#0e9f4e",
        "success_message": "Nandri! Payment received.",
        "logo_base64": _PNG_1PX, "logo_mime": "image/png"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brand_name"] == "Kamaraj Blue Metal"
    assert body["theme_color"] == "#0E9F4E" and body["has_logo"] is True
    assert body["logo_url"].startswith("/api/app/logo/")
    # Pay page data carries the customization; amount still exact
    o = create_link(app, 1)
    assert o["payable_amount"] == 1 and "am=1.00" in o["upi_intent"]
    page = client.get(f"/api/pay/{o['order_id']}").json()
    assert page["brand_name"] == "Kamaraj Blue Metal"
    assert page["theme_color"] == "#0E9F4E"
    assert page["success_message"] == "Nandri! Payment received."
    assert page["logo_url"] == body["logo_url"]
    logo = client.get(body["logo_url"])
    assert logo.status_code == 200
    assert logo.headers["content-type"].startswith("image/png")
    assert logo.content.startswith(b"\x89PNG")
    # GET customize reflects it; remove logo keeps brand/colour
    got = client.get("/api/app/customize", headers=app["headers"]).json()
    assert got["has_logo"] is True
    r = client.post("/api/app/customize", headers=app["headers"], json={
        "brand_name": "Kamaraj Blue Metal", "theme_color": "#0E9F4E",
        "success_message": "Nandri! Payment received.", "remove_logo": True})
    assert r.json()["has_logo"] is False and r.json()["logo_url"] == ""
    assert client.get(body["logo_url"]).status_code == 404

def test_customize_validation():
    app = make_app()
    h = app["headers"]
    # Bad colour
    assert client.post("/api/app/customize", headers=h, json={
        "theme_color": "green"}).status_code == 422
    assert client.post("/api/app/customize", headers=h, json={
        "theme_color": "#12345"}).status_code == 422
    # Logo: wrong type, mismatched magic, invalid base64, oversize
    assert client.post("/api/app/customize", headers=h, json={
        "logo_base64": _PNG_1PX, "logo_mime": "image/gif"}).status_code == 422
    assert client.post("/api/app/customize", headers=h, json={
        "logo_base64": _PNG_1PX, "logo_mime": "image/jpeg"}).status_code == 422
    assert client.post("/api/app/customize", headers=h, json={
        "logo_base64": "!!!not-base64!!!",
        "logo_mime": "image/png"}).status_code == 422
    import base64 as _b64
    big = _b64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (301 * 1024)).decode()
    assert client.post("/api/app/customize", headers=h, json={
        "logo_base64": big, "logo_mime": "image/png"}).status_code == 422
    # Defaults: no customization -> empty brand fields on pay page
    o = create_link(app, 2)
    page = client.get(f"/api/pay/{o['order_id']}").json()
    assert page["brand_name"] == "" and page["logo_url"] == ""
    assert o["payable_amount"] == 2


def test_identity_repair_and_ownership_repair():
    app = make_app()
    o = create_link(app, 1)
    # API key alone must NOT rotate the secret (key is shared with sites).
    r = client.post("/api/app/register", json={
        "app_id": app["app_id"], "app_secret": secrets.token_urlsafe(48),
        "api_key": app["api_key"]})
    assert r.status_code == 403
    # Same secret + API key under a new app id adopts existing account.
    new_id = "app_" + secrets.token_urlsafe(24)
    r = client.post("/api/app/register", json={
        "app_id": new_id, "app_secret": app["secret"], "api_key": app["api_key"]})
    assert r.status_code == 200 and r.json()["app_id"] == app["app_id"]
    # Stale app link, same user: mark repairs ownership and flips page.
    db = gw.SessionLocal()
    order = db.get(gw.Order, o["order_id"]); order.app_account_id = None
    db.commit(); db.close()
    r = client.post(f"/api/app/orders/{o['order_id']}/mark-success",
                    headers=app["headers"], json={"source": "SMS"})
    assert r.status_code == 200 and r.json()["status"] == "SUCCESS"
    # FAILED order + phone-verified payment still flips page.
    o3 = create_link(app, 3)
    db = gw.SessionLocal()
    order = db.get(gw.Order, o3["order_id"]); order.status = "FAILED"
    db.commit(); db.close()
    r = client.post(f"/api/app/orders/{o3['order_id']}/mark-success",
                    headers=app["headers"], json={"source": "Notification"})
    assert r.status_code == 200
    assert client.get(f"/api/pay/{o3['order_id']}").json()["status"] == "SUCCESS"
    # Expire never overwrites SUCCESS.
    gw.expire_orders(gw.SessionLocal())
    assert client.get(f"/api/pay/{o3['order_id']}").json()["status"] == "SUCCESS"
    assert client.get("/api/health").json()["version"] == "2.5"

# ---- homepage: About + Download APK only ----
def test_download_apk_serves_exact_hosted_file():
    meta_path = os.path.join(os.path.dirname(__file__), "..", "backend", "apk", "apk.json")
    meta = json.load(open(meta_path))
    for path in ("/download/apk", "/download"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith(
            "application/vnd.android.package-archive")
        assert f'attachment; filename="{meta["filename"]}"' in \
            r.headers["content-disposition"]
        assert len(r.content) == meta["size_bytes"]
        assert hashlib.sha256(r.content).hexdigest() == meta["sha256"]
        assert r.content[:4] == b"PK\x03\x04"  # real APK/ZIP bytes
    info = client.get("/api/app-info")
    assert info.status_code == 200
    body = info.json()
    assert body["version_name"] == meta["version_name"]
    assert body["version_code"] == meta["version_code"]
    assert body["size_bytes"] == meta["size_bytes"]
    assert body["download_url"] == "/download/apk"
    health = client.get("/api/health").json()
    assert health["version"] == "2.5"
    assert health["apk_version"] == meta["version_name"]

def test_homepage_about_and_download_only():
    src = open(os.path.join(os.path.dirname(__file__), "..",
                            "frontend", "src", "App.tsx")).read()
    landing = src[src.index("function Landing()"):src.index("function PayPage")]
    assert "About:" in landing and "Download APK" in landing
    assert 'href="/download/apk"' in landing
    for banned in ("login", "dashboard", "register", "settings"):
        assert banned not in landing.lower(), banned
    # Payment page untouched: still polls and shows Payment Success
    assert "Payment Success" in src and "/api/pay/" in src
