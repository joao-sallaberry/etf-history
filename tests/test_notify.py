import json
from datetime import date, timedelta

import pytest

from etf_history import config, db, notify
from etf_history.dates import now
from etf_history.refs import Refs

DAY = date(2026, 10, 26)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.init(c)
    return c


def put(conn, fund, day, shares, source="daily"):
    """One snapshot: {company: shares} as local shares (ratio 1)."""
    rows = [
        {c: None for c in db.HOLDING_COLUMNS}
        | {"key": f"BR{company}ACNOR0", "company": company, "kind": "share", "share_ratio": 1, "shares": n}
        | {"name": f"{company} SA", "isin": f"BR{company}ACNOR0"}
        for company, n in shares.items()
    ]
    db.replace_snapshot(
        conn, fund=fund, as_of=day.isoformat(), source=source, fetched_at="t", file_path="x", sha256="x", rows=rows
    )


def settings(tmp_path):
    return config.Settings(
        db_path=tmp_path / "t.db",
        data_dir=tmp_path,
        seeds_dir=tmp_path,
        funds=("DFEV", "AVES"),
        sec_user_agent="",
        sync_from="",
    )


def test_both_bought_sold_and_threshold(conn):
    start = DAY - timedelta(days=20)
    put(conn, "DFEV", start, {"PETR": 100, "VALE": 100, "SMTO": 100, "ITUB": 100})
    put(conn, "DFEV", DAY, {"PETR": 110, "VALE": 90, "SMTO": 103, "ITUB": 120, "TIMS": 5})
    put(conn, "AVES", start, {"PETR": 50, "VALE": 50, "SMTO": 50})
    put(conn, "AVES", DAY, {"PETR": 60, "VALE": 40, "SMTO": 60, "TIMS": 7})
    r = notify.trades(conn, ["DFEV", "AVES"], DAY)
    assert set(r.bought) == {("bought", "PETR"), ("bought", "TIMS")}  # SMTO +3% in DFEV: below the 5% threshold
    assert set(r.sold) == {("sold", "VALE")}
    assert "DFEV +10.0%, AVES +20.0%" in r.bought[("bought", "PETR")]
    assert "DFEV new, AVES new" in r.bought[("bought", "TIMS")]
    # ITUB: only DFEV holds it → not joint; entries listed per fund
    assert ("entry", "DFEV", "TIMS") in r.entries and ("entry", "AVES", "TIMS") in r.entries
    assert r.entries[("entry", "DFEV", "TIMS")] == "TIMS · TIMS SA (DFEV)" and not r.exits


def test_same_factor_in_every_fund_is_a_corporate_event(conn):
    start = DAY - timedelta(days=10)
    put(conn, "DFEV", start, {"NATU": 100, "PETR": 100})
    put(conn, "DFEV", DAY, {"NATU": 4760, "PETR": 300})
    put(conn, "AVES", start, {"NATU": 10, "PETR": 100})
    put(conn, "AVES", DAY, {"NATU": 476, "PETR": 160})
    r = notify.trades(conn, ["DFEV", "AVES"], DAY)
    assert set(r.events) == {("event", "NATU")}
    assert set(r.bought) == {("bought", "PETR")}  # ×3 and ×1.6: different factors, real buys


def test_fund_with_one_day_in_the_window_is_left_out(conn):
    put(conn, "DFEV", DAY - timedelta(days=10), {"PETR": 100})
    put(conn, "DFEV", DAY, {"PETR": 200})
    put(conn, "AVES", DAY - timedelta(days=60), {"PETR": 10}, source="archive")  # outside the window
    put(conn, "AVES", DAY, {"PETR": 20})
    r = notify.trades(conn, ["DFEV", "AVES"], DAY)
    assert r.sparse == ["AVES"]
    assert not r.bought  # one fund compared: no joint section


def test_window_uses_the_first_day_inside_it():
    days = [date(2026, 6, 15), date(2026, 7, 29), date(2026, 10, 22), date(2026, 10, 26)]
    assert notify.window(days, DAY) == (date(2026, 10, 22), DAY)
    assert notify.window(days, date(2026, 8, 10)) is None  # only 07-29 in the 30 days ending there


def test_previous_morning_skips_weekends():
    assert DAY.weekday() == 0
    assert notify.previous_morning(DAY) == DAY - timedelta(days=3)  # Monday → Friday
    assert notify.previous_morning(DAY + timedelta(days=1)) == DAY
    assert not notify.is_report_day(DAY - timedelta(days=1))


