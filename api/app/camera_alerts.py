"""E-mail admins when a camera goes offline or comes back."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.auth import parse_venue_ids
from app.email_settings import get_email_config
from app.mailer import send_email
from app.models import AppSetting, Camera, User

logger = logging.getLogger(__name__)
# Brasília (no DST since 2019); avoids needing tzdata in the slim image
LOCAL_TZ = timezone(timedelta(hours=-3))
ALERT_EMAILS_KEY = "camera_alert_emails"


def get_alert_emails(db: Session) -> list[str]:
    row = db.get(AppSetting, ALERT_EMAILS_KEY)
    raw = row.value if row else ""
    return [e.strip() for e in raw.replace(";", ",").replace("\n", ",").split(",") if "@" in e]


def set_alert_emails(db: Session, emails: list[str]) -> list[str]:
    value = ",".join(dict.fromkeys(e.strip() for e in emails if "@" in e))
    row = db.get(AppSetting, ALERT_EMAILS_KEY)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=ALERT_EMAILS_KEY, value=value))
    db.commit()
    return get_alert_emails(db)


def _recipients(db: Session, cam: Camera) -> list[str]:
    users = (
        db.query(User)
        .filter(User.active.is_(True))
        .filter(User.role.in_(("superadmin", "admin")))
        .filter(User.email.isnot(None))
        .all()
    )
    out: list[str] = list(get_alert_emails(db))
    for u in users:
        venues = parse_venue_ids(u.venue_ids)
        if u.role == "admin" and venues and cam.venue_id not in venues:
            continue
        if u.email and u.email not in out:
            out.append(u.email)
    return out


def notify_camera_change(db: Session, cam: Camera, online: bool, reason: str | None = None) -> None:
    """Queue the alert in a thread so the stream watchdog never waits on SMTP."""
    cfg = get_email_config(db)
    if not cfg.configured:
        return
    to = _recipients(db, cam)
    if not to:
        return
    venue = cam.venue.name if cam.venue else f"Arena {cam.venue_id}"
    now = datetime.now(LOCAL_TZ).strftime("%d/%m/%Y %H:%M")
    if online:
        subject = f"Câmera online de novo: {cam.name} ({venue})"
        text = f"A câmera {cam.name} ({venue}) voltou a gravar em {now}. Os lances dela já funcionam."
    else:
        subject = f"Câmera offline: {cam.name} ({venue})"
        text = (
            f"A câmera {cam.name} ({venue}) ficou offline em {now}.\n"
            f"Motivo: {reason or 'sem sinal RTSP'}\n\n"
            "Os lances dessa câmera ficam bloqueados até ela voltar. O sistema tenta "
            "reconectar sozinho e avisa por e-mail quando ela voltar.\n"
            "Confira energia, cabo de rede e se a câmera responde na rede."
        )

    def _send() -> None:
        for addr in to:
            try:
                send_email(cfg, addr, subject, text)
            except Exception:
                logger.exception("Falha ao enviar alerta de câmera para %s", addr)

    threading.Thread(target=_send, name=f"cam-alert-{cam.id}", daemon=True).start()
