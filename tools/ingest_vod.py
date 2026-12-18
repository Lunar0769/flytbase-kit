from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from pipeline.time_utils import parse_frame_ts
from pipeline.vision import VisionPerceptionProvider


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except ImportError:
        return None


def _extract_frames_ffmpeg(video_path: Path, out_dir: Path, fps: float, max_frames: int) -> list[Path]:
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError(
            "ffmpeg not found. Run `.\\.venv\\Scripts\\python.exe -m pip install imageio-ffmpeg` "
            "(or `winget install Gyan.FFmpeg`), or pass --frames-dir pointing to .jpg/.png frames."
        )
    pattern = str(out_dir / "frame_%04d.jpg")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"fps={fps},scale=768:-1",
        "-frames:v",
        str(max_frames),
        pattern,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return sorted(out_dir.glob("frame_*.jpg"))


def ingest_images_to_jsonl(
    *,
    image_paths: list[Path],
    out_jsonl: Path,
    zone: str = "main_gate",
    start_ts: str = "2026-12-19T00:00:00+05:30",
    step_seconds: float = 2.0,
    property_tz: str = "Asia/Kolkata",
) -> int:
    start_dt: datetime = parse_frame_ts(start_ts, property_tz=property_tz)
    vision = VisionPerceptionProvider()
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    with out_jsonl.open("w", encoding="utf-8", newline="\n") as fh:
        for idx, img_path in enumerate(image_paths, start=1):
            ts_iso = (start_dt + timedelta(seconds=(idx - 1) * step_seconds)).isoformat()
            ext = img_path.suffix.lower()
            mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
            b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
            analysis = vision.analyze_image(image_b64=b64, mime_type=mime, ts=ts_iso, zone=zone)
            tick = {
                "frame_id": idx,
                "ts": ts_iso,
                "telemetry": {
                    "zone": zone,
                    "x": 15.0 if zone == "main_gate" else 50.0,
                    "y": 12.0 if zone == "main_gate" else 50.0,
                    "alt_m": 30.0,
                    "battery_pct": max(25, 92 - idx),
                    "gps_ok": True,
                    "docked": False,
                },
                "frame_text": analysis.caption,
            }
            fh.write(json.dumps(tick, separators=(",", ":")) + "\n")
            written += 1
            print(f"[{idx}/{len(image_paths)}] ({analysis.result.provider_mode}) {analysis.caption}")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert a real .mp4 VOD or image folder into a replayable .jsonl scenario.")
    parser.add_argument("--video", type=Path, default=None, help="Path to .mp4 video clip.")
    parser.add_argument("--frames-dir", type=Path, default=None, help="Folder of pre-extracted .jpg/.png frames.")
    parser.add_argument("--zone", default="main_gate", help="Zone where the drone is observing.")
    parser.add_argument("--start-ts", default="2026-12-19T00:00:00+05:30", help="Start timestamp in property TZ.")
    parser.add_argument("--fps", type=float, default=0.5, help="Keyframes per second to sample from video.")
    parser.add_argument("--max-frames", type=int, default=15, help="Maximum keyframes to sample.")
    parser.add_argument("--out", type=Path, default=Path("data/scenarios/real_vod.jsonl"), help="Output .jsonl path.")
    args = parser.parse_args()

    if args.frames_dir is not None:
        imgs = sorted([*args.frames_dir.glob("*.jpg"), *args.frames_dir.glob("*.jpeg"), *args.frames_dir.glob("*.png")])[: args.max_frames]
        if not imgs:
            raise SystemExit(f"No .jpg/.png frames found in {args.frames_dir}")
        count = ingest_images_to_jsonl(image_paths=imgs, out_jsonl=args.out, zone=args.zone, start_ts=args.start_ts, step_seconds=1.0 / max(0.1, args.fps))
    elif args.video is not None:
        with tempfile.TemporaryDirectory() as tmp:
            imgs = _extract_frames_ffmpeg(args.video, Path(tmp), fps=args.fps, max_frames=args.max_frames)
            count = ingest_images_to_jsonl(image_paths=imgs, out_jsonl=args.out, zone=args.zone, start_ts=args.start_ts, step_seconds=1.0 / max(0.1, args.fps))
    else:
        raise SystemExit("Provide either --video path/to/clip.mp4 or --frames-dir path/to/images")

    print(f"Wrote {count} frames to {args.out}. Replay it in the dashboard Scenario dropdown!")


if __name__ == "__main__":
    main()
