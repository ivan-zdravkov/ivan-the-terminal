#!/usr/bin/env python3
"""Make videos play in WiiMC on a Wii: check what plays as-is, encode the rest.

  check PATH...                    problems-only: what WiiMC can't play, holes in torrent files
  encode PATH... --out DIR         dry run: what would be encoded, and how
  encode --plan plan.tsv           same, with "src<TAB>dst" lines (renames, seasons)
  ... --apply                      really encode (skips outputs that already exist)

Output: 640x480 4:3 H.264 High@3.0 (ref 2, 3 B-frames, VBV 1000k) + AAC-LC stereo 48 kHz in MP4,
faststart. A 16:9 source gets a 14:9 centre crop with thin bars (--fit 14:9, the default), a full
4:3 crop (--fit 4:3) or full letterboxing (--fit letterbox). Over 30 fps is halved, interlaced is
deinterlaced, anamorphic sources use their display aspect.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm", ".mpg", ".mpeg", ".wmv", ".flv", ".vob"}
W, H = 640, 480
FITS = {"14:9": Fraction(14, 9), "4:3": Fraction(4, 3), "letterbox": None}
HOLE = 16 * 1024
FAT32_MAX = 4 * 1024**3 - 1

X264 = ["-c:v", "libx264", "-preset", "slow", "-profile:v", "high", "-level", "3.0", "-crf", "21",
        "-maxrate", "1000k", "-bufsize", "2000k", "-x264-params", "ref=2:bframes=3:b-pyramid=normal:weightp=1",
        "-pix_fmt", "yuv420p"]


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        sys.exit(f"{name} not found: install FFmpeg (winget install Gyan.FFmpeg, or your package manager)")
    return path


def probe(path: Path) -> dict:
    out = subprocess.run([tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                         capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise ValueError(out.stderr.strip() or "ffprobe failed")
    return json.loads(out.stdout)


def frac(value: str | None, default: Fraction = Fraction(0)) -> Fraction:
    try:
        num, _, den = (value or "").partition("/")
        f = Fraction(int(num), int(den or 1))
        return f if f > 0 else default
    except (ValueError, ZeroDivisionError):
        return default


def ratio(value: str | None) -> Fraction:
    """'16:9' or '64:45' -> Fraction; 0 for N/A."""
    return frac((value or "").replace(":", "/"))


def pick_audio(info: dict, lang: str | None) -> dict | None:
    audio = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    if lang:
        for s in audio:
            if s.get("tags", {}).get("language", "").lower().startswith(lang.lower()):
                return s
    return next((s for s in audio if s.get("disposition", {}).get("default")), audio[0] if audio else None)


def video_stream(info: dict) -> dict:
    v = [s for s in info["streams"] if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    if not v:
        raise ValueError("no video stream")
    return v[0]


def sar_of(v: dict) -> Fraction:
    return ratio(v.get("sample_aspect_ratio")) or Fraction(1)


def fps_of(v: dict) -> Fraction:
    return frac(v.get("avg_frame_rate")) or frac(v.get("r_frame_rate"), Fraction(25))


def out_fps(fps: Fraction) -> Fraction | None:
    """Level 3.0 caps 640x480 at ~33 fps: halve 50/59.94/60 fps, keep the rest."""
    return fps / 2 if fps > 31 else None


def video_filter(v: dict, fit: str = "14:9") -> str:
    """Crop to the target display aspect, scale to fit 640x480 with square pixels, pad, deinterlace if needed."""
    w, h, sar = int(v["width"]), int(v["height"]), sar_of(v)
    dar = Fraction(w) * sar / h
    target = FITS[fit] or dar
    parts = []
    if str(v.get("field_order", "progressive")) not in ("progressive", "unknown", ""):
        parts.append("yadif")
    aspect = dar                          # narrower than the target (4:3 into 14:9): keep it whole
    if dar > target:                      # wider: crop the sides, centred
        parts.append(f"crop={min(w, int(h * target / sar) // 2 * 2)}:{h}")
        aspect = target
    if aspect >= Fraction(W, H):
        sw, sh = W, min(H, int(round(W / aspect / 2)) * 2)
    else:
        sw, sh = min(W, int(round(H * aspect / 2)) * 2), H
    parts += [f"scale={sw}:{sh}", f"pad={W}:{H}:{(W - sw) // 2}:{(H - sh) // 2}", "setsar=1"]
    fps = out_fps(fps_of(v))
    if fps:
        parts.append(f"fps={fps.numerator}/{fps.denominator}")
    return ",".join(parts)


def audio_args(a: dict | None) -> list[str]:
    if a is None:
        return ["-an"]
    ok = a.get("codec_name") == "aac" and a.get("profile") in ("LC", None) and int(a.get("channels", 0)) <= 2 \
        and int(a.get("sample_rate", 0)) in (44100, 48000)
    if ok:
        return ["-c:a", "copy"]
    return ["-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "48000"]


def wiimc_problems(info: dict) -> list[str]:
    """Why WiiMC would choke on this file as-is (empty = plays as-is)."""
    try:
        v = video_stream(info)
    except ValueError as e:
        return [str(e)]
    probs = []
    codec, w, h = v.get("codec_name"), int(v.get("width", 0)), int(v.get("height", 0))
    if codec == "h264":
        level = int(v.get("level", 0) or 0)
        if v.get("profile") not in ("Baseline", "Constrained Baseline", "Main", "High") or level > 31:
            probs.append(f"h264 {v.get('profile')}@{level / 10:g}: needs High@3.1 or lower")
        if int(v.get("refs", 1) or 1) > 4:
            probs.append(f"{v.get('refs')} reference frames")
    elif codec != "mpeg4":
        probs.append(f"video codec {codec}: WiiMC plays H.264 or XviD/DivX")
    if w > 720 or h > 576:
        probs.append(f"{w}x{h}: bigger than SD")
    elif w * sar_of(v) / max(h, 1) > Fraction(14, 9) + Fraction(1, 20):
        probs.append(f"{w}x{h} 16:9: crop to 14:9 for a 4:3 TV")
    if fps_of(v) > 31:
        probs.append(f"{float(fps_of(v)):g} fps: over 30")
    a = pick_audio(info, None)
    if a and a.get("codec_name") not in ("aac", "mp3", "ac3"):
        probs.append(f"audio {a.get('codec_name')}: needs AAC/MP3")
    elif a and int(a.get("channels", 0)) > 2 and a.get("codec_name") != "ac3":
        probs.append(f"{a.get('channels')}-channel audio")
    return probs


def holes(path: Path, block: int = HOLE) -> int:
    """Count aligned all-zero 16 KB blocks: unfinished torrent pieces look like this."""
    zero, count = bytes(block), 0
    with path.open("rb") as f:
        f.seek(min(block * 4, max(0, path.stat().st_size - block)))   # headers can be legitimately empty
        while chunk := f.read(block):
            if len(chunk) == block and chunk == zero:
                count += 1
    return count


def videos(paths: list[str]) -> list[Path]:
    found = []
    for p in map(Path, paths):
        found += sorted(x for x in p.rglob("*") if x.suffix.lower() in VIDEO_EXT) if p.is_dir() else [p]
    return found


def read_plan(path: Path) -> list[tuple[Path, Path]]:
    pairs = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        src, sep, dst = line.partition("\t")
        if not sep or not dst.strip():
            sys.exit(f"{path}:{n}: expected 'source<TAB>destination'")
        pairs.append((Path(src.strip()), Path(dst.strip())))
    return pairs


def cmd_check(args) -> int:
    bad = 0
    files = videos(args.paths)
    for f in files:
        try:
            probs = wiimc_problems(probe(f))
        except ValueError as e:
            probs = [f"unreadable: {e}"]
        if args.holes and (n := holes(f)):
            probs.append(f"{n} zero-filled 16 KB blocks (unfinished download?)")
        if f.stat().st_size > FAT32_MAX:
            probs.append("over 4 GB: won't fit on FAT32")
        if probs:
            bad += 1
            print(f"{f}: " + "; ".join(probs))
    print(f"check: {len(files) - bad} of {len(files)} play in WiiMC as-is")
    return 1 if bad else 0


def encode_one(src: Path, dst: Path, args) -> str:
    info = probe(src)
    v, a = video_stream(info), pick_audio(info, args.lang)
    vf = video_filter(v, args.fit)
    cmd = [tool("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
           "-map", f"0:{v['index']}"] + (["-map", f"0:{a['index']}"] if a else []) + \
          ["-vf", vf, *X264, *audio_args(a), "-sn", "-dn", "-map_metadata", "-1", "-movflags", "+faststart", "-f", "mp4"]
    if not args.apply:
        audio = "none" if a is None else "copy" if audio_args(a) == ["-c:a", "copy"] else "to AAC"
        return f"would encode {src.name} -> {dst} [{vf}; audio {audio}]"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    run = subprocess.run(cmd + [str(tmp)], capture_output=True, text=True, encoding="utf-8")
    if run.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise ValueError(run.stderr.strip().splitlines()[-1] if run.stderr.strip() else "ffmpeg failed")
    out = probe(tmp)
    ov = video_stream(out)
    if (int(ov["width"]), int(ov["height"])) != (W, H) or int(ov.get("level", 99)) > 30 or fps_of(ov) > 31:
        tmp.unlink()
        raise ValueError(f"output off-spec: {ov['width']}x{ov['height']} level {ov.get('level')} {float(fps_of(ov)):g} fps")
    tmp.replace(dst)
    return f"ok   {dst} ({dst.stat().st_size / 2**20:.0f} MB)"


def cmd_encode(args) -> int:
    if args.plan:
        pairs = read_plan(Path(args.plan))
    else:
        if not args.out:
            sys.exit("encode: give --out DIR or --plan FILE")
        pairs = [(f, Path(args.out) / (f.stem + ".mp4")) for f in videos(args.paths)]
    done = fail = skip = 0
    for src, dst in pairs:
        if dst.exists():
            skip += 1
            continue
        try:
            print(encode_one(src, dst, args), flush=True)
            done += 1
        except (ValueError, KeyError) as e:
            print(f"FAIL {src}: {e}", flush=True)
            fail += 1
    verb = "encoded" if args.apply else "to encode"
    print(f"encode: {done} {verb}, {skip} already there, {fail} failed" + ("" if args.apply else " (dry run: add --apply)"))
    return 1 if fail else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="wii-media", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="what WiiMC can't play as-is")
    c.add_argument("paths", nargs="+")
    c.add_argument("--holes", action="store_true", help="also look for zero-filled blocks (slow: reads every byte)")
    e = sub.add_parser("encode", help="encode to the WiiMC recipe (dry run without --apply)")
    e.add_argument("paths", nargs="*")
    e.add_argument("--out", help="output folder (keeps file names, .mp4)")
    e.add_argument("--plan", help="TSV file: source<TAB>destination per line")
    e.add_argument("--fit", choices=sorted(FITS), default="14:9", help="how a wide picture fits the 4:3 TV (default 14:9)")
    e.add_argument("--lang", help="audio language to prefer, e.g. bul or eng (default: the default track)")
    e.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    return cmd_check(args) if args.cmd == "check" else cmd_encode(args)


if __name__ == "__main__":
    sys.exit(main())
