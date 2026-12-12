"""Where each fund's holdings come from."""

from types import ModuleType

from etf_history.sources import avantis, dimensional, giantsteps, nport, wayback

# dimensional: one CSV per day, whole history downloadable. avantis and giantsteps: latest day only.
BY_FUND: dict[str, ModuleType] = {"DFEV": dimensional, "AVES": avantis, "GS-VALOR-BR": giantsteps}


def for_fund(fund: str) -> ModuleType:
    """Source module of a fund; any fund not listed is assumed to be a Dimensional ETF."""
    return BY_FUND.get(fund, dimensional)


def latest_only(fund: str) -> bool:
    """The fund's source publishes only the latest day (no date to ask for): Avantis, Giant Steps."""
    return hasattr(for_fund(fund), "ingest_latest")


def is_index(fund: str) -> bool:
    """An index portfolio rather than a fund (Giant Valor Brasil): its share counts are theoretical, not trades, so
    it stays out of the report's joint buy/sell sections."""
    return getattr(for_fund(fund), "INDEX", False)


# Extra sources for funds whose own source has no history (each module: SOURCE, backfill, reload_raw).
HISTORY: dict[str, tuple[ModuleType, ...]] = {"AVES": (wayback, nport)}


def reloaders(fund: str) -> list[ModuleType]:
    """Every module whose raw files hold this fund's snapshots."""
    return [for_fund(fund), *HISTORY.get(fund, ())]
