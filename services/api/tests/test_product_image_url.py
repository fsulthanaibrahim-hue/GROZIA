"""Product image URLs: saved exactly as given (http/https only), returned everywhere products are listed (including
Billing), replaced or cleared on edit, kept when an edit leaves it out, refused for unsafe schemes, and only the Owner /
Store Manager may set it. The server never fetches the URL (the browser shows it)."""
import pytest

from app import models

URL = "https://images.example.com/products/lays-chips.jpg"
BASE = {"name": "Lays Chips", "category": "Snacks", "price": 20, "reorder_level": 5}


@pytest.fixture
def owner(login):
    return login("owner")


def test_saved_and_returned_everywhere(owner, db):
    r = owner.post("/api/products", json={**BASE, "image_url": URL})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    db.expire_all()
    assert db.get(models.Product, pid).image_url == URL                          # the exact address, in the database
    assert owner.get("/api/products").json()[0]["image_url"] == URL
    assert login_billing(owner)[0]["image_url"] == URL


def login_billing(client):
    return client.get("/api/billing/products?q=lays").json()


def test_edit_replaces_clears_and_keeps(owner, db):
    pid = owner.post("/api/products", json={**BASE, "image_url": URL}).json()["id"]
    new = "http://cdn.shop.in/chips-v2.png?size=large"
    assert owner.put(f"/api/products/{pid}", json={**BASE, "image_url": new}).json()["image_url"] == new
    # an edit that does not mention image_url keeps the photo
    assert owner.put(f"/api/products/{pid}", json={**BASE, "price": 25}).json()["image_url"] == new
    # blank or null clears it
    assert owner.put(f"/api/products/{pid}", json={**BASE, "image_url": "  "}).json()["image_url"] is None
    owner.put(f"/api/products/{pid}", json={**BASE, "image_url": URL})
    assert owner.put(f"/api/products/{pid}", json={**BASE, "image_url": None}).json()["image_url"] is None
    db.expire_all()
    assert db.get(models.Product, pid).image_url is None


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "file:///etc/passwd", "data:image/png;base64,iVBORw0KGgo=",
                                 "ftp://files.example.com/a.png", "example.com/a.jpg", "https://", "https://user:pw@example.com/a.png",
                                 "https://example.com/a b.jpg", 'https://example.com/a.png"onerror="alert(1)', "https://x.com/" + "a" * 2050])
def test_unsafe_or_invalid_addresses_are_refused(owner, bad):
    r = owner.post("/api/products", json={**BASE, "image_url": bad})
    assert r.status_code == 422 and "http:// or https://" in r.text
    pid = owner.post("/api/products", json=BASE).json()["id"]
    assert owner.put(f"/api/products/{pid}", json={**BASE, "image_url": bad}).status_code == 422


def test_products_without_a_photo_still_work(owner):
    r = owner.post("/api/products", json=BASE)
    assert r.status_code == 200 and owner.get("/api/products").json()[0]["image_url"] is None


def test_only_owner_and_manager_set_it(owner, login):
    pid = owner.post("/api/products", json={**BASE, "image_url": URL}).json()["id"]
    manager, cashier = login("manager"), login("cashier")
    assert manager.put(f"/api/products/{pid}", json={**BASE, "image_url": URL + "?v=2"}).status_code == 200
    assert cashier.put(f"/api/products/{pid}", json={**BASE, "image_url": "https://evil.example/x.png"}).status_code == 403
    assert cashier.get("/api/products").json()[0]["image_url"] == URL + "?v=2"   # Cashiers see it
    assert cashier.get("/api/billing/products?q=lays").json()[0]["image_url"] == URL + "?v=2"


def test_upload_endpoints_are_gone(owner):
    pid = owner.post("/api/products", json=BASE).json()["id"]
    assert owner.post(f"/api/products/{pid}/image", files={"image": ("a.png", b"x", "image/png")}).status_code in (404, 405)
    assert owner.get("/api/product-images/" + "a" * 32 + ".webp").status_code == 404


# ------------------------------------------------------------------ "why does this image not show?" (safe check)

from app.services import image_check as IC


@pytest.mark.parametrize("status,ctype,result", [
    (200, "image/jpeg", "image"), (206, "image/webp", "image"), (200, "text/html", "web_page"),
    (403, "text/html", "blocked_by_site"), (404, "text/html", "not_found"), (500, "text/html", "unreachable"),
])
def test_check_explains_why(owner, monkeypatch, status, ctype, result):
    monkeypatch.setattr(IC, "fetch_head", lambda url: (status, ctype, url))
    r = owner.post("/api/products/image-url/check", json={"url": URL})
    assert r.status_code == 200 and r.json()["result"] == result and r.json()["message"]


@pytest.mark.parametrize("addr", ["127.0.0.1", "10.1.2.3", "192.168.0.5", "169.254.169.254", "::1", "fc00::1", "0.0.0.0"])
def test_check_never_contacts_internal_addresses(monkeypatch, addr):
    contacted = []
    monkeypatch.setattr(IC.socket, "getaddrinfo", lambda *a, **k: [(None, None, None, "", (addr, 80))])
    monkeypatch.setattr(IC.socket, "create_connection", lambda *a, **k: contacted.append(a) or (_ for _ in ()).throw(OSError()))
    assert IC.diagnose("http://innocent-looking.example/a.png")["result"] == "not_allowed"
    assert contacted == []


def test_check_refuses_other_ports_and_schemes_and_cashiers(owner, login):
    assert IC.diagnose("https://example.com:8443/a.png")["result"] == "not_allowed"
    assert owner.post("/api/products/image-url/check", json={"url": "file:///etc/passwd"}).status_code == 422
    assert login("cashier").post("/api/products/image-url/check", json={"url": URL}).status_code == 403
    assert login("accountant").post("/api/products/image-url/check", json={"url": URL}).status_code == 403


def test_redirects_are_checked_again(monkeypatch):
    """A public address that redirects to an internal one is refused at the redirect."""
    class Resp:
        status = 302
        def getheader(self, k, d=None): return {"Location": "http://169.254.169.254/latest/meta-data/"}.get(k, d)
        def read(self, n): return b""
    class Conn:
        def __init__(self, *a, **k): pass
        def request(self, *a, **k): pass
        def getresponse(self): return Resp()
        def close(self): pass
    monkeypatch.setattr(IC, "PinnedHTTPConnection", Conn)
    real = IC.public_ip
    monkeypatch.setattr(IC, "public_ip", lambda host, port: "93.184.216.34" if host == "public.example" else real(host, port))
    assert IC.diagnose("http://public.example/a.png")["result"] == "not_allowed"
