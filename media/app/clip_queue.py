"""Vertical (Stories/Status) clip rendering, run in a background queue.

The 30s snapshot is cut synchronously when the button is pressed (the ring buffer
moves on); only the heavy 1080x1920 re-encode is queued. Jobs are persisted as
`{clip_id}.job.json` next to the raw file so they survive a media restart.
"""

import json
import logging
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Instagram Stories / WhatsApp Status: 9:16
OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
TOP_BAR_H = 240
# Bottom sponsors: PNG overlays only (no solid/semi-transparent bar).
BOTTOM_LOGO_H = 280
# Bottom sponsors shown at the same time (side by side)
BOTTOM_SLOTS = 3
ACCENT_LINE_H = 6
BAR_PADDING = 16
BAR_COLOR = "0x0a0a0a"
ACCENT_COLOR = "0xff6b00"
WATERMARK_PATH = Path(__file__).parent / "assets" / "watermark.png"
WATERMARK_W = 240
WATERMARK_MARGIN = 24
WATERMARK_OPACITY = 0.75

# ultrafast, threads auto: measured 3.5x faster end to end than 2 threads + RGBA
# compositing (43s → 12s for a 30s lance on the 8-vCPU prod VM, live running).
CPU_ENCODE = [
    "-c:v", "libx264", "-preset", "ultrafast", "-tune", "fastdecode",
    "-profile:v", "baseline", "-level", "4.1",
    "-threads", "0",
    "-crf", "23", "-maxrate", "4M", "-bufsize", "8M",
]
NVENC_ENCODE = [
    "-c:v", "h264_nvenc", "-preset", "p4", "-profile:v", "high", "-level", "4.1",
    "-rc", "vbr", "-cq", "23", "-b:v", "3500k", "-maxrate", "4M", "-bufsize", "8M",
]


@lru_cache
def nvenc_available() -> bool:
    if settings.clip_encoder == "cpu":
        return False
    try:
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.2",
                "-c:v", "h264_nvenc", "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        ok = result.returncode == 0
    except Exception:
        ok = False
    if settings.clip_encoder == "nvenc" and not ok:
        logger.warning("CLIP_ENCODER=nvenc but NVENC is not usable — falling back to CPU")
    return ok


def encoder_name() -> str:
    return "nvenc" if nvenc_available() else "cpu"


def probe_duration(path: Path) -> float:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return float((result.stdout or "").strip() or "0") or 0.0
    except Exception:
        return 0.0


def _ad_file(name: Optional[str]) -> Optional[Path]:
    if not name:
        return None
    candidate = Path(settings.ads_path) / Path(name).name
    return candidate if candidate.is_file() else None


