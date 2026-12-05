"""Settings, read from the environment (and a .env file beside the working directory, when there is one)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Packages sold, by Stripe amount in cents: name, confirmed sends, price in dollars. The amount is how a payment is matched,
# so a payment link needs no extra metadata.
PACKAGES: dict[int, tuple[str, int, int]] = {
    7900: ("pilot", 50, 79),
    19900: ("standard", 150, 199),
    6900: ("topup", 50, 69),
}
REFERRAL_CREDIT_SENDS = 15  # about $20 of sends at Standard prices
LOW_BALANCE_SHARE = 0.2


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    brand: str = "Sahl Apply"
    public_url: str = "http://localhost:8000"
    address: str = ""
    from_email: str = "Sahl Apply <hello@example.com>"
    reply_to: str = ""
    resend_key: str = ""
    stripe_secret: str = ""
    links: dict[str, str] = field(default_factory=dict)
    data: Path = Path("data")
    admin_token: str = ""
    operator_email: str = ""
    clients_dir: Path = Path("clients")
    aihawk_batch: str = "aihawk-batch"
    aihawk_library: str = ""
    model_env: dict[str, str] = field(default_factory=dict)
    buffer_key: str = ""
    buffer_channels: tuple[str, ...] = ()
    shortlist_size: int = 25
    auto_approve_hours: int = 48
    reports_per_run: int = 3
    # Outreach. Cold mail never goes through Resend (its policy forbids cold outreach): it goes through COLD_SMTP_*,
    # a mailbox on a separate domain, or into data/outbox when that is not set.
    cold_smtp_host: str = ""
    cold_smtp_port: int = 587
    cold_smtp_user: str = ""
    cold_smtp_password: str = ""
    cold_from_email: str = ""
    cold_reply_to: str = ""
    cold_daily_cap: int = 20
    prospect_feeds: tuple[str, ...] = ()
    monitor_feeds: tuple[str, ...] = ()
    drafts_per_day: int = 8
    draft_model: str = "claude-opus-5-5"
    anthropic_key: str = ""
    # Pilot mode: no site, no Resend, no scheduled sequences. One Gmail sends everything; people unsubscribe by replying.
    pilot: bool = False
    form_url: str = ""
    sender_name: str = ""

    @property
    def db_path(self) -> Path:
        return self.data / "seller.db"

    @property
    def dry_run(self) -> bool:
        return not self.resend_key

    @property
    def cold_dry_run(self) -> bool:
        return not self.cold_smtp_host


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load(env_file: Path | None = None) -> Settings:
    """Reads .env from the working folder, else from the project folder, so a scheduled task works from anywhere.
    A relative SELLER_DATA is taken from the project folder for the same reason."""
    _load_dotenv(env_file or (Path(".env") if Path(".env").is_file() else PROJECT_ROOT / ".env"))
    values = _values()
    return Settings(**(values | _pilot(os.environ.get)))


def _values() -> dict[str, object]:
    data = Path(os.environ.get("SELLER_DATA", "data"))
    e = os.environ.get
    return dict(
        brand=e("BRAND_NAME", "Sahl Apply"),
        public_url=e("PUBLIC_URL", "http://localhost:8000").rstrip("/"),
        address=e("BUSINESS_ADDRESS", ""),
        from_email=e("FROM_EMAIL", "Sahl Apply <hello@example.com>"),
        reply_to=e("REPLY_TO", ""),
        resend_key=e("RESEND_API_KEY", ""),
        stripe_secret=e("STRIPE_WEBHOOK_SECRET", ""),
        links={name: e(f"STRIPE_LINK_{name.upper()}", "") for name in ("pilot", "standard", "topup")},
        data=_under_root(data),
        admin_token=e("ADMIN_TOKEN", ""),
        operator_email=e("OPERATOR_EMAIL", ""),
        clients_dir=_under_root(Path(e("CLIENTS_DIR", "clients"))),
        aihawk_batch=e("AIHAWK_BATCH", "aihawk-batch"),
        aihawk_library=e("AIHAWK_LIBRARY", ""),
        model_env={k: v for k, v in os.environ.items() if k.endswith("_API_KEY") and k not in ("RESEND_API_KEY", "BUFFER_API_KEY")},
        buffer_key=e("BUFFER_API_KEY", ""),
        buffer_channels=tuple(c.strip() for c in e("BUFFER_CHANNEL_IDS", "").split(",") if c.strip()),
        shortlist_size=int(e("SHORTLIST_SIZE", "25")),
        auto_approve_hours=int(e("AUTO_APPROVE_HOURS", "48")),
        reports_per_run=int(e("REPORTS_PER_RUN", "3")),
        cold_smtp_host=e("COLD_SMTP_HOST", ""),
        cold_smtp_port=int(e("COLD_SMTP_PORT", "587")),
        cold_smtp_user=e("COLD_SMTP_USER", ""),
        cold_smtp_password=e("COLD_SMTP_PASSWORD", ""),
        cold_from_email=e("COLD_FROM_EMAIL", ""),
        cold_reply_to=e("COLD_REPLY_TO", ""),
        cold_daily_cap=int(e("COLD_DAILY_CAP", "20")),
        prospect_feeds=_list(e("PROSPECT_FEEDS", DEFAULT_PROSPECT_FEEDS)),
        monitor_feeds=_list(e("MONITOR_FEEDS", DEFAULT_MONITOR_FEEDS)),
        drafts_per_day=int(e("DRAFTS_PER_DAY", "8")),
        draft_model=e("DRAFT_MODEL", "claude-opus-5-5"),
        anthropic_key=e("ANTHROPIC_API_KEY", ""),
    )


def _pilot(e) -> dict[str, object]:
    """PILOT_MODE=1 with GMAIL_ADDRESS and GMAIL_APP_PASSWORD fills in the cold mailbox from the Gmail account and lowers
    the daily cap to PILOT_DAILY (10). Every other setting keeps its own variable."""
    if e("PILOT_MODE", "").strip().lower() not in ("1", "true", "yes", "on"):
        return {}
    gmail = e("GMAIL_ADDRESS", "").strip()
    name = e("SENDER_NAME", "").strip()
    out: dict[str, object] = {"pilot": True, "form_url": e("FORM_URL", "").strip(), "sender_name": name,
                              "cold_daily_cap": int(e("PILOT_DAILY", "10"))}
    if gmail:
        out |= {"cold_smtp_host": "smtp.gmail.com", "cold_smtp_port": 587, "cold_smtp_user": gmail,
                "cold_smtp_password": e("GMAIL_APP_PASSWORD", "").replace(" ", ""),
                "cold_from_email": f"{name} <{gmail}>" if name else gmail}
    return out


# Hacker News' monthly "Who wants to be hired?" thread, where people post their own contact details to be reached.
DEFAULT_PROSPECT_FEEDS = "https://hnrss.org/whoishiring/hired.jsonfeed?count=100"
# New HN comments on job-search topics. Reddit feeds can be added; read docs/outreach.md first.
DEFAULT_MONITOR_FEEDS = ",".join(
    f"https://hnrss.org/newcomments.jsonfeed?q={q}&count=50" for q in ("new+grad", "entry+level+job", "job+applications", "job+search")
)


def _list(value: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in value.split(",") if v.strip())


def _under_root(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path
