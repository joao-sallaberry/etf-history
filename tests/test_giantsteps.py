import gzip
from pathlib import Path

import pytest

from etf_history import db, refs, sources
from etf_history.sources import giantsteps

FIXTURES = Path(__file__).parent / "fixtures"
SEEDS = Path(__file__).parents[1] / "seeds"
DATA = (FIXTURES / "gs-valor-br_20261210.csv").read_bytes()


def rows_by_key(refs_=None):
    as_of, rows = giantsteps.parse(DATA, refs_, fund="GS-VALOR-BR")
    return as_of, {r["key"]: r for r in rows}


def test_url_and_registry():
    assert giantsteps.url("GS-VALOR-BR") == "https://files.gscap.com.br/download/etf/value/carteiras"
    assert sources.for_fund("GS-VALOR-BR") is giantsteps
    assert sources.latest_only("GS-VALOR-BR") and sources.latest_only("AVES") and not sources.latest_only("DFEV")
    assert sources.is_index("GS-VALOR-BR") and not sources.is_index("AVES")


def test_parse():
    as_of, rows = rows_by_key()
    assert as_of == "2026-12-10"
    assert len(rows) == 60
    goau = rows["GOAU4"]
    assert (goau["ticker"], goau["company"], goau["kind"], goau["country"], goau["share_ratio"]) == (
        "GOAU4",
        "GOAU",
        "share",
        "BR",
        1.0,
    )
    assert goau["weight"] == pytest.approx(0.045971)
    assert goau["shares"] == pytest.approx(282159.303002533)
    assert goau["isin"] is None and goau["value_usd"] is None and goau["name"] is None
    assert rows["ENGI11"]["kind"] == "unit"
    assert sum(r["weight"] for r in rows.values()) == pytest.approx(1)


def test_company_uses_aliases():
    r = refs.Refs(aliases={"NTCO": "NATU"})
    assert r.classify_ticker("NTCO3")["company"] == "NATU"
    assert r.classify_ticker("MOVI1")["kind"] == "right"


def test_rejects_other_files():
    with pytest.raises(ValueError, match="columns"):
        giantsteps.parse(b"date,ticker,weight\n2026-12-10,PETR4,1\n")
    with pytest.raises(ValueError, match="empty"):
        giantsteps.parse(b"data,ativo,setor,peso,quantidade\n")
    two = DATA + b"2026-12-11,PETR4,Energy,0.01,1\n"
    with pytest.raises(ValueError, match="several dates"):
        giantsteps.parse(two)


class FakeClient:
    def __init__(self, data: bytes):
        self.data = data

    def get(self, url):
        import httpx

        return httpx.Response(200, content=self.data, request=httpx.Request("GET", url))


def test_ingest_and_reload(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.init(conn)
    r = refs.load(SEEDS)
    result = giantsteps.ingest_latest(conn, FakeClient(DATA), fund="GS-VALOR-BR", data_dir=tmp_path, refs=r)
    assert (result.status, result.as_of, result.rows) == ("loaded", "2026-12-10", 60)
    raw = tmp_path / "raw" / "daily" / "GS-VALOR-BR" / "2026" / "20261210.csv.gz"
    assert gzip.decompress(raw.read_bytes()) == DATA
    again = giantsteps.ingest_latest(conn, FakeClient(DATA), fund="GS-VALOR-BR", data_dir=tmp_path, refs=r)
    assert again.status == "unchanged"
    assert giantsteps.reload_raw(conn, fund="GS-VALOR-BR", data_dir=tmp_path, refs=r) == 1
    n, companies = conn.execute(
        "select count(*), count(distinct company) from holding where fund = 'GS-VALOR-BR' and as_of = '2026-12-10'"
    ).fetchone()
    assert (n, companies) == (60, 60)
