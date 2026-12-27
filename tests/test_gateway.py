import hashlib, hmac, json, os, sys, tempfile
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
    for model in (gw.WebhookDelivery, gw.ProcessedEmail, gw.AuditLog, gw.ApiKey, gw.Order, gw.WalletSettings, gw.User, gw.RunnerClaim):
        db.query(model).delete()
    db.commit(); db.close(); gw._hits.clear()
    yield

def register(email="a@example.com", username="alice"):
    r = client.post("/api/auth/register", json={"name": "Alice", "username": username,
                    "email": email, "password": "password123", "accept_terms": True})
    assert r.status_code == 200, r.text
    return r.json()

def auth(token): return {"Authorization": f"Bearer {token}"}

def setup_user(email="a@example.com", username="alice", upi="alice@okhdfcbank"):
    d = register(email, username)
    r = client.put("/api/settings", headers=auth(d["token"]), json={
        "upi_id": upi, "payee_name": "Alice Store", "gmail_address": "alice@gmail.com",
        "gmail_app_password": "abcd efgh ijkl mnop", "auto_verify_enabled": True,
        "webhook_url": "https://example.com/hook", "order_expiry_minutes": 15})
    assert r.status_code == 200, r.text
    k = client.post("/api/api-keys", headers=auth(d["token"]), json={"name": "Web"})
    assert k.status_code == 200
    return d, k.json()["api_key"]

def create_order(api_key, amount=100, **kw):
    r = client.post("/api/create-order", headers={"X-Api-Key": api_key},
                    json={"amount": amount, "customer_name": "Ravi", **kw})
    assert r.status_code == 200, r.text
    return r.json()

