"""Make the variants that only need editing (cuts, scene order, on-screen text) with ffmpeg (free).

Only variants planned by variant_matrix.py can be rendered (that step checked the rights).
Variants that change a person, face or voice are never rendered here: they need a re-shoot or a
paid service with recorded consent.

Spec (--spec):
{
  "source": "original.mp4",                 # the original video (you own it or hold a licence)
  "font": "/path/to/font.ttf",              # needed when a variant has text; use a font with the
                                            # characters you write (for Japanese, a CJK font)
  "variants": [
    {"variant_id": "ugc-2026-11-a.hook1",   # an ID from the latest plan.json of variant_matrix.py
     "segments": [[0, 3.5], [8, 30]],       # optional: keep these parts (seconds), in this order
     "texts": [{"text": "new first line", "start": 0, "end": 3,
                "position": "top" | "center" | "bottom", "size": 64}]}   # optional: on-screen text
  ]
}
Text times are on the variant's own timeline (after the cuts).

Encoding: H.264 (libx264, preset veryfast, CRF 20) and AAC audio, MP4 with fast start, so the
files can be uploaded as they are. Videos are written to --out-dir, which must be outside the
data repository (videos are too large for git); the data repository gets a list of what was
rendered: data/mkt-10-ugc-variants/<date>/renders.json.

Needs ffmpeg and ffprobe on the PATH.

Usage: python3 render_variants.py --data-repo PATH --product SLUG --spec spec.json --out-dir DIR [--only ID]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-10-ugc-variants"
IDENTITY = {"person", "face", "voice"}  # the same set variant_matrix.py guards
POSITIONS = {"top": "h*0.08", "center": "(h-text_h)/2", "bottom": "h*0.88-text_h"}
ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"]


def _num(v: object, label: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise mc.MktError(f"{label} must be a number of seconds >= 0")
    return float(v)


def validate(spec: object, plan: dict) -> dict:
    if not isinstance(spec, dict):
        raise mc.MktError("The spec must be an object")
    planned = {v["variant_id"]: v for v in plan.get("variants", [])}
    variants = spec.get("variants")
    if not isinstance(variants, list) or not variants:
        raise mc.MktError("The spec has no variants")
    needs_font = False
    for i, v in enumerate(variants):
        if not isinstance(v, dict) or v.get("variant_id") not in planned:
            raise mc.MktError(f"Variant {i}: variant_id must be one of the planned variants ({', '.join(planned) or 'none planned'})")
        if planned[v["variant_id"]]["changed"] in IDENTITY:
            raise mc.MktError(f"{v['variant_id']} changes '{planned[v['variant_id']]['changed']}', which editing cannot do; it needs a re-shoot or a consented paid service")
        segs = v.get("segments") or []
        if not isinstance(segs, list):
            raise mc.MktError(f"{v['variant_id']}: segments must be a list of [start, end]")
        for s in segs:
            if not (isinstance(s, list) and len(s) == 2) or _num(s[0], "segment start") >= _num(s[1], "segment end"):
                raise mc.MktError(f"{v['variant_id']}: each segment is [start, end] with start < end")
        texts = v.get("texts") or []
        if not isinstance(texts, list):
            raise mc.MktError(f"{v['variant_id']}: texts must be a list")
        for t in texts:
            if not isinstance(t, dict) or not str(t.get("text") or "").strip():
                raise mc.MktError(f"{v['variant_id']}: every text needs its words")
            if _num(t.get("start"), "text start") >= _num(t.get("end"), "text end"):
                raise mc.MktError(f"{v['variant_id']}: a text must end after it starts")
            if t.get("position", "bottom") not in POSITIONS:
                raise mc.MktError(f"{v['variant_id']}: position must be one of {', '.join(POSITIONS)}")
            size = t.get("size", 64)
            if isinstance(size, bool) or not isinstance(size, int) or not 8 <= size <= 400:
                raise mc.MktError(f"{v['variant_id']}: size must be a whole number between 8 and 400")
            needs_font = True
        if not segs and not texts:
            raise mc.MktError(f"{v['variant_id']}: nothing to change (no segments and no texts)")
    source = Path(str(spec.get("source") or ""))
    if not source.is_file():
        raise mc.MktError(f"Source video not found: {source}")
    font = Path(str(spec.get("font") or "")) if spec.get("font") else None
    if needs_font and (font is None or not font.is_file()):
        raise mc.MktError("A variant has text: give a font file that exists in 'font'")
    return {"source": source, "font": font, "variants": variants}


def _escape(path: Path) -> str:
    """A path as an ffmpeg filter option value."""
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def has_audio(source: Path) -> bool:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "json", str(source)],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        raise mc.MktError(f"ffprobe could not read {source}: {r.stderr.strip()[:300]}")
    return bool(json.loads(r.stdout or "{}").get("streams"))


def command(variant: dict, source: Path, font: Path | None, audio: bool, out: Path, tmp: Path) -> list[str]:
    parts: list[str] = []
    v_label, a_label = "0:v", "0:a" if audio else None
    segs = variant.get("segments") or []
    if segs:
        for i, (s, e) in enumerate(segs):
            parts.append(f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS[v{i}]")
            if audio:
                parts.append(f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS[a{i}]")
        inputs = "".join(f"[v{i}]" + (f"[a{i}]" if audio else "") for i in range(len(segs)))
        parts.append(f"{inputs}concat=n={len(segs)}:v=1:a={1 if audio else 0}[vc]" + ("[ac]" if audio else ""))
        v_label, a_label = "vc", "ac" if audio else None
    for j, t in enumerate(variant.get("texts") or []):
        text_file = tmp / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', variant['variant_id'])}_{j}.txt"
        text_file.write_text(str(t["text"]), encoding="utf-8")
        y = POSITIONS[t.get("position", "bottom")]
        parts.append(
            f"[{v_label}]drawtext=fontfile='{_escape(font)}':textfile='{_escape(text_file)}':fontsize={t.get('size', 64)}"
            f":fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y={y}:enable='between(t,{t['start']},{t['end']})'[t{j}]"
        )
        v_label = f"t{j}"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(source), "-filter_complex", ";".join(parts), "-map", f"[{v_label}]" if parts else "0:v"]
    if audio:
        cmd += ["-map", f"[{a_label}]" if a_label != "0:a" else "0:a"]
    return [*cmd, *ENCODE, str(out)]


def render(data_repo: str, product: str, spec_path: str, out_dir: str, only: str | None = None) -> list[dict]:
    pdir = mc.require_product(data_repo, product)
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise mc.MktError(f"{tool} is not installed; install ffmpeg (it includes ffprobe) and run again")
    _, plan = mc.latest_run(pdir, SKILL, "plan")
    spec = validate(mc.read_input(spec_path), plan)
    out = Path(out_dir).resolve()
    if out == Path(data_repo).resolve() or Path(data_repo).resolve() in out.parents:
        raise mc.MktError("--out-dir must be outside the data repository (videos are too large for git)")
    out.mkdir(parents=True, exist_ok=True)
    audio = has_audio(spec["source"])
    done = []
    with tempfile.TemporaryDirectory() as tmp:
        for v in spec["variants"]:
            if only and v["variant_id"] != only:
                continue
            target = out / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', v['variant_id'])}.mp4"
            r = subprocess.run(command(v, spec["source"], spec["font"], audio, target, Path(tmp)), capture_output=True, text=True)
            if r.returncode != 0:
                raise mc.MktError(f"ffmpeg failed for {v['variant_id']}: {r.stderr.strip()[:500]}")
            done.append({"variant_id": v["variant_id"], "file": str(target), "segments": v.get("segments") or [], "texts": v.get("texts") or []})
    if not done:
        raise mc.MktError(f"No variant matched --only {only}")
    mc.save_run(pdir, SKILL, "renders", {"source": str(spec["source"]), "out_dir": str(out), "variants": done})
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--only", help="Render only this variant_id")
    args = ap.parse_args()
    try:
        done = render(args.data_repo, args.product, args.spec, args.out_dir, args.only)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    for d in done:
        print(f"{d['variant_id']}: {d['file']}")


if __name__ == "__main__":
    main()
