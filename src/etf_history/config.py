import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).parents[2]
DEFAULT_FUNDS = "DFEV,AVES,GS-VALOR-BR"  # order = dashboard order


@dataclass(frozen=True)
class Settings:
    db_path: Path
    data_dir: Path
    seeds_dir: Path
    funds: tuple[str, ...]
    sec_user_agent: str  # "Name email" contact SEC requires for N-PORT downloads; empty = N-PORT disabled
    sync_from: str  # rsync source of data/ (the collector Pi) copied by `sync`; empty = no sync
    telegram_token: str = ""  # bot token from @BotFather; empty (or no chat id) = `notify` only logs the report
    telegram_chat_id: str = ""

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"


def _dotenv(path: Path) -> dict[str, str]:
    """KEY=value lines of the repository's .env (git-ignored); comments and blanks skipped."""
    if not path.exists():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def load() -> Settings:
    # Real environment variables win over .env.
    env = _dotenv(REPO_ROOT / ".env") | dict(os.environ)
    data_dir = Path(env.get("ETF_HISTORY_DATA_DIR", REPO_ROOT / "data")).expanduser()
    return Settings(
        db_path=Path(env.get("ETF_HISTORY_DB", data_dir / "etf.db")).expanduser(),
        data_dir=data_dir,
        seeds_dir=Path(env.get("ETF_HISTORY_SEEDS_DIR", REPO_ROOT / "seeds")).expanduser(),
        funds=tuple(f.strip().upper() for f in env.get("ETF_HISTORY_FUNDS", DEFAULT_FUNDS).split(",") if f.strip()),
        sec_user_agent=env.get("ETF_HISTORY_SEC_USER_AGENT", ""),
        sync_from=env.get("ETF_HISTORY_SYNC_FROM", ""),
        telegram_token=env.get("ETF_HISTORY_TELEGRAM_TOKEN", ""),
        telegram_chat_id=env.get("ETF_HISTORY_TELEGRAM_CHAT_ID", ""),
    )


def set_dotenv(key: str, value: str, path: Path = REPO_ROOT / ".env") -> None:
    """Write KEY="value" into the repository's .env, replacing an existing KEY line."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() != key]
    path.write_text("\n".join([*lines, f'{key}="{value}"']) + "\n", encoding="utf-8")