def test_new_items_against_the_previous_morning(conn, tmp_path):
    put(conn, "DFEV", DAY - timedelta(days=10), {"PETR": 100, "VALE": 100})
    put(conn, "AVES", DAY - timedelta(days=10), {"PETR": 100, "VALE": 100})
    put(conn, "DFEV", DAY - timedelta(days=3), {"PETR": 120, "VALE": 100})  # Friday, the previous report morning
    put(conn, "AVES", DAY - timedelta(days=3), {"PETR": 120, "VALE": 100})
    put(conn, "DFEV", DAY, {"PETR": 120, "VALE": 120})
    put(conn, "AVES", DAY, {"PETR": 120, "VALE": 120})
    r = notify.build(conn, settings(tmp_path), Refs(), DAY)
    assert r.new == {("bought", "VALE")}  # PETR was already there on Friday
    text = notify.render(r)
    assert "Both bought (2, 1 new)\n• 🆕 VALE · VALE SA: DFEV +20.0%, AVES +20.0%\n• Recent: PETR" in text


def test_repeated_entries_fold_into_one_line_per_section():
    r = notify.Report(DAY)
    for fund, company in [("DFEV", "MYPK"), ("DFEV", "PFRM"), ("AVES", "SANB"), ("DFEV", "VIVA")]:
        r.entries[("entry", fund, company)] = f"{company} · {company} SA ({fund})"
    r.new = {("entry", "DFEV", "VIVA")}
    text = notify.render(r)
    assert "Entered (4, 1 new)\n• 🆕 VIVA · VIVA SA (DFEV)\n• Recent: MYPK, PFRM (DFEV) · SANB (AVES)" in text
    r.new = set()
    assert "Entered (4)\n• Recent:" in notify.render(r)


def test_health(conn):
    put(conn, "DFEV", DAY - timedelta(days=1), {"PETR": 1})
    put(conn, "AVES", DAY - timedelta(days=10), {"PETR": 1})
    db.set_meta(conn, "catchup_started", now().isoformat(timespec="seconds"))
    problems = notify.health(conn, ["DFEV", "AVES"], DAY, check_catchup=True)
    assert problems[0].startswith("AVES: last day 2026-10-16, 5 weekdays")
    assert "did not finish" in problems[1]
    finished = {"at": now().isoformat(timespec="seconds"), "errors": 1, "failed": ["AVES"]}
    db.set_meta(conn, "catchup_finished", json.dumps(finished))
    assert "failed for AVES" in notify.health(conn, ["DFEV"], DAY, check_catchup=True)[0]
    finished["errors"], finished["failed"] = 0, []
    db.set_meta(conn, "catchup_finished", json.dumps(finished))
    assert notify.health(conn, ["DFEV"], DAY, check_catchup=True) == []


def test_telegram_chunks_split_at_lines():
    from etf_history import telegram

    text = "\n".join(f"line {i:03d}" for i in range(100))  # 8 chars + newline each
    parts = telegram.chunks(text, limit=90)
    assert all(len(p) <= 90 for p in parts)
    assert "\n".join(parts) == text
    assert telegram.chunks("x" * 25, limit=10) == ["x" * 10, "x" * 10, "x" * 5]


def test_set_dotenv_replaces_the_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text('A="1"\nETF_HISTORY_TELEGRAM_CHAT_ID="old"\n')
    config.set_dotenv("ETF_HISTORY_TELEGRAM_CHAT_ID", "123", env)
    assert env.read_text() == 'A="1"\nETF_HISTORY_TELEGRAM_CHAT_ID="123"\n'


def test_index_stays_out_of_joint_sections(conn):
    start = DAY - timedelta(days=20)
    put(conn, "DFEV", start, {"PETR": 100})
    put(conn, "DFEV", DAY, {"PETR": 120})
    put(conn, "AVES", start, {"PETR": 50})
    put(conn, "AVES", DAY, {"PETR": 60})
    put(conn, "GS-VALOR-BR", start, {"PETR": 10, "GOAU": 10})  # index: weights move, share counts only on rebalances
    put(conn, "GS-VALOR-BR", DAY, {"PETR": 10, "TEND": 10})
    r = notify.trades(conn, ["DFEV", "AVES", "GS-VALOR-BR"], DAY)
    assert set(r.bought) == {("bought", "PETR")}  # GS-VALOR-BR's unchanged PETR does not block the joint buy
    assert "GS-VALOR-BR" not in r.bought[("bought", "PETR")]
    assert ("entry", "GS-VALOR-BR", "TEND") in r.entries and ("exit", "GS-VALOR-BR", "GOAU") in r.exits
    assert "Both bought" in notify.render(r)


def test_company_without_name_has_a_bare_label(conn):
    start = DAY - timedelta(days=20)
    put(conn, "GS-VALOR-BR", start, {"PETR": 10})
    put(conn, "GS-VALOR-BR", DAY, {"PETR": 10, "TEND": 10})
    conn.execute("update holding set name = null where fund = 'GS-VALOR-BR'")
    r = notify.trades(conn, ["GS-VALOR-BR"], DAY)
    assert r.entries[("entry", "GS-VALOR-BR", "TEND")] == "TEND (GS-VALOR-BR)"
