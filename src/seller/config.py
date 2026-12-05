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

    @property
    def db_path(self) -> Path:
        return self.data / "seller.db"

    @property
    def dry_run(self) -> bool:
        return not self.resend_key


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load(env_file: Path | None = None) -> Settings:
    """Reads .env from the working folder, else from the project folder, so a scheduled task works from anywhere.
    A relative SELLER_DATA is taken from the project folder for the same reason."""
    _load_dotenv(env_file or (Path(".env") if Path(".env").is_file() else PROJECT_ROOT / ".env"))
    data = Path(os.environ.get("SELLER_DATA", "data"))
    e = os.environ.get
    return Settings(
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
    )


def _under_root(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path