def render_vertical(
    src: Path,
    dest: Path,
    top_path: Optional[Path],
    bottom_paths: list[Path],
    clip_seconds: int,
    use_nvenc: bool,
    top_pool: Optional[list[Path]] = None,
    rotation_seconds: int = 0,
) -> subprocess.CompletedProcess:
    """1080x1920: optional top banner + video + floating PNG sponsors + watermark.

    Images are single-frame inputs (no -loop) held with eof_action=repeat — looping
    image inputs made ffmpeg hang.

    Rotation ("por tempo"): with rotation_seconds > 0 the top banner cycles through
    `top_pool` and the bottom sponsors cycle in groups of BOTTOM_SLOTS, each turn
    lasting rotation_seconds (overlay enable= windows).
    """
    rotate = rotation_seconds > 0
    top_list = [p for p in (top_pool or []) if p] if rotate else []
    if rotate and not top_list and top_path:
        top_list = [top_path]
    if not rotate:
        top_list = [top_path] if top_path else []
        bottom_groups = [bottom_paths[:BOTTOM_SLOTS]] if bottom_paths else []
    elif len(bottom_paths) <= BOTTOM_SLOTS:
        # Up to 3 fit side by side: all fixed for the whole clip
        bottom_groups = [bottom_paths] if bottom_paths else []
    else:
        # More than 3: turns of 3, always filling the 3 slots (wraps around the pool)
        n = len(bottom_paths)
        turns = -(-n // BOTTOM_SLOTS)
        bottom_groups = [
            [bottom_paths[(t * BOTTOM_SLOTS + j) % n] for j in range(BOTTOM_SLOTS)]
            for t in range(turns)
        ]

    def window(turn: int, turns: int) -> str:
        if not rotate or turns <= 1:
            return ""
        period = rotation_seconds * turns
        start, end = turn * rotation_seconds, (turn + 1) * rotation_seconds
        return f":enable='gte(mod(t,{period}),{start})*lt(mod(t,{period}),{end})'"

    available = probe_duration(src) or float(clip_seconds)
    duration = min(available, float(clip_seconds))
    skip = max(available - duration, 0.0)
    W, H = OUT_W, OUT_H
    top_h = TOP_BAR_H if top_list else 0
    # Video fills everything below the top banner; bottom logos float on the play.
    video_h = H - top_h

    inputs = ["-ss", f"{skip:.3f}", "-i", str(src)]
    # The frame stays in yuv420p: overlay=format=yuv420 blends the RGBA logos straight
    # into it. Converting the whole 1080x1920 frame to RGBA and back cost ~2/3 of the
    # render time on CPU.
    base = (
        f"[0:v]fps={OUT_FPS},scale={W}:{video_h}:flags=fast_bilinear:"
        f"force_original_aspect_ratio=increase,"
        f"crop={W}:{video_h},setsar=1,"
        f"pad={W}:{H}:0:{top_h}:color={BAR_COLOR}"
    )
    if top_h:
        base += f",drawbox=x=0:y={top_h - ACCENT_LINE_H}:w={W}:h={ACCENT_LINE_H}:color={ACCENT_COLOR}:t=fill"
    base += ",format=yuv420p[base]"
    chains = [base]

    overlays: list[tuple[int, str, str, str]] = []
    idx = 1
    for turn, path in enumerate(top_list):
        inputs += ["-i", str(path)]
        box_h = top_h - ACCENT_LINE_H - 2 * BAR_PADDING
        chains.append(
            f"[{idx}:v]scale={W - 2 * BAR_PADDING}:{box_h}:flags=fast_bilinear:"
            f"force_original_aspect_ratio=decrease,format=rgba[img{idx}]"
        )
        overlays.append(
            (idx, "(W-w)/2", f"({top_h - ACCENT_LINE_H}-h)/2", window(turn, len(top_list)))
        )
        idx += 1
    for turn, group in enumerate(bottom_groups):
        n_logos = len(group)
        slot_w = W // n_logos
        box_h = BOTTOM_LOGO_H
        logo_y = H - BAR_PADDING - box_h
        enable = window(turn, len(bottom_groups))
        for i, path in enumerate(group):
            inputs += ["-i", str(path)]
            chains.append(
                f"[{idx}:v]scale={slot_w - 2 * BAR_PADDING}:{box_h}:flags=fast_bilinear:"
                f"force_original_aspect_ratio=decrease,format=rgba[img{idx}]"
            )
            overlays.append(
                (idx, f"{i * slot_w}+({slot_w}-w)/2", f"{logo_y}+({box_h}-h)/2", enable)
            )
            idx += 1
    if WATERMARK_PATH.is_file():
        inputs += ["-i", str(WATERMARK_PATH)]
        chains.append(
            f"[{idx}:v]scale={WATERMARK_W}:-1:flags=fast_bilinear,format=rgba,"
            f"colorchannelmixer=aa={WATERMARK_OPACITY}[img{idx}]"
        )
        overlays.append((idx, str(WATERMARK_MARGIN), str(top_h + WATERMARK_MARGIN), ""))
        idx += 1

    last = "base"
    for n, (img_idx, x, y, enable) in enumerate(overlays):
        out = f"v{n}"
        chains.append(
            f"[{last}][img{img_idx}]overlay=x={x}:y={y}:eof_action=repeat:format=yuv420{enable}[{out}]"
        )
        last = out
    chains.append(f"[{last}]format=yuv420p[out]")

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        *inputs,
        "-filter_complex", ";".join(chains),
        "-map", "[out]",
        *(NVENC_ENCODE if use_nvenc else CPU_ENCODE),
        "-pix_fmt", "yuv420p", "-an",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(dest),
    ]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


