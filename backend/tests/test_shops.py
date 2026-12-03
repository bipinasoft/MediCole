"""Super admin onboarding, shop settings, plans."""


def test_onboard_shop_creates_owner_and_code(shop):
    assert shop.shop["code"] and shop.shop["sync_key"]
    assert shop.shop["gstin"] == "27ABCDE1234F1Z5" and shop.shop["state_code"] == "27"


def test_bad_gstin_rejected(superadmin):
    r = superadmin.post("/api/shops", {"name": "Bad GST", "gstin": "12345"})
    assert r.status_code == 400


def test_shop_name_required(superadmin):
    assert superadmin.post("/api/shops", {"city": "Pune"}).status_code == 400


def test_only_super_admin_lists_shops(shop):
    assert shop.owner.get("/api/shops").status_code == 403


def test_super_admin_sees_shop_list_with_sales(superadmin, shop):
    rows = superadmin.ok("get", "/api/shops")
    assert any(r["id"] == shop.id and "today_sales" in r for r in rows)


def test_owner_updates_settings_without_name(shop):
    """Regression: saving settings failed with 422 because name was required."""
    r = shop.owner.ok("put", "/api/shops/current", {"near_expiry_days": 45, "bill_footer": "Thanks", "upi_id": "shop@upi",
                                                   "print_format": "a5", "loyalty_enabled": True})
    assert r["near_expiry_days"] == 45 and r["print_format"] == "a5" and r["loyalty_enabled"] is True


def test_owner_cannot_change_plan_or_name(shop):
    r = shop.owner.ok("put", "/api/shops/current", {"plan": "FREE", "name": "Hacked"})
    assert r["plan"] == "PRO" and r["name"].startswith("Test Pharmacy")


def test_logo_must_be_image(shop):
    assert shop.owner.put("/api/shops/current", {"logo_data": "hello"}).status_code == 400
    png = "data:image/png;base64,iVBORw0KGgo="
    assert shop.owner.ok("put", "/api/shops/current", {"logo_data": png})["logo_data"] == png


def test_invalid_print_format(shop):
    assert shop.owner.put("/api/shops/current", {"print_format": "a3"}).status_code == 400


def test_free_plan_blocks_gst_reports(make_shop):
    s = make_shop(plan="FREE")
    assert s.owner.get("/api/gst/gstr1").status_code == 402
    assert "gst_reports" not in s.owner.ok("get", "/api/auth/me")["features"]


def test_basic_plan_allows_gst_but_not_loyalty(make_shop):
    s = make_shop(plan="BASIC")
    assert s.owner.get("/api/gst/gstr1").status_code == 200
    assert s.owner.get("/api/loyalty/top").status_code == 402


def test_regenerate_sync_key(superadmin, shop):
    k = superadmin.ok("post", f"/api/shops/{shop.id}/regenerate-sync-key")["sync_key"]
    assert k != shop.shop["sync_key"]
