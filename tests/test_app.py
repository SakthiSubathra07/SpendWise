import csv
import io
from datetime import date

import app as spendwise


def test_signup_login_and_dashboard(client, register, api_headers):
    response = register(client)
    assert response.status_code == 302
    assert client.get("/").status_code == 200

    token = api_headers(client)["X-CSRF-Token"]
    assert client.post("/logout", headers={"X-CSRF-Token": token}).status_code == 302
    response = client.get("/login")
    token = response.data.decode().split('name="csrf" value="', 1)[1].split('"', 1)[0]
    response = client.post("/login", data={
        "csrf": token,
        "email": "student@example.test",
        "password": "StrongPass123",
    })
    assert response.status_code == 302
    assert b"Safe to spend per day" in client.get("/").data


def test_user_data_isolation(client, register, api_headers):
    first = client
    assert register(first, "one@example.test").status_code == 302
    response = first.post("/api/transactions", json={
        "type": "expense", "amount": "42.50", "category": "Food & Canteen",
        "date": spendwise.ist_today().isoformat(), "note": "Private",
    }, headers=api_headers(first))
    tx_id = response.json["id"]

    second = spendwise.app.test_client()
    assert register(second, "two@example.test").status_code == 302
    assert second.get("/api/transactions").json["items"] == []
    assert second.get(f"/api/transactions/{tx_id}").status_code == 404
    assert second.delete(f"/api/transactions/{tx_id}", headers=api_headers(second)).status_code == 404


def test_transaction_validation_and_csrf(client, register, api_headers):
    register(client)
    body = {
        "type": "expense", "amount": "0", "category": "Food & Canteen",
        "date": spendwise.ist_today().isoformat(),
    }
    assert client.post("/api/transactions", json=body).status_code == 403
    response = client.post("/api/transactions", json=body, headers=api_headers(client))
    assert response.status_code == 400
    body.update(amount="1.25", category="Not a category")
    assert client.post("/api/transactions", json=body, headers=api_headers(client)).status_code == 400


def test_month_budget_tracks_expenses(client, register, api_headers):
    register(client, allowance="1000")
    response = client.post("/api/transactions", json={
        "type": "expense", "amount": "100.25", "category": "Food & Canteen",
        "date": spendwise.ist_today().isoformat(),
    }, headers=api_headers(client))
    assert response.status_code == 201
    status = client.get("/api/budgets/status?month=" + spendwise.ist_today().strftime("%Y-%m")).json
    assert status["total_paise"] == 100_000
    assert status["month_spent_paise"] == 10_025
    assert status["categories"]["Food & Canteen"]["spent_paise"] == 10_025


def test_allowance_safe_spend_includes_prior_month_cycle_expenses(client, register, api_headers, monkeypatch):
    monkeypatch.setattr(spendwise, "ist_today", lambda: date(2026, 12, 8))
    register(client, allowance="5000", allowance_day="25")
    headers = api_headers(client)
    for amount, day in (
        ("50", "2026-11-24"),
        ("100", "2026-11-25"),
        ("50", "2026-12-03"),
        ("25", "2026-12-08"),
    ):
        response = client.post("/api/transactions", json={
            "type": "expense", "amount": amount, "category": "Food & Canteen", "date": day,
        }, headers=headers)
        assert response.status_code == 201

    dashboard = client.get("/").data.decode()
    assert "₹283.82" in dashboard
    assert "₹4,825 allowance left this cycle" in dashboard


def test_recurring_generation_is_idempotent(client, register, api_headers):
    register(client)
    response = client.post("/api/recurring", json={
        "type": "income", "category": "Pocket money", "amount": "5000",
        "day_of_month": "1", "note": "Pocket money",
    }, headers=api_headers(client))
    assert response.status_code == 201
    month = spendwise.ist_today().strftime("%Y-%m")
    assert client.get(f"/api/transactions?month={month}&q=Pocket%20money").json["total"] == 1

    with spendwise.app.app_context():
        spendwise.process_recurring_rules(1)
        count = spendwise.get_db().execute(
            "SELECT COUNT(*) FROM transactions WHERE user_id=1 AND recurring_month=?", (month,)
        ).fetchone()[0]
    assert count == 1


def test_csv_export_respects_month_and_filters(client, register, api_headers):
    register(client)
    current_month = spendwise.ist_today().strftime("%Y-%m")
    previous_month = spendwise.shift_month(current_month, -1)
    today = spendwise.ist_today().isoformat()
    other_day = f"{previous_month}-15"
    for amount, category, day, note in (
        ("12.50", "Food & Canteen", today, "=SUM(1,1)"),
        ("80", "Travel", today, "Bus"),
        ("25", "Food & Canteen", other_day, "Earlier"),
    ):
        response = client.post("/api/transactions", json={
            "type": "expense", "amount": amount, "category": category, "date": day, "note": note,
        }, headers=api_headers(client))
        assert response.status_code == 201

    response = client.get(f"/api/export.csv?month={current_month}&category=Food%20%26%20Canteen")
    assert response.status_code == 200
    assert f"spendwise-transactions-{current_month}.csv" in response.headers["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True).lstrip("\ufeff"))))
    assert len(rows) == 1
    assert rows[0]["Amount (INR)"] == "12.50"
    assert rows[0]["Note"].startswith("'=")


def test_theme_preference_is_saved(client, register, api_headers):
    register(client)
    response = client.put("/api/theme", json={"theme": "dark"}, headers=api_headers(client))
    assert response.status_code == 200
    assert b'data-theme="dark"' in client.get("/").data
    assert client.put("/api/theme", json={"theme": "neon"}, headers=api_headers(client)).status_code == 400
