"""Portfolio of the Giant Valor Brasil index (Giant Steps; tracked by the XVAL11 ETF):
https://files.gscap.com.br/download/etf/value/carteiras

CSV `data,ativo,setor,peso,quantidade` of the latest day only (served as `<YYYYMMDD>_carteira.csv`; query parameters
are ignored), so a day not fetched while it is the latest one is lost. `ativo` is a B3 ticker (no ISIN), `peso` a
fraction (sums to 1) and `quantidade` the index's theoretical share count, not XVAL11's (presumably constant between
monthly rebalances). No prices or values.
"""

import csv
import gzip
import hashlib
import io
import sqlite3
from datetime import date
from pathlib import Path

import httpx

from etf_history import db, http
from etf_history.dates import now
from etf_history.refs import Refs
from etf_history.sources.common import Result

SOURCE = "daily"
INDEX = True  # an index, not a fund: left out of the report's joint buy/sell sections
URL = {"GS-VALOR-BR": "https://files.gscap.com.br/download/etf/value/carteiras"}
COLUMNS = ["data", "ativo", "setor", "peso", "quantidade"]


def url(fund: str) -> str:
    return URL[fund]


def _float(value: str | None) -> float | None:
    value = (value or "").strip()
    try:
        return float(value) if value else None
    except ValueError:
        return None


def parse(data: bytes, refs: Refs | None = None, *, fund: str | None = None) -> tuple[str, list[dict]]:
    """Return (as_of, rows), one row per index member; every member is a B3 share or unit, so all are stored."""
    refs = refs or Refs()
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    if reader.fieldnames != COLUMNS:
        raise ValueError(f"unexpected columns {reader.fieldnames}")
    lines = [r for r in reader if (r["ativo"] or "").strip()]
    if not lines:
        raise ValueError("empty portfolio")
    dates = {r["data"].strip() for r in lines}
    if len(dates) != 1:
        raise ValueError(f"several dates in one file: {sorted(dates)}")
    as_of = date.fromisoformat(dates.pop()).isoformat()

    rows, seen = [], {}
    for r in lines:
        ticker = r["ativo"].strip().upper()
        key = ticker
        if key in seen:
            seen[key] += 1
            key = f"{key}#{seen[key]}"
        else:
            seen[key] = 1
        rows.append(
            {
                "key": key,
                "isin": None,
                "ticker": ticker,
                "source_ticker": r["ativo"].strip(),
                "name": None,
                **refs.classify_ticker(ticker),
                "sedol": None,
                "shares": _float(r["quantidade"]),
                "value_usd": None,
                "value_local": None,
                "weight": _float(r["peso"]),
            }
        )
    return as_of, rows


def raw_path(raw_dir: Path, fund: str, day: date) -> Path:
    return raw_dir / "daily" / fund / f"{day:%Y}" / f"{day:%Y%m%d}.csv.gz"


def _load(conn: sqlite3.Connection, *, fund: str, as_of: str, rows: list[dict], path: Path, data_dir: Path, sha: str):
    db.replace_snapshot(
        conn,
        fund=fund,
        as_of=as_of,
        source=SOURCE,
        fetched_at=now().isoformat(timespec="seconds"),
        file_path=str(path.relative_to(data_dir)),
        sha256=sha,
        rows=rows,
    )


def ingest_latest(conn: sqlite3.Connection, client: httpx.Client, *, fund: str, data_dir: Path, refs: Refs) -> Result:
    """Download, archive and load the latest day."""
    data = http.fetch(client, url(fund))
    if data is None:
        return Result("missing")
    as_of, rows = parse(data, refs, fund=fund)
    sha = hashlib.sha256(data).hexdigest()
    if db.snapshot_sha(conn, fund, as_of, SOURCE) == sha:
        return Result("unchanged", as_of)
    path = raw_path(data_dir / "raw", fund, date.fromisoformat(as_of))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(data))
    _load(conn, fund=fund, as_of=as_of, rows=rows, path=path, data_dir=data_dir, sha=sha)
    return Result("loaded", as_of, len(rows))


def reload_raw(conn: sqlite3.Connection, *, fund: str, data_dir: Path, refs: Refs) -> int:
    """Re-parse every archived raw file (after a parser or seed change) without downloading."""
    count = 0
    for path in sorted((data_dir / "raw" / "daily" / fund).glob("*/*.csv.gz")):
        data = gzip.decompress(path.read_bytes())
        as_of, rows = parse(data, refs, fund=fund)
        sha = hashlib.sha256(data).hexdigest()
        _load(conn, fund=fund, as_of=as_of, rows=rows, path=path, data_dir=data_dir, sha=sha)
        count += 1
    return count
