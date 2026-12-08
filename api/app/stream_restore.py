"""Keep camera streams healthy: auto-offline when RTSP dies, auto-online when it returns.

`Camera.active` remains the admin intent (enabled in the venue).
`Camera.status` is the runtime state: streaming | offline | error | idle.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.camera_alerts import notify_camera_change
from app.db import SessionLocal
from app.media_client import media_client
from app.models import Camera

logger = logging.getLogger(__name__)

# ~2×20s watchdog ticks before marking offline (avoids flapping on brief glitches)
FAIL_THRESHOLD = 2
# Probe offline cameras every N ticks (~40s). The probe only opens the RTSP
# session (ffprobe); a worker is started only when the camera answers.
OFFLINE_PROBE_EVERY = 2

_fail_counts: dict[int, int] = defaultdict(int)
_offline_ticks: dict[int, int] = defaultdict(int)


def _is_healthy(status: dict | None) -> bool:
    if not status:
        return False
    if status.get("healthy") is True:
        return True
    # Older media builds without `healthy`
    return status.get("status") == "streaming" and status.get("healthy") is not False


async def _mark_offline(db: Session, cam: Camera, reason: str) -> None:
    try:
        await media_client.stop_stream(cam.id)
    except Exception:
        pass
    first_time = cam.offline_since is None
    if cam.status != "offline" or first_time:
        cam.status = "offline"
        if first_time:
            cam.offline_since = datetime.now(timezone.utc)
        db.commit()
        logger.warning("Camera offline id=%s name=%r — %s", cam.id, cam.name, reason)
        if first_time:
            try:
                notify_camera_change(db, cam, online=False, reason=reason)
            except Exception:
                logger.exception("camera alert failed id=%s", cam.id)
    _fail_counts[cam.id] = FAIL_THRESHOLD


async def _mark_streaming(db: Session, cam: Camera) -> None:
    _fail_counts[cam.id] = 0
    _offline_ticks[cam.id] = 0
    was_offline = cam.offline_since is not None
    if cam.status != "streaming" or was_offline:
        cam.status = "streaming"
        cam.offline_since = None
        db.commit()
        logger.info("Camera online again id=%s name=%r", cam.id, cam.name)
        if was_offline:
            try:
                notify_camera_change(db, cam, online=True)
            except Exception:
                logger.exception("camera alert failed id=%s", cam.id)


async def restore_active_streams() -> None:
    """Reconcile media workers with DB for every admin-enabled camera."""
    db: Session = SessionLocal()
    try:
        cameras = (
            db.query(Camera)
            .filter(Camera.active.is_(True))
            .order_by(Camera.id)
            .all()
        )
        for cam in cameras:
            try:
                status = await media_client.stream_status(cam.id)
                healthy = _is_healthy(status)

                if healthy:
                    await _mark_streaming(db, cam)
                    continue

                # Already offline: probe with backoff, don't hammer RTSP every 20s
                if cam.status == "offline":
                    _offline_ticks[cam.id] += 1
                    if _offline_ticks[cam.id] % OFFLINE_PROBE_EVERY != 0:
                        continue
                    if status is not None:
                        # A worker started on the last probe never got healthy: drop it
                        try:
                            await media_client.stop_stream(cam.id)
                        except Exception:
                            pass
                    try:
                        probe = await media_client.probe_stream(cam.rtsp_url)
                    except Exception as exc:
                        logger.debug("Offline probe error camera_id=%s: %s", cam.id, exc)
                        continue
                    if not probe.get("ok"):
                        logger.debug("Camera still offline id=%s: %s", cam.id, probe.get("error"))
                        continue
                    try:
                        await media_client.start_stream(
                            cam.id, cam.rtsp_url, cam.buffer_seconds or 30
                        )
                        # Confirmed online on the next tick once the buffer is healthy.
                        # Keep status "offline" until then so lances stay blocked.
                        _fail_counts[cam.id] = 0
                        logger.info("Camera answered probe, starting id=%s", cam.id)
                    except Exception as exc:
                        logger.debug("Start after probe failed camera_id=%s: %s", cam.id, exc)
                    continue

                # Streaming/error/idle but media unhealthy → count failures
                _fail_counts[cam.id] += 1
                if _fail_counts[cam.id] >= FAIL_THRESHOLD:
                    await _mark_offline(
                        db,
                        cam,
                        status.get("error") if status else "sem worker / buffer parado",
                    )
                    continue

                # First failure: try one restart before marking offline
                try:
                    await media_client.start_stream(
                        cam.id, cam.rtsp_url, cam.buffer_seconds or 30
                    )
                    logger.info("Restarted unhealthy stream camera_id=%s", cam.id)
                except Exception as exc:
                    cam.status = "error"
                    db.commit()
                    logger.warning("Failed to restart camera_id=%s: %s", cam.id, exc)
            except Exception as exc:
                _fail_counts[cam.id] += 1
                if _fail_counts[cam.id] >= FAIL_THRESHOLD:
                    await _mark_offline(db, cam, str(exc))
                else:
                    cam.status = "error"
                    db.commit()
                    logger.warning("Watchdog error camera_id=%s: %s", cam.id, exc)
    finally:
        db.close()


async def stream_watchdog_loop(stop: asyncio.Event) -> None:
    """Every 20s, heal streams and flip cameras offline/online as needed."""
    await asyncio.sleep(5)
    while not stop.is_set():
        try:
            await restore_active_streams()
        except Exception:
            logger.exception("stream watchdog failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=20)
        except asyncio.TimeoutError:
            continue