class RenderQueue:
    def __init__(self) -> None:
        self._executor: Optional[ThreadPoolExecutor] = None
        self._lock = threading.Lock()
        self._pending = 0

    def _pool(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._executor is None:
                # On CPU, 1 worker finishes a clip faster than fighting the live transcode.
                workers = settings.clip_render_workers or (3 if nvenc_available() else 1)
                self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="render")
                logger.info("Render queue: %s workers, encoder=%s", workers, encoder_name())
            return self._executor

    @property
    def pending(self) -> int:
        return self._pending

    @staticmethod
    def job_path(venue_id: int, clip_id: int) -> Path:
        return Path(settings.videos_path) / str(venue_id) / f"{clip_id}.job.json"

    def submit(self, job: dict) -> None:
        self.job_path(job["venue_id"], job["clip_id"]).write_text(json.dumps(job), encoding="utf-8")
        with self._lock:
            self._pending += 1
        self._pool().submit(self._run, job)

    def recover(self) -> None:
        """Re-queue jobs left behind by a restart."""
        for job_file in Path(settings.videos_path).glob("*/*.job.json"):
            try:
                job = json.loads(job_file.read_text(encoding="utf-8"))
            except Exception:
                job_file.unlink(missing_ok=True)
                continue
            logger.info("Recovering render job clip=%s", job.get("clip_id"))
            with self._lock:
                self._pending += 1
            self._pool().submit(self._run, job)

    def _run(self, job: dict) -> None:
        clip_id, venue_id = job["clip_id"], job["venue_id"]
        out_dir = Path(settings.videos_path) / str(venue_id)
        raw_path = out_dir / f"{clip_id}.raw.mp4"
        out_path = out_dir / f"{clip_id}.mp4"
        status, error = "ready", None
        t0 = time.monotonic()
        try:
            if not raw_path.is_file():
                status, error = "failed", "Arquivo bruto do lance não encontrado"
            else:
                top = _ad_file(job.get("top_image"))
                bottom = [p for p in (_ad_file(n) for n in job.get("bottom_images") or []) if p]
                top_pool = [p for p in (_ad_file(n) for n in job.get("top_images") or []) if p]
                rotation = int(job.get("rotation_seconds") or 0)
                use_nvenc = nvenc_available()

                def render(nvenc: bool) -> subprocess.CompletedProcess:
                    return render_vertical(
                        raw_path, out_path, top, bottom, job["duration_sec"], nvenc,
                        top_pool=top_pool, rotation_seconds=rotation,
                    )

                result = render(use_nvenc)
                if use_nvenc and result.returncode != 0:
                    logger.warning("NVENC render failed clip=%s, retrying on CPU", clip_id)
                    result = render(False)
                if result.returncode != 0 or not out_path.is_file():
                    status, error = "failed", (result.stderr or "ffmpeg render failed")[-500:]
        except Exception as exc:
            status, error = "failed", str(exc)
        finally:
            elapsed = time.monotonic() - t0
            logger.info(
                "Render clip=%s status=%s encoder=%s elapsed=%.1fs",
                clip_id, status, encoder_name(), elapsed,
            )
            raw_path.unlink(missing_ok=True)
            self.job_path(venue_id, clip_id).unlink(missing_ok=True)
            with self._lock:
                self._pending -= 1

        self._notify(
            clip_id,
            {
                "status": status,
                "file_path": f"{venue_id}/{clip_id}.mp4" if status == "ready" else None,
                "error_message": error,
            },
        )

    def _notify(self, clip_id: int, body: dict) -> None:
        url = f"{settings.api_internal_url}/clips/{clip_id}/status"
        headers = {"X-Internal-Token": settings.media_internal_token}
        for attempt in range(5):
            try:
                r = httpx.patch(url, json=body, headers=headers, timeout=15)
                if r.status_code < 500:
                    if r.status_code >= 400:
                        logger.warning("API rejected status for clip=%s: %s", clip_id, r.text[:200])
                    return
            except Exception as exc:
                logger.warning("Notify API failed clip=%s attempt=%s: %s", clip_id, attempt + 1, exc)
            time.sleep(3 * (attempt + 1))


render_queue = RenderQueue()
