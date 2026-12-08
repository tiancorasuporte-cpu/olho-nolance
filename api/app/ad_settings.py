"""How sponsor images rotate on the clips ("propagandas")."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import AppSetting

MODE_KEY = "ad_rotation_mode"
SECONDS_KEY = "ad_rotation_seconds"
MODES = ("replay", "time")
DEFAULT_MODE = "replay"
DEFAULT_SECONDS = 5
MIN_SECONDS, MAX_SECONDS = 2, 30
# Active ads per strip (top or bottom) in the same scope (camera, venue or global)
MAX_ACTIVE_ADS = 9


@dataclass
class AdRotation:
    mode: str = DEFAULT_MODE  # replay: random pick per lance | time: take turns during the lance
    seconds: int = DEFAULT_SECONDS


def get_ad_rotation(db: Session) -> AdRotation:
    mode_row = db.get(AppSetting, MODE_KEY)
    sec_row = db.get(AppSetting, SECONDS_KEY)
    mode = mode_row.value if mode_row and mode_row.value in MODES else DEFAULT_MODE
    try:
        seconds = int(sec_row.value) if sec_row else DEFAULT_SECONDS
    except ValueError:
        seconds = DEFAULT_SECONDS
    return AdRotation(mode=mode, seconds=max(MIN_SECONDS, min(seconds, MAX_SECONDS)))


def set_ad_rotation(db: Session, mode: str, seconds: int) -> AdRotation:
    for key, value in ((MODE_KEY, mode), (SECONDS_KEY, str(seconds))):
        row = db.get(AppSetting, key)
        if row:
            row.value = value
        else:
            db.add(AppSetting(key=key, value=value))
    db.commit()
    return get_ad_rotation(db)
