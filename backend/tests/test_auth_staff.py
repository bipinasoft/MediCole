"""Login, roles, custom permissions, staff management, multi-store."""


def test_health(client):
    assert client.get("/api/health").json()["ok"] is True


def test_login_wrong_password(client):
    r = client.post("/api/auth/login", json={"username": "superadmin", "password": "wrong"})
    assert r.status_code == 401


def test_api_requires_login(client):
    assert client.get("/api/medicines").status_code == 401


def test_profile_has_permissions_plan_and_features(shop):
    me = shop.owner.ok("get", "/api/auth/me")
    assert me["shop"]["id"] == shop.id
    assert me["plan"] == "PRO" and "gst_reports" in me["features"]
    assert "users" in me["permissions"] and "password_hash" not in me["user"]


def test_role_defaults(shop):
    cashier = shop.cashier.ok("get", "/api/auth/me")["permissions"]
    assert "billing" in cashier and "rx_sale" not in cashier and "view_profit" not in cashier
    stock = shop.users["STOCK_KEEPER"].ok("get", "/api/auth/me")["permissions"]
    assert "stock_in" in stock and "billing" not in stock
    acct = shop.users["ACCOUNTANT"].ok("get", "/api/auth/me")["permissions"]
    assert "gst" in acct and "accounts" in acct


def test_permission_blocks_screen(shop):
    assert shop.cashier.get("/api/users").status_code == 403
    assert shop.users["STOCK_KEEPER"].post("/api/sales", {"items": []}).status_code == 403


def test_shop_admin_cannot_create_shop_admin(shop):
    r = shop.owner.post("/api/users", {"username": f"x{shop.tag}", "full_name": "X", "role": "SHOP_ADMIN", "password": "abcdef"})
    assert r.status_code == 403


def test_duplicate_username_and_short_password(shop):
    r = shop.owner.post("/api/users", {"username": shop.owner_username, "full_name": "X", "role": "CASHIER", "password": "abcdef"})
    assert r.status_code == 400
    r = shop.owner.post("/api/users", {"username": f"y{shop.tag}", "full_name": "Y", "role": "CASHIER", "password": "123"})
    assert r.status_code == 400


def test_custom_permissions_replace_role(shop, client):
    users = shop.owner.ok("get", "/api/users")
    cashier = next(u for u in users if u["role"] == "CASHIER")
    shop.owner.ok("put", f"/api/users/{cashier['id']}", {"custom_permissions": ["billing", "stock_view", "reports"]})
    me = shop.cashier.ok("get", "/api/auth/me")
    assert sorted(me["permissions"]) == ["billing", "reports", "stock_view"]
    shop.owner.ok("put", f"/api/users/{cashier['id']}", {"use_role_defaults": True})
    assert "give_discount" in shop.cashier.ok("get", "/api/auth/me")["permissions"]


def test_disable_user_blocks_login(shop, client):
    users = shop.owner.ok("get", "/api/users")
    sk = next(u for u in users if u["role"] == "STOCK_KEEPER")
    shop.owner.ok("put", f"/api/users/{sk['id']}", {"is_active": False})
    r = client.post("/api/auth/login", json={"username": sk["username"], "password": "Staff@123"})
    assert r.status_code == 403


def test_change_password(shop, client):
    shop.owner.ok("post", "/api/auth/change-password", {"old_password": "Owner@123", "new_password": "NewPass@1"})
    assert client.post("/api/auth/login", json={"username": shop.owner_username, "password": "NewPass@1"}).status_code == 200
    r = shop.owner.post("/api/auth/change-password", {"old_password": "bad", "new_password": "NewPass@2"})
    assert r.status_code == 400


def test_roles_endpoint_lists_all_permissions(shop):
    r = shop.owner.ok("get", "/api/users/roles")
    assert "view_profit" in r["all_permissions"] and any(x["role"] == "CASHIER" and x["can_assign"] for x in r["roles"])


def test_many_stores_in_one_account(make_shop, superadmin, client):
    a, b = make_shop(), make_shop()
    owner = next(u for u in superadmin.ok("get", f"/api/users?shop_id={a.id}") if u["role"] == "SHOP_ADMIN")
    superadmin.ok("put", f"/api/users/{owner['id']}", {"extra_shop_ids": [b.id]})
    me = a.owner.ok("get", "/api/auth/me")
    assert {s["id"] for s in me["shops"]} == {a.id, b.id}
    a.owner.shop_id = b.id  # switch store
    assert a.owner.ok("get", "/api/auth/me")["shop"]["id"] == b.id
    # cannot open a store that was not given
    c = make_shop()
    a.owner.shop_id = c.id
    assert a.owner.ok("get", "/api/auth/me")["shop"]["id"] == a.id


def test_audit_records_logins(shop):
    rows = shop.owner.ok("get", "/api/reports/audit?action=LOGIN")
    assert any(r["action"] == "LOGIN" for r in rows)


def test_user_can_set_own_pin_but_not_own_permissions(shop):
    me = shop.owner.ok("get", "/api/auth/me")["user"]
    shop.owner.ok("put", f"/api/users/{me['id']}", {"approval_pin": "9876", "phone": "9000011111"})
    assert shop.owner.put(f"/api/users/{me['id']}", {"custom_permissions": ["billing"]}).status_code == 403
    cashier_id = shop.cashier.ok("get", "/api/auth/me")["user"]["id"]
    assert shop.cashier.put(f"/api/users/{cashier_id}", {"max_discount_pct": 100}).status_code == 403


def test_owner_saves_own_profile_with_role_default_flag(shop):
    """Regression: the Staff screen sends use_role_defaults=true when an owner edits himself to set a PIN."""
    me = shop.owner.ok("get", "/api/auth/me")["user"]
    shop.owner.ok("put", f"/api/users/{me['id']}", {"full_name": "Owner One", "approval_pin": "2580", "use_role_defaults": True,
                                                   "role": "SHOP_ADMIN", "is_active": True})