# ---- auth & isolation ----
def test_register_login_and_terms():
    r = client.post("/api/auth/register", json={"name": "X Y", "username": "xy1",
                    "email": "x@example.com", "password": "password123", "accept_terms": False})
    assert r.status_code == 422
    d = register()
    r = client.post("/api/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert r.status_code == 200 and r.json()["user"]["username"] == "alice"
    r = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-password"})
    assert r.status_code == 401

def test_user_isolation_orders_and_settings():
    da, ka = setup_user()
    db_, kb = setup_user("b@example.com", "bob", "bob@okaxis")
    order = create_order(ka)
    # Bob cannot see Alice's order via JWT or his API key
    assert client.get(f"/api/orders/{order['order_id']}", headers=auth(db_["token"])).status_code == 404
    assert client.get(f"/api/orders/{order['order_id']}", headers={"X-Api-Key": kb}).status_code == 404
    assert client.get("/api/orders", headers=auth(db_["token"])).json()["total"] == 0
    # Settings never leak Gmail password
    s = client.get("/api/settings", headers=auth(da["token"])).json()
    assert s["gmail_connected"] is True and "abcd" not in json.dumps(s)

def test_api_key_auth_and_revoked_and_no_query_key():
    d, key = setup_user()
    assert client.post("/api/create-order", json={"amount": 10}).status_code == 401
    assert client.post(f"/api/create-order?api_key={key}", json={"amount": 10}).status_code == 401
    keys = client.get("/api/api-keys", headers=auth(d["token"])).json()["keys"]
    assert key not in json.dumps(keys)  # only masked
    client.delete(f"/api/api-keys/{keys[0]['id']}", headers=auth(d["token"]))
    assert client.post("/api/create-order", headers={"X-Api-Key": key}, json={"amount": 10}).status_code == 401

# ---- orders ----
def test_create_order_unique_payable_and_idempotency():
    _, key = setup_user()
    o1 = create_order(key, 100)
    o2 = create_order(key, 100)
    assert o1["payable_amount"] != o2["payable_amount"]
    assert o1["amount"] == 100 and o1["status"] == "PENDING"
    assert "/pay/" in o1["payment_url"] and o1["upi_intent"].startswith("upi://pay?")
    h = {"X-Api-Key": key, "Idempotency-Key": "ref-1"}
    a = client.post("/api/create-order", headers=h, json={"amount": 50}).json()
    b = client.post("/api/create-order", headers=h, json={"amount": 50}).json()
    assert a["order_id"] == b["order_id"]

def test_create_order_validation():
    _, key = setup_user()
    for bad in ({"amount": 0}, {"amount": 100001}, {"amount": 10, "redirect_url": "javascript:alert(1)"}):
        assert client.post("/api/create-order", headers={"X-Api-Key": key}, json=bad).status_code == 422

def test_public_payment_page_and_qr_no_leaks():
    _, key = setup_user()
    o = create_order(key, 25)
    r = client.get(f"/api/pay/{o['order_id']}")
    assert r.status_code == 200
    body = r.json()
    assert body["payable_amount"] == o["payable_amount"] and body["upi_id"] == "alice@okhdfcbank"
    assert "alice@gmail.com" not in r.text and "api" not in body
    qr = client.get(f"/api/pay/{o['order_id']}/qr.png")
    assert qr.status_code == 200 and qr.headers["content-type"] == "image/png" and len(qr.content) > 200

# ---- email parser ----
def test_email_parser_fampay_credit():
    p = gw.parse_payment_email("Money received", "₹100.01 credited to your FamPay account from Ravi Kumar via UPI. UTR: 123456789012")
    assert p == {"amount_paise": 10001, "utr": "123456789012", "payer_name": "Ravi Kumar"}

def test_email_parser_rejects_debit_and_ambiguous():
    assert gw.parse_payment_email("Debited", "₹100.00 debited from your account. You paid to Shop.") is None
    assert gw.parse_payment_email("Credit", "₹100 credited. Balance is ₹500.") is None  # two amounts
    assert gw.parse_payment_email("Hello", "Your OTP is 123456") is None

# ---- matching ----
def test_matching_success_utr_dedupe_and_webhook_queued():
    d, key = setup_user()
    o = create_order(key, 100)
    db = gw.SessionLocal(); uid = d["user"]["id"]
    parsed = {"amount_paise": int(o["payable_amount"] * 100), "utr": "123456789012", "payer_name": "Ravi"}
    assert gw.process_parsed_email(db, uid, parsed, "msg-1") == "matched"
    order = db.get(gw.Order, o["order_id"])
    assert order.status == "SUCCESS" and order.utr == "123456789012"
    # Same email again / same UTR for another order: never double-verify
    assert gw.process_parsed_email(db, uid, parsed, "msg-1") == "duplicate_email"
    o2 = create_order(key, 100)
    parsed2 = {"amount_paise": int(o2["payable_amount"] * 100), "utr": "123456789012", "payer_name": "Ravi"}
    assert gw.process_parsed_email(db, uid, parsed2, "msg-2") == "duplicate_utr"
    assert db.get(gw.Order, o2["order_id"]).status == "PENDING"
    deliveries = db.query(gw.WebhookDelivery).filter_by(order_id=o["order_id"]).all()
    assert len(deliveries) == 1 and deliveries[0].event == "payment.success" and deliveries[0].signature
    db.close()

def test_no_match_and_ambiguous_leave_pending():
    d, key = setup_user()
    o = create_order(key, 100)
    db = gw.SessionLocal(); uid = d["user"]["id"]
    # Wrong amount -> no match
    assert gw.process_parsed_email(db, uid, {"amount_paise": 9999, "utr": "111111111111", "payer_name": ""}, "m1") == "no_match"
    # Force ambiguity: second pending order with same payable amount
    other = gw.Order(id="ord_ambig", user_id=uid, amount_paise=10000,
                     payable_paise=int(o["payable_amount"] * 100), status="PENDING",
                     expires_at=gw.utcnow() + timedelta(minutes=10))
    db.add(other); db.commit()
    assert gw.process_parsed_email(db, uid, {"amount_paise": int(o["payable_amount"] * 100),
                                             "utr": "222222222222", "payer_name": ""}, "m2") == "ambiguous"
    assert db.get(gw.Order, o["order_id"]).status == "PENDING"
    db.close()

def test_expiry():
    d, key = setup_user()
    o = create_order(key, 10)
    db = gw.SessionLocal()
    order = db.get(gw.Order, o["order_id"])
    order.expires_at = gw.utcnow() - timedelta(minutes=1); db.commit()
    assert gw.expire_orders(db) == 1
    assert db.get(gw.Order, o["order_id"]).status == "EXPIRED"
    assert db.query(gw.WebhookDelivery).filter_by(event="payment.expired").count() == 1
    db.close()

# ---- webhooks ----
def test_webhook_signature_and_retry(monkeypatch):
    d, key = setup_user()
    secret = client.post("/api/settings/webhook-secret/regenerate", headers=auth(d["token"])).json()["webhook_secret"]
    o = create_order(key, 100)
    db = gw.SessionLocal()
    order = db.get(gw.Order, o["order_id"])
    gw.mark_order_success(db, order, utr="999999999999"); db.commit()
    delivery = db.query(gw.WebhookDelivery).filter_by(order_id=o["order_id"]).first()
    expected = hmac.new(secret.encode(), delivery.payload.encode(), hashlib.sha256).hexdigest()
    assert delivery.signature == expected
    # Fail first, then succeed on retry
    calls = []
    def fake(url, body, sig, event):
        calls.append(1); return (500, "HTTP 500") if len(calls) == 1 else (200, "")
    monkeypatch.setattr(gw, "send_webhook_http", fake)
    gw.deliver_due_webhooks(db); db.refresh(delivery)
    assert delivery.status == "PENDING" and delivery.attempts == 1 and delivery.next_retry_at > gw.utcnow()
    delivery.next_retry_at = gw.utcnow() - timedelta(seconds=1); db.commit()
    gw.deliver_due_webhooks(db); db.refresh(delivery)
    assert delivery.status == "DELIVERED" and delivery.attempts == 2
    db.close()

# ---- admin ----
def test_admin_cannot_see_secrets_and_can_disable():
    d, key = setup_user()
    db = gw.SessionLocal()
    admin = gw.User(name="Admin", username="admin", email="admin@example.com",
                    password_hash=gw.hash_password("adminpass123"), is_admin=True)
    db.add(admin); db.commit(); db.close()
    token = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "adminpass123"}).json()["token"]
    users = client.get("/api/admin/users", headers=auth(token))
    assert users.status_code == 200 and "abcd" not in users.text and key not in users.text
    orders = client.get("/api/admin/orders", headers=auth(token))
    assert key not in orders.text and "abcd" not in orders.text
    assert client.post(f"/api/admin/users/{d['user']['id']}/disable", headers=auth(token)).status_code == 200
    assert client.get("/api/dashboard", headers=auth(d["token"])).status_code == 403
    # Non-admin blocked
    d2, _ = setup_user("c@example.com", "carol", "carol@okicici")
    assert client.get("/api/admin/users", headers=auth(d2["token"])).status_code == 403

def test_dashboard_and_csv_and_delete_account():
    d, key = setup_user()
    create_order(key, 10)
    dash = client.get("/api/dashboard", headers=auth(d["token"])).json()
    assert dash["stats"]["total_orders"] == 1 and dash["setup"]["upi_set"] is True
    csv_r = client.get("/api/orders/export.csv", headers=auth(d["token"]))
    assert csv_r.status_code == 200 and "order_id" in csv_r.text
    assert client.delete("/api/auth/account", headers=auth(d["token"])).status_code == 200
    assert client.get("/api/auth/me", headers=auth(d["token"])).status_code == 401
