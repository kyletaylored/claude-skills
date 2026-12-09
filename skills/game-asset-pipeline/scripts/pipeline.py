# /// script
# requires-python = ">=3.10"
# dependencies = ["google-genai>=1.0", "python-dotenv>=1.0", "pillow>=10.0"]
# ///
"""Game asset pipeline: concept sheet -> model-ready image -> 3D model -> rig/animation -> engine export.

Every stage records its results in <project>/art-pipeline/manifest.json and waits for an explicit
`approve` before the next stage can run for that asset. Commands that spend money (Gemini or Tripo
credits) only print a plan unless you add --confirm.

Run with uv so dependencies install themselves:
    uv run ~/.claude/skills/game-asset-pipeline/scripts/pipeline.py <command> [...]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL_DIR / "templates"
PIPE_DIR = "art-pipeline"
STAGES = ["concept", "prep", "model", "rig", "export"]
PAID = {"concept": "Gemini", "prep": "Tripo", "model": "Tripo", "rig": "Tripo", "export": "Tripo (only when converting)"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MODEL_EXT = {".glb", ".gltf", ".fbx", ".obj", ".usdz", ".stl"}
DONE_OK = {"approved", "skipped"}

# Tripo exit codes that mean "stop the whole run" rather than "this asset failed".
STOP_CODES = {3: "authentication failed (run `tripo doctor`)", 4: "not enough credits (run `tripo balance`, then `tripo topup`)",
              7: "network error: the task may exist and be billed. Check `tripo task list` / `tripo balance` before re-running",
              9: "rate limited: wait and re-run"}


# ---------------------------------------------------------------- utilities

def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def find_root(explicit: str | None) -> Path:
    if explicit:
        root = Path(explicit).resolve()
        if not (root / PIPE_DIR / "pipeline.json").exists():
            die(f"no {PIPE_DIR}/pipeline.json in {root}. Run `init` there first.")
        return root
    p = Path.cwd().resolve()
    for cand in [p, *p.parents]:
        if (cand / PIPE_DIR / "pipeline.json").exists():
            return cand
    die(f"no {PIPE_DIR}/pipeline.json found here or above. Run `init` in the game project root.")
    raise SystemExit  # unreachable


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def rel(root: Path, p: Path | str) -> str:
    p = Path(p)
    try:
        return p.resolve().relative_to(root).as_posix()
    except ValueError:
        return p.as_posix()


class Project:
    def __init__(self, root: Path):
        self.root = root
        os.chdir(root)  # Tripo commands get project-relative paths
        self.dir = root / PIPE_DIR
        self.config_path = self.dir / "pipeline.json"
        self.manifest_path = self.dir / "manifest.json"
        self.config = load_json(self.config_path)
        self.manifest = load_json(self.manifest_path) if self.manifest_path.exists() else {"assets": []}

    def save(self) -> None:
        save_json(self.manifest_path, self.manifest)

    @property
    def assets(self) -> list[dict]:
        return self.manifest.setdefault("assets", [])

    def asset(self, aid: str) -> dict:
        for a in self.assets:
            if a["id"] == aid:
                return a
        die(f"unknown asset id: {aid}")
        raise SystemExit

    def asset_dir(self, a: dict) -> Path:
        d = self.dir / "assets" / a["id"]
        d.mkdir(parents=True, exist_ok=True)
        return d

    def path(self, p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else self.root / q


def stage_rec(a: dict, stage: str) -> dict:
    st = a.setdefault("stages", {})
    rec = st.setdefault(stage, {"status": "pending"})
    if stage == "rig" and a.get("rig", "none") == "none" and rec.get("status") == "pending":
        rec["status"] = "skipped"
    return rec


def prev_stage(stage: str) -> str | None:
    i = STAGES.index(stage)
    return STAGES[i - 1] if i else None


def ready_for(a: dict, stage: str) -> tuple[bool, str]:
    p = prev_stage(stage)
    if p and stage_rec(a, p)["status"] not in DONE_OK:
        return False, f"{p} not approved ({stage_rec(a, p)['status']})"
    if stage == "rig" and a.get("rig", "none") == "none":
        return False, "rig: none"
    return True, ""


def select(proj: Project, stage: str, only: list[str] | None, batch: int | None, redo: bool) -> tuple[list[dict], list[str]]:
    chosen, skipped = [], []
    for a in proj.assets:
        if only and a["id"] not in only:
            continue
        if batch is not None and a.get("batch") != batch:
            continue
        ok, why = ready_for(a, stage)
        if not ok:
            if only:
                skipped.append(f"{a['id']}: {why}")
            continue
        status = stage_rec(a, stage)["status"]
        if status in ("approved", "done", "skipped") and not redo:
            if only:
                skipped.append(f"{a['id']}: {stage} already {status} (add --redo to regenerate)")
            continue
        chosen.append(a)
    return chosen, skipped


def record(a: dict, stage: str, **kw) -> dict:
    rec = stage_rec(a, stage)
    hist = rec.get("status")
    if hist in ("done", "approved", "rejected") and kw.get("status") == "done":
        a.setdefault("history", []).append({"stage": stage, **{k: v for k, v in rec.items() if k != "history"}})
    rec.update(kw)
    rec["updated"] = now()
    return rec


# ---------------------------------------------------------------- tripo

def tripo_cmd() -> list[str]:
    override = os.environ.get("TRIPO_BIN")
    if override:
        return [override]
    shim = shutil.which("tripo")
    node = shutil.which("node")
    if shim and node:
        # Run the CLI's JS entry directly: going through the .cmd shim on Windows mangles
        # prompts that contain & | ^ % or quotes.
        for base in (Path(shim).parent, Path(shim).parent.parent):
            cli = base / "node_modules" / "tripo-cli" / "dist" / "cli.js"
            if cli.exists():
                return [node, str(cli)]
    if shim:
        return [shim]
    die("tripo CLI not found on PATH. Install it with `npm install -g tripo-cli`, then `tripo login` and `tripo doctor`.")
    raise SystemExit


def tripo(args: list[str], *, quiet: bool = False) -> tuple[int, dict]:
    """Run tripo with --json; stderr (plan card, progress) streams to the console."""
    cmd = tripo_cmd() + args + ["--json"]
    print("  $ tripo " + " ".join(_q(x) for x in args), file=sys.stderr)
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if quiet else None,
                          text=True, encoding="utf-8", errors="replace")
    out = {}
    for line in reversed(proc.stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                out = json.loads(line)
                break
            except json.JSONDecodeError:
                pass
    return proc.returncode, out


def _q(s: str) -> str:
    return f'"{s}"' if (" " in s or not s) else s


def tripo_balance() -> float | None:
    code, out = tripo(["balance"], quiet=True)
    if code != 0:
        return None
    try:
        return float(out.get("balance"))
    except (TypeError, ValueError):
        return None


def first_file(out: dict, exts: set[str], prefer: tuple[str, ...] = (), avoid: tuple[str, ...] = ("uv_render",)) -> str | None:
    cands = []
    for key in ("model_file", "preview"):
        if out.get(key):
            cands.append(out[key])
    odir = out.get("output_dir")
    for f in out.get("files", []) or []:
        cands.append(str(Path(odir) / f) if odir and not Path(f).is_absolute() else f)
    cands = [c for c in cands if Path(c).suffix.lower() in exts and not any(x in Path(c).name for x in avoid)]
    for p in prefer:
        for c in cands:
            if p in Path(c).name.lower():
                return c
    return cands[0] if cands else None


def handle_tripo_failure(a: dict, stage: str, code: int, out: dict) -> bool:
    """Record a failure. Returns True when the whole run must stop."""
    err = out.get("error") or out.get("message") or f"tripo exited {code}"
    record(a, stage, status="failed", error=err, exit_code=code, suggestion=out.get("suggestion"),
           task_id=out.get("task_id") or stage_rec(a, stage).get("task_id"))
    print(f"[err]  {a['id']}: {err}")
    if code == 7 and not out.get("task_id"):
        # Every pipeline task has a --name, so the CLI's history can find it again without resubmitting.
        print(f"       find it with `tripo history`; if it ran, `tripo task get @{a['id']}-{stage} --download`")
    if code in STOP_CODES:
        print(f"stopping: {STOP_CODES[code]}")
        return True
    return False


# ---------------------------------------------------------------- cost helpers

def observed(proj: Project, stage: str, key=lambda a: True) -> float | None:
    vals = [stage_rec(a, stage).get("credits") for a in proj.assets
            if key(a) and isinstance(stage_rec(a, stage).get("credits"), (int, float))]
    return round(sum(vals) / len(vals), 1) if vals else None


def tier_cfg(proj: Project, a: dict) -> dict:
    tiers = proj.config.get("tiers", {})
    t = a.get("tier") or proj.config.get("default_tier", "draft")
    if t not in tiers:
        die(f"{a['id']}: tier '{t}' is not defined in pipeline.json tiers")
    return tiers[t]


def model_attempt(a: dict) -> int:
    """1 for the first generation of an asset's model, 2 for the first redo, and so on."""
    past = sum(1 for h in a.get("history", []) if h.get("stage") == "model")
    current = stage_rec(a, "model").get("status") in ("done", "approved", "rejected")
    return past + (1 if current else 0) + 1


def model_seeds(proj: Project, a: dict, params: dict) -> dict:
    """Fixed seeds per asset and attempt, so a run can be reproduced from the manifest. A redo gets new
    seeds (a new attempt), and seeds set in tripo_params always win. Off with "fixed_seeds": false."""
    if not proj.config.get("fixed_seeds", True):
        return {}
    keys = ["model_seed"] + ([] if params.get("texture") is False else ["texture_seed"])
    out = {}
    for k in keys:
        if k not in params:
            h = hashlib.sha256(f"{proj.config.get('project', '')}:{a['id']}:{k}:{model_attempt(a)}".encode())
            out[k] = int(h.hexdigest()[:8], 16) % 2_000_000_000
    return out


def model_param_dict(proj: Project, a: dict) -> dict:
    tc = tier_cfg(proj, a)
    params = dict(tc.get("params", {}))
    fl = a.get("face_limit") or proj.config.get("face_limits", {}).get(a.get("kind", ""), None)
    if fl and "face_limit" not in params:
        params["face_limit"] = fl
    params.update(a.get("tripo_params", {}))
    params.update(model_seeds(proj, a, params))
    return params


def model_params(proj: Project, a: dict) -> list[str]:
    tc = tier_cfg(proj, a)
    params = model_param_dict(proj, a)
    out = ["--model", tc["model"]]
    for k, v in params.items():
        out += ["-p", f"{k}={json.dumps(v) if isinstance(v, (bool, list, dict)) else v}"]
    return out


# ---------------------------------------------------------------- commands: setup

def detect_engine(root: Path) -> str:
    if (root / "project.godot").exists():
        return "godot"
    if (root / "ProjectSettings").is_dir() and (root / "Assets").is_dir():
        return "unity"
    if any(root.glob("*.uproject")):
        return "unreal"
    pkg = root / "package.json"
    if pkg.exists():
        try:
            deps = load_json(pkg)
            alldeps = {**deps.get("dependencies", {}), **deps.get("devDependencies", {})}
            if "three" in alldeps or "@react-three/fiber" in alldeps:
                return "threejs"
            if "@babylonjs/core" in alldeps:
                return "babylon"
        except Exception:
            pass
    return "other"


ENGINE_DEFAULTS = {
    "threejs": {"export_dir": "public/models", "format": "glb", "rig_spec": "tripo"},
    "babylon": {"export_dir": "public/models", "format": "glb", "rig_spec": "tripo"},
    "godot": {"export_dir": "assets/models", "format": "glb", "rig_spec": "tripo"},
    "unity": {"export_dir": "Assets/Art/Models", "format": "fbx", "rig_spec": "unity"},
    "unreal": {"export_dir": "Content/Art/Models", "format": "fbx", "rig_spec": "unreal"},
    "other": {"export_dir": "assets/models", "format": "glb", "rig_spec": "tripo"},
}


def cmd_init(args) -> None:
    root = Path(args.project or ".").resolve()
    d = root / PIPE_DIR
    if (d / "pipeline.json").exists() and not args.force:
        die(f"{rel(root, d / 'pipeline.json')} already exists (use --force to overwrite the config only)")
    d.mkdir(parents=True, exist_ok=True)
    engine = args.engine or detect_engine(root)
    cfg = load_json(TEMPLATES / "pipeline.json")
    eng = ENGINE_DEFAULTS.get(engine, ENGINE_DEFAULTS["other"])
    cfg["project"] = args.name or root.name
    cfg["engine"] = engine
    cfg["export"]["dir"] = eng["export_dir"]
    cfg["export"]["format"] = eng["format"]
    cfg["rig"]["spec"] = eng["rig_spec"]
    save_json(d / "pipeline.json", cfg)
    for name in ("art-bible.md", "manifest.json"):
        if not (d / name).exists():
            shutil.copy(TEMPLATES / name, d / name)
    (d / "assets").mkdir(exist_ok=True)
    (d / "review").mkdir(exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text("# Tripo working folders are large and reproducible from task ids; keep the approved files.\n"
                      "assets/*/prep/\nassets/*/model/\nassets/*/rig/\nassets/*/anim/\nassets/*/export/\nreview/\n",
                      encoding="utf-8")
    print(f"Initialized {rel(root, d)} (engine: {engine}, export: {eng['format']} -> {eng['export_dir']})")
    print("Next: fill in art-pipeline/art-bible.md, then the style fields in pipeline.json, then add assets to manifest.json.")


def cmd_doctor(args) -> None:
    proj = Project(find_root(args.project))
    ok = True
    print(f"project: {proj.config.get('project')}  engine: {proj.config.get('engine')}")
    try:
        from dotenv import load_dotenv
        load_dotenv(proj.root / ".env")
    except ImportError:
        pass
    if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
        print("gemini: key found (GEMINI_API_KEY / GOOGLE_API_KEY)")
    else:
        ok = False
        print("gemini: MISSING. Add GEMINI_API_KEY to the project's .env (concept stage needs it)")
    if not (os.environ.get("TRIPO_BIN") or shutil.which("tripo")):
        ok = False
        print("tripo: NOT FOUND on PATH. `npm install -g tripo-cli` (with fnm, load it in this shell first: "
              "`fnm env --shell powershell | Out-String | Invoke-Expression`)")
    else:
        code, out = tripo(["doctor"], quiet=True)
        for c in out.get("checks", []):
            print(f"tripo {c['name']}: {'ok' if c['ok'] else 'FAIL'} ({c['detail']})")
        ok = ok and out.get("ok", False)
    blender = find_blender(proj)
    print(f"blender (optional, for qa): {blender or 'not found; set BLENDER_PATH or blender.path in pipeline.json'}")
    bible = proj.dir / "art-bible.md"
    approved = bible.exists() and any(line.strip().lower().replace(" ", "") == "status:approved"
                                      for line in bible.read_text(encoding="utf-8").splitlines())
    print(f"art bible: {'approved' if approved else 'not approved yet'}")
    print(f"assets in manifest: {len(proj.assets)}")
    sys.exit(0 if ok else 1)


# ---------------------------------------------------------------- commands: status / approvals / review

def cmd_status(args) -> None:
    proj = Project(find_root(args.project))
    rows = []
    for a in proj.assets:
        if args.batch is not None and a.get("batch") != args.batch:
            continue
        cells = []
        for s in STAGES:
            st = stage_rec(a, s)["status"]
            cells.append({"pending": ".", "done": "REVIEW", "approved": "ok", "rejected": "redo",
                          "failed": "FAIL", "skipped": "-"}.get(st, st))
        spent = sum(stage_rec(a, s).get("credits") or 0 for s in STAGES)
        spent += sum(h.get("credits") or 0 for h in a.get("history", []))
        studio = sum(stage_rec(a, s).get("studio_credits") or 0 for s in STAGES)
        studio += sum(h.get("studio_credits") or 0 for h in a.get("history", []))
        rows.append([a["id"], str(a.get("batch", "")), a.get("kind", ""), a.get("tier", ""), a.get("rig", "none"), *cells,
                     f"{spent:g}", f"{studio:g}"])
    head = ["id", "b", "kind", "tier", "rig", *STAGES, "api cr", "studio cr"]
    widths = [max(len(r[i]) for r in [head, *rows]) for i in range(len(head))]
    for r in [head, *rows]:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)))
    print("\n. pending   REVIEW waiting for your approval   ok approved   redo rejected   FAIL failed   - skipped")
    if args.json:
        print(json.dumps({a["id"]: {s: stage_rec(a, s)["status"] for s in STAGES} for a in proj.assets}))


def cmd_approve(args, verdict: str) -> None:
    proj = Project(find_root(args.project))
    for aid in args.ids:
        a = proj.asset(aid)
        rec = stage_rec(a, args.stage)
        if verdict == "approved" and rec["status"] not in ("done", "approved"):
            print(f"[skip] {aid}: {args.stage} is '{rec['status']}', nothing to approve")
            continue
        rec["status"] = verdict
        rec["reviewed"] = now()
        if args.note:
            rec["note"] = args.note
        if verdict == "rejected":
            # Everything after a rejected stage is stale.
            for later in STAGES[STAGES.index(args.stage) + 1:]:
                lr = stage_rec(a, later)
                if lr["status"] not in ("pending", "skipped"):
                    lr["status"] = "pending"
                    lr["stale"] = True
        print(f"[{verdict}] {aid} {args.stage}" + (f": {args.note}" if args.note else ""))
    proj.save()


def stage_image(proj: Project, a: dict, stage: str) -> Path | None:
    rec = stage_rec(a, stage)
    key = {"concept": "image", "prep": "image", "model": "preview", "rig": "preview", "export": None}[stage]
    if key and rec.get(key):
        p = proj.path(rec[key])
        return p if p.exists() else None
    return None


def cmd_review(args) -> None:
    from PIL import Image, ImageDraw, ImageFont

    proj = Project(find_root(args.project))
    items = []
    for a in proj.assets:
        if args.only and a["id"] not in args.only:
            continue
        if args.batch is not None and a.get("batch") != args.batch:
            continue
        rec = stage_rec(a, args.stage)
        if not args.only and rec["status"] != "done":
            continue
        img = stage_image(proj, a, args.stage)
        if img:
            items.append((a, img))
        elif rec.get("source") == "studio":
            print(f"  {a['id']}: no preview image (3D preview: tripo view {rec.get('model_file')})")
    if not items:
        print(f"nothing in '{args.stage}' is waiting for review")
        return
    tile_w, tile_h, label_h, cols = 640, 400, 36, min(3, len(items))
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * (tile_h + label_h)), (32, 32, 36))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    for i, (a, path) in enumerate(items):
        im = Image.open(path).convert("RGB")
        im.thumbnail((tile_w - 16, tile_h - 16))
        x, y = (i % cols) * tile_w, (i // cols) * (tile_h + label_h)
        sheet.paste(im, (x + (tile_w - im.width) // 2, y + (tile_h - im.height) // 2))
        draw.text((x + 12, y + tile_h + 6), f"{a['id']}  [{a.get('tier', '')}]", fill=(235, 235, 235), font=font)
    out = proj.dir / "review" / f"{args.stage}-{dt.datetime.now():%Y%m%d-%H%M%S}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"review sheet: {out}")
    for a, path in items:
        line = f"  {a['id']}: {path}"
        tid = stage_rec(a, args.stage).get("task_id") or stage_rec(a, args.stage).get("model_file")
        if args.stage in ("model", "rig") and tid:
            line += f"   (3D preview: tripo view {tid})"
        print(line)


# ---------------------------------------------------------------- stage: concept (Gemini)

def build_concept_prompt(proj: Project, a: dict) -> str:
    c = proj.config.get("concept", {})
    con = a.get("concept", {})
    if con.get("prompt"):
        body = con["prompt"].strip()
    else:
        templates = c.get("templates", {})
        tpl = templates.get(a.get("kind", ""), templates.get("default", "{description}"))
        body = tpl.format(name=a.get("name", a["id"]), description=a.get("description", ""),
                          palette=a.get("palette", ""), style=c.get("style", ""), kind=a.get("kind", ""))
    lock = c.get("style_lock", "").strip()
    return ". ".join(p for p in [body, lock] if p)


def cmd_concept(args) -> None:
    proj = Project(find_root(args.project))
    chosen, skipped = select(proj, "concept", args.only, args.batch, args.redo)
    for s in skipped:
        print(f"[skip] {s}")
    if not chosen:
        print("nothing to generate")
        return
    c = proj.config.get("concept", {})
    print(f"Concept sheets to generate with Gemini ({len(chosen)}). Billed by Google per image.")
    for a in chosen:
        model = args.model or a.get("concept", {}).get("image_model") or c["models"].get(a.get("tier", "draft"), c["models"]["default"])
        print(f"  {a['id']:28s} {model}")
    if not args.confirm:
        print("\nPlan only. Re-run with --confirm after the user agrees.")
        return

    from dotenv import load_dotenv
    from google import genai
    from google.genai import types
    from io import BytesIO
    from PIL import Image

    load_dotenv(proj.root / ".env")
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        die("set GEMINI_API_KEY in the project's .env")
    client = genai.Client(http_options=types.HttpOptions(api_version="v1beta"))
    for a in chosen:
        con = a.get("concept", {})
        model = args.model or con.get("image_model") or c["models"].get(a.get("tier", "draft"), c["models"]["default"])
        prompt = build_concept_prompt(proj, a)
        contents: list = []
        for ref in con.get("ref_images", []):
            rp = proj.path(ref)
            if rp.exists():
                contents.append(Image.open(rp))
            else:
                print(f"  [warn] {a['id']}: reference image not found: {ref}")
        contents.append(prompt)
        out = proj.asset_dir(a) / "concept.png"
        print(f"[gen]  {a['id']} ({model})")
        try:
            resp = client.models.generate_content(
                model=model, contents=contents,
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio=con.get("aspect_ratio", c.get("aspect_ratio", "16:9")),
                                                   image_size=con.get("image_size", c.get("image_size", "2K")))))
            part = next((p for p in (resp.parts or []) if p.inline_data is not None), None)
            if part is None:
                raise RuntimeError("response contained no image")
            if out.exists():
                out.replace(out.with_name(f"concept-{dt.datetime.now():%Y%m%d-%H%M%S}.png"))
            Image.open(BytesIO(part.inline_data.data)).save(out, format="PNG")
            record(a, "concept", status="done", image=rel(proj.root, out), model=model, prompt=prompt, error=None)
            print(f"[ok]   {rel(proj.root, out)}")
        except Exception as exc:  # noqa: BLE001 - report and continue with the next asset
            record(a, "concept", status="failed", error=str(exc))
            print(f"[err]  {a['id']}: {exc}")
        proj.save()
        time.sleep(args.delay)
    print("\nNext: review the sheets (`review concept`), then `approve concept <ids>` or `reject concept <id> --note ...`.")


def cmd_adopt(args) -> None:
    """Register existing concept images (for example from an older manifest) as finished concept stages."""
    proj = Project(find_root(args.project))
    src = load_json(Path(args.manifest))
    entries = src.get("assets") or src.get("characters") or []
    tier_map = {"low": "draft", "medium": "standard", "high": "standard"}
    added = 0
    existing = {a["id"] for a in proj.assets}
    for e in entries:
        if e["id"] in existing:
            print(f"[skip] {e['id']} already in manifest")
            continue
        img = e.get("output_path") or e.get("image")
        a = {"id": e["id"], "name": e.get("name", e["id"]), "kind": e.get("kind", args.kind), "batch": e.get("batch", 1),
             "tier": tier_map.get(e.get("detail_budget", ""), proj.config.get("default_tier", "draft")),
             "rig": e.get("rig", args.rig),
             "description": e.get("description", ""), "palette": e.get("palette", ""),
             "concept": {"prompt": e.get("prompt", ""), "ref_images": e.get("ref_images", [])}, "stages": {}}
        if "animations" in e:
            a["animations"] = e["animations"]
        if img:
            ip = Path(img.replace("\\", "/"))
            if not ip.is_absolute():
                # Old manifests mix paths relative to their own folder and to the project root.
                cands = [Path(args.base or proj.root) / ip, Path(args.manifest).parent / ip, proj.root / ip]
                ip = next((c for c in cands if c.exists()), cands[0])
            if ip.exists():
                dst = proj.asset_dir(a) / "concept.png"
                shutil.copy(ip, dst)
                a["stages"]["concept"] = {"status": "done", "image": rel(proj.root, dst), "adopted_from": str(ip), "updated": now()}
            else:
                print(f"  [warn] {e['id']}: image not found at {ip}")
        proj.assets.append(a)
        added += 1
    proj.save()
    print(f"adopted {added} assets. Set kind/tier/rig per asset in manifest.json before the model stages.")


# ---------------------------------------------------------------- stage: prep (Tripo image tools)

def prep_job(proj: Project, a: dict) -> list[list[str]]:
    """Return the Tripo commands that turn an approved concept sheet into model-ready input image(s)."""
    pc = proj.config.get("prep", {})
    concept = stage_rec(a, "concept").get("image")
    rigged = a.get("rig", "none") != "none"
    kind = a.get("kind", "default")
    prompts = pc.get("prompts", {})
    prompt = (a.get("prep_prompt") or prompts.get(kind) or prompts.get("default", "")).format(
        name=a.get("name", a["id"]), description=a.get("description", ""))
    odir = rel(proj.root, proj.asset_dir(a) / "prep")
    i2i = ["generate", "image-to-image", concept, "--prompt", prompt, "-o", odir, "--name", f"{a['id']}-prep", "--yes"]
    if rigged and pc.get("t_pose_for_rigged", True):
        i2i += ["-p", "template=t_pose"]
    if pc.get("image_model"):
        i2i += ["--model", pc["image_model"]]
    for k, v in pc.get("params", {}).items():
        i2i += ["-p", f"{k}={v}"]
    cmds = [i2i]
    if tier_cfg(proj, a).get("input") == "multiview":
        cmds.append(["generate", "image-to-multiview", "<prep image>", "-o", rel(proj.root, proj.asset_dir(a) / "prep" / "views"),
                     "--name", f"{a['id']}-views", "--yes"])
    return cmds


def cmd_prep(args) -> None:
    proj = Project(find_root(args.project))
    chosen, skipped = select(proj, "prep", args.only, args.batch, args.redo)
    for s in skipped:
        print(f"[skip] {s}")
    if not chosen:
        print("nothing to prepare")
        return
    avg = observed(proj, "prep")
    print(f"Model-ready images to make with Tripo ({len(chosen)}). The CLI does not estimate image costs"
          + (f"; observed average so far: {avg} credits per asset." if avg is not None else "; the first run shows the real price."))
    for a in chosen:
        print(f"\n  {a['id']}  (kind {a.get('kind')}, rig {a.get('rig', 'none')}, tier {a.get('tier')})")
        for c in prep_job(proj, a):
            print("    tripo " + " ".join(_q(x) for x in c))
    if not args.confirm:
        print("\nPlan only. Re-run with --confirm after the user agrees.")
        return
    for a in chosen:
        cmds = prep_job(proj, a)
        code, out = tripo(cmds[0])
        if code != 0:
            if handle_tripo_failure(a, "prep", code, out):
                proj.save()
                return
            proj.save()
            continue
        img = first_file(out, IMAGE_EXT)
        rec = {"status": "done", "task_id": out.get("task_id"), "image": rel(proj.root, img) if img else None,
               "credits": out.get("credits_consumed"), "error": None, "views": None, "views_task_id": None}
        if len(cmds) > 1 and img:
            mv = cmds[1]
            mv[2] = rel(proj.root, img)
            code, out2 = tripo(mv)
            if code != 0:
                rec["status"] = "failed"
                rec["error"] = f"multiview: {out2.get('error') or code}"
            else:
                rec["views_task_id"] = out2.get("task_id")
                odir = Path(out2.get("output_dir") or "")
                views = {}
                for f in out2.get("files", []) or []:
                    for v in ("front", "back", "left", "right"):
                        if v in f.lower() and Path(f).suffix.lower() in IMAGE_EXT:
                            views[v] = rel(proj.root, odir / f if odir else f)
                rec["views"] = views or None
                rec["credits"] = (rec["credits"] or 0) + (out2.get("credits_consumed") or 0)
        record(a, "prep", **rec)
        proj.save()
        print(f"[{'ok' if rec['status'] == 'done' else 'err'}]   {a['id']}: {rec.get('image')} ({rec.get('credits')} credits)")
    print("\nNext: `review prep`, then approve or reject. Check: one subject, full body, nothing cropped, no text, held items removed.")


# ---------------------------------------------------------------- stage: model (Tripo 3D generation)

def model_job(proj: Project, a: dict, dry: bool) -> list[str]:
    prep = stage_rec(a, "prep")
    odir = rel(proj.root, proj.asset_dir(a) / "model")
    common = model_params(proj, a) + ["-o", odir, "--name", f"{a['id']}-model", "--yes"]
    views = prep.get("views") or {}
    if tier_cfg(proj, a).get("input") == "multiview" and not dry:
        if "front" in views and len(views) >= 2:
            files = [views[v] for v in ("front", "left", "back", "right") if v in views]
            return ["make", *files, *common]
        if prep.get("views_task_id"):
            return ["generate", "multiview-to-model", prep["views_task_id"], *common]
    return ["make", prep["image"], *common]


def cmd_model(args) -> None:
    proj = Project(find_root(args.project))
    chosen, skipped = select(proj, "model", args.only, args.batch, args.redo)
    for s in skipped:
        print(f"[skip] {s}")
    if not chosen:
        print("nothing to model")
        return
    total, unknown = 0.0, []
    print(f"3D models to generate with Tripo ({len(chosen)}):")
    for a in chosen:
        if not stage_rec(a, "prep").get("image"):
            die(f"{a['id']}: prep stage has no image recorded")
        code, plan = tripo(model_job(proj, a, dry=True) + ["--dry-run"], quiet=True)
        if code != 0 or not plan.get("valid", False):
            die(f"{a['id']}: dry run failed: {plan.get('errors') or plan.get('error') or code}")
        est = plan.get("generation_credits_estimate")
        if est is None:
            unknown.append(a["id"])
        else:
            total += est
        warn = f"  warnings: {'; '.join(plan.get('warnings', []))}" if plan.get("warnings") else ""
        seeds = " ".join(f"{k}={v}" for k, v in model_param_dict(proj, a).items() if k.endswith("_seed"))
        print(f"  {a['id']:28s} tier {a.get('tier', ''):9s} {plan.get('model', ''):16s} est {est if est is not None else '?'} credits"
              + (f"  ({seeds})" if seeds else "") + warn)
    print(f"\nEstimated total: {total:g} credits" + (f" plus unestimated: {', '.join(unknown)}" if unknown else "")
          + " (Tripo list price for generation; failed tasks are refunded).")
    bal = tripo_balance()
    if bal is not None:
        print(f"Balance: {bal:g} credits")
        if bal < total:
            die("balance is below the estimate. Top up (`tripo topup`) or run fewer assets (--only / --batch).", 4)
    if not args.confirm:
        print("\nPlan only. Re-run with --confirm after the user agrees to this spend.")
        return
    for a in chosen:
        seeds = {k: v for k, v in model_param_dict(proj, a).items() if k.endswith("_seed")}
        code, out = tripo(model_job(proj, a, dry=False))
        if code != 0:
            if handle_tripo_failure(a, "model", code, out):
                proj.save()
                return
            proj.save()
            continue
        mf = first_file(out, MODEL_EXT)
        pv = out.get("preview") or first_file(out, IMAGE_EXT, prefer=("preview",))
        record(a, "model", status="done", source=None, engine_file=None, studio_credits=None, seeds=seeds or None,
               task_id=out.get("task_id"), credits=out.get("credits_consumed"),
               model_file=rel(proj.root, mf) if mf else None, preview=rel(proj.root, pv) if pv else None, error=None)
        proj.save()
        print(f"[ok]   {a['id']}: {mf} ({out.get('credits_consumed')} credits)")
    print("\nNext: `review model` (look at previews, open `tripo view <task_id>` to spin each one), then approve or reject.")


# ---------------------------------------------------------------- Studio MCP route (Studio plan credits)
#
# The Tripo Studio MCP can only be called by the agent, not from this script. So `studio-plan` prints what to
# ask for, the agent runs the MCP tools, and `studio-import` brings the downloaded file through the same gates.

# pipeline.json tier model -> (family, model_version, reference base credits)
STUDIO_MODELS = {
    "tripo-v3.1": ("hd", "v3.1-20260211", 15),
    "tripo-p2": ("smart_mesh", "Nexus-v2.0-20260801", 100),
}


def studio_job(proj: Project, a: dict) -> dict:
    tc = tier_cfg(proj, a)
    if tc["model"] not in STUDIO_MODELS:
        die(f"{a['id']}: no Studio MCP equivalent known for model '{tc['model']}' (add it to STUDIO_MODELS)")
    family, version, base = STUDIO_MODELS[tc["model"]]
    params = dict(tc.get("params", {}))
    params.update(a.get("tripo_params", {}))
    quality = params.get("texture_quality", "standard")
    args = {"family": family, "model_version": version, "texture": True, "texture_quality": quality}
    fl = a.get("face_limit") or params.get("face_limit") or proj.config.get("face_limits", {}).get(a.get("kind", ""))
    if fl:
        args["face_limit"] = fl
    if family == "smart_mesh":
        args["quad"] = False  # Smart Mesh P2 defaults to quads
    if params.get("pbr"):
        args["pbr"] = True
    # A redo is a new operation, so it needs a new key; a retry of the same one must reuse it.
    args["idempotency_key"] = f"{proj.config.get('project', 'game')}-{a['id']}-model-{model_attempt(a)}"
    prep = stage_rec(a, "prep")
    views = prep.get("views") or {}
    if tc.get("input") == "multiview" and "front" in views and len(views) >= 2:
        tool, inputs = "tripo_multiview_to_model", views
    else:
        tool, inputs = "tripo_image_to_model", {"image": prep.get("image")}
    estimate = base + (20 if quality == "detailed" else 10) + (5 if params.get("pbr") else 0)
    notes = [k for k in params if k not in ("texture_quality", "face_limit", "pbr")]
    return {"id": a["id"], "tool": tool, "input_files": inputs, "arguments": args,
            "estimated_studio_credits": estimate, "dropped_params": notes}


def cmd_studio_plan(args) -> None:
    proj = Project(find_root(args.project))
    chosen, skipped = select(proj, "model", args.only, args.batch, args.redo)
    for s_ in skipped:
        print(f"[skip] {s_}")
    if not chosen:
        print("nothing to model")
        return
    jobs = []
    for a in chosen:
        if not stage_rec(a, "prep").get("image"):
            die(f"{a['id']}: prep stage has no image recorded")
        jobs.append(studio_job(proj, a))
    print(json.dumps(jobs, indent=2))
    total = sum(j["estimated_studio_credits"] for j in jobs)
    print(f"\n{len(jobs)} model(s), about {total} STUDIO credits (reference estimate, not a quote; no API credits).")
    print("Show the user this plan and wait for a yes. Then follow references/studio-mcp.md.")


def glb_required_extensions(path: Path) -> list[str]:
    with path.open("rb") as f:
        head = f.read(20)
        if len(head) < 20 or head[:4] != b"glTF" or head[16:20] != b"JSON":
            die(f"{path} is not a readable GLB file")
        doc = json.loads(f.read(int.from_bytes(head[12:16], "little")))
    return doc.get("extensionsRequired", [])


def cmd_studio_import(args) -> None:
    proj = Project(find_root(args.project))
    a = proj.asset(args.id)
    stage = args.stage
    ok, why = ready_for(a, stage)
    if not ok:
        die(f"{a['id']}: {why}")
    status = stage_rec(a, stage)["status"]
    if status in ("done", "approved") and not args.redo:
        die(f"{a['id']}: {stage} is already {status} (add --redo to replace it)")
    src = Path(args.file).resolve()
    engine = Path(args.engine_file).resolve() if args.engine_file else None
    preview = Path(args.preview).resolve() if args.preview else None
    for f in (src, engine, preview):
        if f and not f.is_file():
            die(f"file not found: {f}")
    if src.suffix.lower() != ".glb":
        die("--file must be a GLB (QA and review read it); pass the FBX as --engine-file")
    if "EXT_meshopt_compression" in glb_required_extensions(src):
        die(f"{src.name} is meshopt-compressed, which local tools may not read. Decode it first:\n"
            f"  npx @gltf-transform/cli copy \"{src}\" \"{src.with_name(src.stem + '-decoded.glb')}\"")
    folder = proj.asset_dir(a) / ("model" if stage == "model" else "anim") / f"studio-{dt.datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)

    def keep(f: Path | None, name: str) -> str | None:
        if not f:
            return None
        shutil.copy(f, folder / (name + f.suffix.lower()))
        return rel(proj.root, folder / (name + f.suffix.lower()))

    extra = {}
    if stage == "rig":
        extra = {"animations": args.animations or [], "fixed_file": None, "fixes": [], "rig_task_id": None}
    record(a, stage, status="done", source="studio", task_id=None, credits=None, studio_credits=args.credits,
           studio_task_id=args.task_id, studio_model_id=args.model_id, model_file=keep(src, "model"),
           engine_file=keep(engine, "engine"), preview=keep(preview, "preview"), error=None, **extra)
    proj.save()
    print(f"[ok]   {a['id']}: {stage} imported from Studio -> {stage_rec(a, stage)['model_file']}")
    print(f"Next: `qa --only {a['id']}` and `angle --only {a['id']}`, show the user, then approve or reject {stage}.")


# ---------------------------------------------------------------- stage: rig + animate (Tripo)

def rig_jobs(proj: Project, a: dict) -> tuple[list[str], list[str] | None]:
    rc = proj.config.get("rig", {})
    model_task = stage_rec(a, "model")["task_id"]
    rig_args = [f"out_format={rc.get('out_format', 'glb')}"]
    rtype = a.get("rig")
    if rtype and rtype not in ("auto", "none"):
        rig_args.append(f"rig_type={rtype}")
    if rtype in (None, "auto", "biped") and rc.get("spec") and rc["spec"] != "tripo":
        rig_args.append(f"spec={rc['spec']}")
    rig = ["make", model_task, "--then", "rig-check,rig:" + ",".join(rig_args),
           "-o", rel(proj.root, proj.asset_dir(a) / "rig"), "--name", f"{a['id']}-rig", "--yes"]
    anims = a.get("animations")
    if anims is None:
        anims = rc.get("default_animations", {}).get(rtype or "auto", [])
    if not anims:
        return rig, None
    if len(anims) > 5:
        die(f"{a['id']}: Tripo retargets at most 5 animations per task (got {len(anims)})")
    ret = ["anim", "retarget", "<rig task>", "--animation", *anims, "--out-format", rc.get("out_format", "glb"),
           "-o", rel(proj.root, proj.asset_dir(a) / "anim"), "--name", f"{a['id']}-anim", "--yes"]
    if a.get("animate_in_place", rc.get("animate_in_place", True)):
        ret.append("--animate-in-place")
    return rig, ret


def cmd_rig(args) -> None:
    proj = Project(find_root(args.project))
    chosen, skipped = select(proj, "rig", args.only, args.batch, args.redo)
    for s in skipped:
        print(f"[skip] {s}")
    for a in [x for x in chosen if stage_rec(x, "model").get("source") == "studio"]:
        print(f"[skip] {a['id']}: its model came from Studio, so rig it in Studio and use `studio-import rig`")
        chosen.remove(a)
    if not chosen:
        print("nothing to rig (assets with rig: none are skipped automatically)")
        return
    avg = observed(proj, "rig")
    print(f"Rigging with Tripo ({len(chosen)}). Rig check, rig and each animation are billed separately and the CLI "
          "does not estimate them" + (f"; observed average so far: {avg} credits per asset." if avg is not None
                                      else "; Tripo's API examples show about 25 credits per rig and 10 per animation. "
                                           "The first asset shows the real price."))
    for a in chosen:
        rig, ret = rig_jobs(proj, a)
        print(f"\n  {a['id']}  (rig {a.get('rig')})")
        print("    tripo " + " ".join(_q(x) for x in rig))
        if ret:
            print("    tripo " + " ".join(_q(x) for x in ret))
    if not args.confirm:
        print("\nPlan only. Re-run with --confirm after the user agrees.")
        return
    for a in chosen:
        rig, ret = rig_jobs(proj, a)
        code, out = tripo(rig)
        if code != 0:
            if handle_tripo_failure(a, "rig", code, out):
                proj.save()
                return
            proj.save()
            continue
        credits = out.get("credits_consumed") or 0
        if "rig" not in (out.get("type") or "") or "check" in (out.get("type") or ""):
            record(a, "rig", status="failed", credits=credits, error="rig check says this model is not riggable; "
                   "regenerate the model from a clearer T-pose image or set rig: none", task_id=out.get("task_id"))
            proj.save()
            print(f"[err]  {a['id']}: not riggable")
            continue
        rec = {"status": "done", "task_id": out.get("task_id"), "rig_task_id": out.get("task_id"), "error": None,
               "source": None, "engine_file": None, "studio_credits": None}
        mf = first_file(out, MODEL_EXT)
        pv = out.get("preview") or first_file(out, IMAGE_EXT, prefer=("preview",))
        if ret:
            ret[2] = out["task_id"]
            code2, out2 = tripo(ret)
            if code2 != 0:
                rec.update(status="failed", error=f"retarget: {out2.get('error') or code2}")
                if code2 in STOP_CODES:
                    record(a, "rig", credits=credits, model_file=rel(proj.root, mf) if mf else None, **rec)
                    proj.save()
                    print(f"stopping: {STOP_CODES[code2]}")
                    return
            else:
                credits += out2.get("credits_consumed") or 0
                rec["task_id"] = out2.get("task_id")
                mf = first_file(out2, MODEL_EXT) or mf
                pv = out2.get("preview") or pv
                rec["animations"] = ret[4:ret.index("--out-format")]
        record(a, "rig", credits=credits, model_file=rel(proj.root, mf) if mf else None,
               preview=rel(proj.root, pv) if pv else None, **rec)
        proj.save()
        print(f"[{'ok' if rec['status'] == 'done' else 'err'}]   {a['id']}: {mf} ({credits} credits)")
    print("\nNext: open each with `tripo view <task_id>` to watch the animations, then approve or reject.")


# ---------------------------------------------------------------- stage: export

def export_source(a: dict) -> tuple[str | None, str | None]:
    r = stage_rec(a, "rig")
    if r.get("status") == "approved" and r.get("fixed_file"):
        return r["fixed_file"], None  # Blender-fixed local file: Tripo's convert would start from the unfixed task
    if r.get("status") == "approved" and r.get("model_file"):
        return r["model_file"], r.get("task_id")
    m = stage_rec(a, "model")
    return m.get("model_file"), m.get("task_id")


def export_code_model(proj: "Project", chosen: list, cm: dict) -> None:
    """Free, local export for engines that only take code: runs the project's converter
    (export.code_model.command) on each model and writes a source file per asset."""
    tri_cfg = cm.get("triangles", {})
    max_chars = int(cm.get("max_chars", 0) or 0)
    for a in chosen:
        src, _ = export_source(a)
        if not src:
            die(f"{a['id']}: no model file recorded")
        pascal = "".join(w.capitalize() for w in a["id"].split("_"))
        subs = {"src": str(proj.path(src)), "id": a["id"], "NAME": a.get("export_name") or a["id"].upper(), "Pascal": pascal}
        subs["triangles"] = str(a.get("export_triangles") or tri_cfg.get(a.get("kind", ""), tri_cfg.get("default", 800)))
        dest = proj.path(cm.get("dir", ".")) / cm.get("file", "model{Pascal}.ts").format(**subs)
        subs["dest"] = str(dest)
        cmd = [part.format(**subs) for part in cm["command"]]
        print(f"[run]  {a['id']}: {subs['triangles']} triangles -> {rel(proj.root, dest)}")
        res = subprocess.run(cmd, cwd=proj.root, capture_output=True, text=True)
        if res.returncode != 0:
            print(res.stdout[-2000:], res.stderr[-2000:])
            record(a, "export", status="failed", error=f"converter exited {res.returncode}")
            proj.save()
            continue
        if res.stdout.strip():
            print("       " + res.stdout.strip().splitlines()[-1])
        size = dest.stat().st_size
        note = f"{size} chars"
        if max_chars and size > max_chars:
            note += f", over the {max_chars} budget: lower export_triangles for this asset"
            print(f"[warn] {a['id']}: {note}")
        record(a, "export", status="done", file=rel(proj.root, dest), source=src, credits=0,
               triangles=int(subs["triangles"]), chars=size, error=None)
        proj.save()
        print(f"[ok]   {a['id']}: {rel(proj.root, dest)} ({note})")
    url = cm.get("preview_url")
    if url:
        names = ",".join(Path(stage_rec(a, "export").get("file", "")).stem for a in chosen if stage_rec(a, "export").get("file"))
        print(f"\nPreview in the game's own shader (dev server running): {url.format(files=names)}")
    print("Check it there before showing the user: colour bands, trim and openings must still read. If they don't,\n"
          "raise export_triangles while the file stays under max_chars; if that still fails, stop and ask the user.\n"
          "Next: the user sees it working in the game, then `approve export <ids>`.")


def cmd_export(args) -> None:
    proj = Project(find_root(args.project))
    chosen, skipped = select(proj, "export", args.only, args.batch, args.redo)
    for s in skipped:
        print(f"[skip] {s}")
    if not chosen:
        print("nothing to export")
        return
    ec = proj.config.get("export", {})
    if ec.get("code_model", {}).get("command"):
        return export_code_model(proj, chosen, ec["code_model"])
    fmt = ec.get("format", "glb").lower()
    conv = {k: v for k, v in ec.get("convert", {}).items() if v not in (None, False, "")}
    dest_dir = proj.path(ec.get("dir", "assets/models"))
    plans = []
    for a in chosen:
        src, task = export_source(a)
        if not src:
            die(f"{a['id']}: no model file recorded")
        needs_convert = Path(src).suffix.lower().lstrip(".") != fmt or bool(conv)
        final = stage_rec(a, "rig") if stage_rec(a, "rig").get("status") == "approved" else stage_rec(a, "model")
        if final.get("source") == "studio" and not final.get("fixed_file"):
            engine = final.get("engine_file")
            if engine and Path(engine).suffix.lower().lstrip(".") == fmt:
                src, needs_convert = engine, False
            elif Path(src).suffix.lower().lstrip(".") == fmt:
                needs_convert = False
            else:
                die(f"{a['id']}: Studio asset with no {fmt.upper()} file. Export it with tripo_export_model and run "
                    "`studio-import` again with --redo --engine-file")
        if needs_convert and task is None:
            die(f"{a['id']}: the export source is a Blender-fixed file, and Tripo's convert only works from its own "
                "task (the fix would be lost). Export to the engine format in Blender instead, or drop the fix.")
        sub = a.get("export_subdir") or ec.get("subdirs", {}).get(a.get("kind", ""), "")
        dest = dest_dir / sub / f"{a['id']}.{fmt}"
        plans.append((a, src, task, needs_convert, dest))
        print(f"  {a['id']:28s} {src} -> {rel(proj.root, dest)}" + ("  [Tripo convert, paid]" if needs_convert else "  [copy, free]"))
    if any(p[3] for p in plans):
        flags = " ".join(f"--{k.replace('_', '-')}" + ("" if v is True else f" {v}") for k, v in conv.items())
        print(f"\nConvert settings: format {fmt.upper()} {flags}. Non-default options bill as Tripo's 'complex convert'.")
        if not args.confirm:
            print("Plan only. Re-run with --confirm after the user agrees.")
            return
    for a, src, task, needs_convert, dest in plans:
        dest.parent.mkdir(parents=True, exist_ok=True)
        credits = 0
        if needs_convert:
            cmd = ["model", "convert", task, "--format", fmt.upper(), "-o", rel(proj.root, proj.asset_dir(a) / "export"),
                   "--name", f"{a['id']}-export", "--yes"]
            for k, v in conv.items():
                cmd += [f"--{k.replace('_', '-')}"] + ([] if v is True else [str(v)])
            code, out = tripo(cmd)
            if code != 0:
                if handle_tripo_failure(a, "export", code, out):
                    proj.save()
                    return
                proj.save()
                continue
            credits = out.get("credits_consumed") or 0
            src = first_file(out, MODEL_EXT) or src
        shutil.copy(proj.path(src), dest)
        record(a, "export", status="done", file=rel(proj.root, dest), source=rel(proj.root, src), credits=credits, error=None,
               optimized=None)  # a new export replaces any optimized file
        proj.save()
        print(f"[ok]   {a['id']}: {rel(proj.root, dest)}")
    print("\nNext: optional Blender QA, load it in the game, then `approve export <ids>`.")


# ---------------------------------------------------------------- optimize: web delivery (free, local)

GLTF_TRANSFORM_VERSION = "4.5.1"
OPTIMIZE_DEFAULTS = {"geometry": "meshopt", "textures": "webp", "texture_size": 1024, "lods": [], "max_kb": {}}


def gltf_transform_cmd() -> list[str]:
    exe = shutil.which("gltf-transform")
    if exe:
        return [exe]
    npx = shutil.which("npx")
    if npx:
        return [npx, "--yes", f"@gltf-transform/cli@{GLTF_TRANSFORM_VERSION}"]
    die("needs Node: install @gltf-transform/cli (`npm install -g @gltf-transform/cli`), or put npx on PATH "
        "(with fnm: `fnm env --shell powershell | Out-String | Invoke-Expression`)")
    raise SystemExit


def optimize_steps(src: Path, dest: Path, cfg: dict) -> list[tuple[list[str], Path]]:
    """gltf-transform commands for one file: the optimized file, then one per LOD ratio."""
    opts = ["--compress", str(cfg["geometry"]), "--texture-compress", str(cfg["textures"]),
            "--simplify", "false"]  # Tripo already met the face budget; don't reshape approved models
    if cfg.get("texture_size"):
        opts += ["--texture-size", str(cfg["texture_size"])]
    steps = [(["optimize", str(src), str(dest), *opts], dest)]
    for i, ratio in enumerate(cfg.get("lods") or [], start=1):
        lod = dest.with_name(f"{dest.stem}.lod{i}.glb")
        tmp = dest.with_name(f"{dest.stem}.lod{i}.tmp.glb")
        steps.append((["simplify", str(src), str(tmp), "--ratio", str(ratio), "--error", "0.001"], tmp))
        steps.append((["optimize", str(tmp), str(lod), *opts], lod))
    return steps


def cmd_optimize(args) -> None:
    """Shrink exported GLBs for browsers and kiosks: meshopt geometry, WebP or KTX2 textures, optional LODs.
    Keeps an unoptimized copy for Blender QA and re-runs."""
    proj = Project(find_root(args.project))
    cfg = {**OPTIMIZE_DEFAULTS, **(proj.config.get("export", {}).get("optimize") or {})}
    if cfg["textures"] == "ktx2" and not (shutil.which("ktx") or shutil.which("toktx")):
        die("textures: ktx2 needs KTX-Software (`ktx` on PATH). Use \"webp\", or install it from "
            "github.com/KhronosGroup/KTX-Software/releases")
    jobs: list[tuple[dict | None, Path, Path]] = []
    if args.file:
        src = Path(args.file).resolve()
        jobs.append((None, src, Path(args.out).resolve() if args.out else src.with_name(f"{src.stem}.web.glb")))
    else:
        for a in proj.assets:
            if args.only and a["id"] not in args.only:
                continue
            if args.batch is not None and a.get("batch") != args.batch:
                continue
            e = stage_rec(a, "export")
            if e.get("status") not in ("done", "approved") or not e.get("file"):
                if args.only:
                    print(f"[skip] {a['id']}: not exported yet")
                continue
            if Path(e["file"]).suffix.lower() != ".glb":
                if args.only:
                    print(f"[skip] {a['id']}: {Path(e['file']).suffix} export; optimize is for GLB (web) engines")
                continue
            if e.get("optimized") and not args.redo:
                if args.only:
                    print(f"[skip] {a['id']}: already optimized (add --redo after a new export)")
                continue
            # A re-run starts again from the kept original, never from an already optimized file.
            src = proj.path(e["optimized"]["unoptimized"]) if e.get("optimized") else proj.path(e["file"])
            jobs.append((a, src, proj.path(e["file"])))
    if not jobs:
        print("nothing to optimize (needs approved or done GLB exports)")
        return
    print(f"gltf-transform {GLTF_TRANSFORM_VERSION} (free, local): geometry {cfg['geometry']}, textures {cfg['textures']}"
          + (f" max {cfg['texture_size']}px" if cfg.get("texture_size") else "") + (f", LODs {cfg['lods']}" if cfg.get("lods") else ""))
    if not args.confirm:
        for a, src, dest in jobs:
            print(f"  {(a or {}).get('id', src.name):28s} {rel(proj.root, src)} -> {rel(proj.root, dest)}")
        print("\nPlan only (free, but it rewrites the exported files). Re-run with --confirm.")
        return
    tool = gltf_transform_cmd()
    budgets = cfg.get("max_kb") or {}
    for a, src, dest in jobs:
        label = a["id"] if a else src.name
        if a is not None:
            keep = proj.asset_dir(a) / "export" / f"{a['id']}.unoptimized.glb"
            keep.parent.mkdir(parents=True, exist_ok=True)
            if src.resolve() != keep.resolve():
                shutil.copy(src, keep)
            src = keep
        failed = None
        for cmd, out in optimize_steps(src, dest, cfg):
            res = subprocess.run(tool + cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace")
            if res.returncode != 0 or not out.exists():
                failed = res.stdout.strip()[-800:] or f"gltf-transform exited {res.returncode}"
                break
        for tmp in dest.parent.glob(f"{dest.stem}.lod*.tmp.glb"):
            tmp.unlink(missing_ok=True)
        if failed:
            print(f"[err]  {label}: {failed}")
            if a is not None and src != dest and not dest.exists():
                shutil.copy(src, dest)  # never leave the game without its model
            continue
        before, after = src.stat().st_size / 1024, dest.stat().st_size / 1024
        lods = sorted(dest.parent.glob(f"{dest.stem}.lod[0-9]*.glb"))
        limit = budgets.get((a or {}).get("kind", ""), budgets.get("default"))
        note = f"  over the {limit} KB budget" if limit and after > limit else ""
        print(f"[ok]   {label}: {before:,.0f} KB -> {after:,.0f} KB ({100 * after / before:.0f}%)"
              + (f", {len(lods)} LODs" if lods else "") + note)
        if a is not None:
            e = stage_rec(a, "export")
            e["optimized"] = {"unoptimized": rel(proj.root, src), "kb_before": round(before), "kb_after": round(after),
                              "lods": [rel(proj.root, p) for p in lods], "settings": cfg, "updated": now()}
            proj.save()
    print("\nNext: load the optimized files in the game (GLTFLoader needs MeshoptDecoder, and KTX2Loader for ktx2), "
          "check they look the same, then approve export.")


# ---------------------------------------------------------------- Blender QA (free, read-only)

def find_blender(proj: Project | None) -> str | None:
    cands = [os.environ.get("BLENDER_PATH"), (proj.config.get("blender", {}) or {}).get("path") if proj else None,
             shutil.which("blender")]
    for c in cands:
        if c and Path(c).exists():
            return str(c)
    pf = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"]
    found = []
    for base in pf:
        found += list(base.glob("Blender*/blender.exe"))
    found += [Path("/Applications/Blender.app/Contents/MacOS/Blender")]
    found = [f for f in found if f.exists()]

    def ver(p: Path) -> tuple:
        digits = "".join(ch if ch.isdigit() or ch == "." else " " for ch in p.parent.name).split()
        return tuple(int(x) for x in digits[0].split(".") if x) if digits else ()
    found.sort(key=ver, reverse=True)
    return str(found[0]) if found else None


def qa_target(proj: Project, a: dict) -> str | None:
    e = stage_rec(a, "export")
    opt = e.get("optimized") or {}
    if opt.get("unoptimized") and proj.path(opt["unoptimized"]).exists():
        return opt["unoptimized"]  # Blender may not read meshopt/WebP; the optimized file has the same content
    if e.get("file") and proj.path(e["file"]).exists():
        return e["file"]
    r = stage_rec(a, "rig")
    if r.get("status") in ("done", "approved") and (r.get("fixed_file") or r.get("model_file")):
        return r.get("fixed_file") or r["model_file"]
    return stage_rec(a, "model").get("model_file")


def run_blender_qa(blender: str, model: Path, report: Path) -> dict:
    script = Path(__file__).resolve().parent / "blender_qa.py"
    # --factory-startup: ignore user add-ons, so a second MCP bridge never starts and fights for its port.
    proc = subprocess.run([blender, "--background", "--factory-startup", "--python", str(script), "--", str(model), str(report)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace", timeout=600)
    if not report.exists():
        return {"ok": False, "error": f"Blender wrote no report (exit {proc.returncode}): {proc.stdout[-800:]}"}
    return load_json(report)


def qa_findings(proj: Project, a: dict | None, rep: dict) -> list[str]:
    if not rep.get("ok"):
        return [f"FAIL could not inspect: {rep.get('error')}"]
    out = []
    kind = (a or {}).get("kind", "")
    limit = (a or {}).get("face_limit") or proj.config.get("face_limits", {}).get(kind)
    tris = rep.get("triangles", 0)
    if limit and tris > limit * 1.15:
        out.append(f"WARN {tris} triangles is over the {kind} budget of {limit}")
    size = rep.get("size_m", {})
    h, w = size.get("z", 0), max(size.get("x", 0), size.get("y", 0))
    if h and abs(rep.get("feet_offset_m", 0)) > 0.02 * h:
        out.append(f"WARN origin is not at the feet/base: lowest point is {rep['feet_offset_m']} m from it "
                   "(fix with export.convert.pivot_to_center_bottom, or in the engine)")
    cx, cy = rep.get("center_offset_m", [0, 0])
    if w and max(abs(cx), abs(cy)) > 0.1 * w:
        out.append(f"WARN model is off-center from its origin by ({cx}, {cy}) m")
    # Only expect a skeleton once the rig stage has produced the file being checked.
    rigged = (a is not None and a.get("rig", "none") != "none"
              and stage_rec(a, "rig").get("status") in ("done", "approved"))
    if rigged and not rep.get("armatures"):
        out.append("WARN asset should be rigged but the file has no skeleton")
    if rigged:
        want = stage_rec(a, "rig").get("animations") or []
        if want and len(rep.get("actions", [])) < len(want):
            out.append(f"WARN expected {len(want)} animations, file has {len(rep.get('actions', []))}")
    if not rep.get("images"):
        out.append("WARN no textures found")
    if rep.get("islands", 0) > 200:
        out.append(f"INFO {rep['islands']} separate mesh pieces (normal for AI models; only a problem if pieces float loose)")
    if rep.get("non_manifold_edges", 0) > max(50, tris * 0.02):
        out.append(f"INFO {rep['non_manifold_edges']} open/non-manifold edges (holes); usually invisible in game")
    return out or ["OK all checks passed"]


def cmd_qa(args) -> None:
    proj = Project(find_root(args.project))
    blender = find_blender(proj)
    if not blender:
        die("Blender not found. Install it, or set BLENDER_PATH, or `blender.path` in pipeline.json.")
    jobs: list[tuple[dict | None, Path, Path]] = []
    if args.file:
        f = Path(args.file).resolve()
        jobs.append((None, f, proj.dir / "review" / f"qa-{f.stem}.json"))
    else:
        for a in proj.assets:
            if args.only and a["id"] not in args.only:
                continue
            if args.batch is not None and a.get("batch") != args.batch:
                continue
            t = qa_target(proj, a)
            if t:
                jobs.append((a, proj.path(t), proj.asset_dir(a) / "qa.json"))
            elif args.only:
                print(f"[skip] {a['id']}: no model file yet")
    if not jobs:
        print("nothing to inspect (no model files yet)")
        return
    print(f"Blender: {blender}  (free, read-only)")
    for a, model, report in jobs:
        rep = run_blender_qa(blender, model, report)
        findings = qa_findings(proj, a, rep)
        label = a["id"] if a else model.name
        s = rep.get("size_m", {})
        print(f"\n{label}: {rel(proj.root, model)}")
        if rep.get("ok"):
            tex = ", ".join(f"{i['width']}px" for i in rep["images"][:3])
            clips = ", ".join(x["name"] for x in rep["actions"][:5])
            bones = sum(x["bones"] for x in rep["armatures"])
            print(f"  {rep['triangles']} tris in {len(rep['meshes'])} meshes; size {s.get('x')} x {s.get('y')} x {s.get('z')} m (z up)")
            print(f"  {len(rep['images'])} textures ({tex or 'none'}); {bones} bones; {len(rep['actions'])} animations ({clips or 'none'})")
        for f in findings:
            print(f"  {f}")
        if a is not None:
            a["qa"] = {"file": rel(proj.root, model), "report": rel(proj.root, report), "findings": findings, "updated": now()}
            proj.save()


# ---------------------------------------------------------------- Blender fix: foot angle (free)

def cmd_fix_feet(args) -> None:
    """Measure, and unless --measure, correct tilted planted feet in the rigged file. Writes a new GLB."""
    proj = Project(find_root(args.project))
    blender = find_blender(proj)
    if not blender:
        die("Blender not found: install it or set BLENDER_PATH (or blender.path in pipeline.json)")
    script = Path(__file__).resolve().parent / "blender_fix_feet.py"
    done = 0
    for a in proj.assets:
        if args.only and a["id"] not in args.only:
            continue
        if args.batch is not None and a.get("batch") != args.batch:
            continue
        r = stage_rec(a, "rig")
        src = r.get("model_file")
        if r.get("status") not in ("done", "approved") or not src:
            if args.only:
                print(f"[skip] {a['id']}: no rigged file yet")
            continue
        out = proj.asset_dir(a) / "fixed" / "model.glb"
        report = proj.asset_dir(a) / "fixed" / "feet.json"
        cmd = [blender, "--background", "--factory-startup", "--python", str(script), "--",
               str(proj.path(src)), str(out), str(report)] + (["--measure-only"] if args.measure else [])
        report.unlink(missing_ok=True)
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                              errors="replace", timeout=900)
        if not report.exists():
            print(f"[err]  {a['id']}: Blender wrote no report (exit {proc.returncode}): {proc.stdout[-600:]}")
            continue
        rep = load_json(report)
        if not rep.get("ok"):
            print(f"[err]  {a['id']}: {rep.get('error')}")
            continue
        print(f"\n{a['id']}: {src}   rest foot pitch {rep.get('rest_pitch_deg')}")
        for clip, feet in rep["clips"].items():
            for foot, c in feet.items():
                after = f" -> {c['after_deg']}" if "after_deg" in c else ""
                flag = "tilted" if c["fix"] else "ok"
                print(f"  {clip:12s} {foot:10s} planted {c['planted_pitch_deg']:6.1f} deg (offset {c['offset_deg']:5.1f}, {flag}){after}")
        if rep.get("fixed"):
            r["fixed_file"] = rel(proj.root, out)
            r["fixes"] = sorted(set(r.get("fixes", []) + ["feet"]))
            done += 1
            print(f"[ok]   wrote {rel(proj.root, out)}; export and qa now use it. Re-run `export` to update the game copy.")
        elif not args.measure:
            print("  nothing to fix")
        proj.save()
    if done:
        print("\nLook at it again in the engine before approving: the planted foot should sit flat.")


# ---------------------------------------------------------------- Blender: game-camera views (free)

def angle_target(proj: Project, a: dict, stage: str) -> str | None:
    if stage == "model":
        return stage_rec(a, "model").get("model_file")
    return qa_target(proj, a)


def cmd_angle(args) -> None:
    """Render each model from the game camera's angle (front and side from above, plus straight down)
    and put them on one contact sheet. Tripo's previews only show the front."""
    from PIL import Image, ImageDraw, ImageFont

    proj = Project(find_root(args.project))
    blender = find_blender(proj)
    if not blender:
        die("Blender not found: install it or set BLENDER_PATH (or blender.path in pipeline.json)")
    script = Path(__file__).resolve().parent / "blender_angle.py"
    elevation = args.elevation or (proj.config.get("review", {}) or {}).get("camera_elevation_deg", 45)
    rows = []
    for a in proj.assets:
        if args.only and a["id"] not in args.only:
            continue
        if args.batch is not None and a.get("batch") != args.batch:
            continue
        src = angle_target(proj, a, args.stage)
        if not src or not proj.path(src).exists():
            if args.only:
                print(f"[skip] {a['id']}: no model file yet")
            continue
        base = proj.asset_dir(a) / "angle" / "view"
        base.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run([blender, "--background", "--factory-startup", "--python", str(script), "--",
                               str(proj.path(src)), str(base) + ".png", str(elevation)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                              errors="replace", timeout=600)
        views = [Path(f"{base}-{v}.png") for v in ("front", "side", "top")]
        if not all(v.exists() for v in views):
            print(f"[err]  {a['id']}: Blender rendered nothing (exit {proc.returncode}): {proc.stdout[-600:]}")
            continue
        rows.append((a, views))
        print(f"[ok]   {a['id']}: {rel(proj.root, views[0].parent)}")
    if not rows:
        print("nothing to render")
        return
    tile, label_h = 320, 30
    sheet = Image.new("RGB", (3 * tile, len(rows) * (tile + label_h)), (32, 32, 36))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    for r, (a, views) in enumerate(rows):
        y = r * (tile + label_h)
        for c, v in enumerate(views):
            sheet.paste(Image.open(v).convert("RGB").resize((tile, tile)), (c * tile, y))
        draw.text((10, y + tile + 4), f"{a['id']}   front {elevation:g} deg | side {elevation:g} deg | top", fill=(235, 235, 235), font=font)
    out = proj.dir / "review" / f"angle-{dt.datetime.now():%Y%m%d-%H%M%S}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"\nangle sheet: {out}\nRead it: check the tops (lids, openings, inner parts) and that nothing is missing from above.")


# ---------------------------------------------------------------- prep: skip when the concept is already clean

def cmd_skip_prep(args) -> None:
    """Use the approved concept image as the model input. Only for single, clean views: one object,
    plain background, no swatches, text or extra views. Saves the prep credits."""
    proj = Project(find_root(args.project))
    for a in proj.assets:
        if a["id"] not in args.ids:
            continue
        con = stage_rec(a, "concept")
        if con.get("status") != "approved" or not con.get("image"):
            print(f"[skip] {a['id']}: concept is not approved yet")
            continue
        if a.get("rig", "none") != "none" and not args.force:
            print(f"[skip] {a['id']}: it will be rigged, so it needs prep's T-pose image (add --force if the concept already is one)")
            continue
        if stage_rec(a, "prep").get("status") in ("done", "approved", "skipped"):
            print(f"[skip] {a['id']}: prep already {stage_rec(a, 'prep')['status']}")
            continue
        record(a, "prep", status="skipped", image=con["image"], credits=0,
               note=args.note or "Skipped: the concept is already a single clean view, so the model uses it directly")
        print(f"[ok]   {a['id']}: prep skipped; the model stage will use {con['image']}")
    proj.save()


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", help="game project root (default: search upward for art-pipeline/)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="create art-pipeline/ in a game project")
    p.add_argument("--engine", choices=list(ENGINE_DEFAULTS))
    p.add_argument("--name")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("doctor", help="check keys, Tripo login and art bible approval")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("status", help="table of every asset and stage")
    p.add_argument("--batch", type=int)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_status)

    for name, verdict in (("approve", "approved"), ("reject", "rejected")):
        p = sub.add_parser(name, help=f"mark a stage {verdict} for one or more assets")
        p.add_argument("stage", choices=STAGES)
        p.add_argument("ids", nargs="+")
        p.add_argument("--note")
        p.set_defaults(fn=lambda a, v=verdict: cmd_approve(a, v))

    p = sub.add_parser("review", help="build a contact sheet of a stage's results")
    p.add_argument("stage", choices=STAGES)
    p.add_argument("--only", nargs="*")
    p.add_argument("--batch", type=int)
    p.set_defaults(fn=cmd_review)

    p = sub.add_parser("adopt", help="register existing concept images from another manifest")
    p.add_argument("manifest")
    p.add_argument("--base", help="folder the manifest's image paths are relative to (default: project root)")
    p.add_argument("--kind", default="character")
    p.add_argument("--rig", default="auto")
    p.set_defaults(fn=cmd_adopt)

    p = sub.add_parser("qa", help="inspect models in Blender (free, read-only): triangles, size, origin, bones, animations")
    p.add_argument("--only", nargs="*")
    p.add_argument("--batch", type=int)
    p.add_argument("--file", help="inspect any model file instead of manifest assets")
    p.set_defaults(fn=cmd_qa)

    p = sub.add_parser("fix-feet", help="Blender (free): level feet that are tilted in Tripo's animations; writes a new GLB")
    p.add_argument("--only", nargs="*")
    p.add_argument("--batch", type=int)
    p.add_argument("--measure", action="store_true", help="only report the foot angles")
    p.set_defaults(fn=cmd_fix_feet)

    p = sub.add_parser("optimize", help="free, local: meshopt + WebP/KTX2 + optional LODs on GLB exports, for web engines")
    p.add_argument("--only", nargs="*")
    p.add_argument("--batch", type=int)
    p.add_argument("--file", help="optimize any GLB instead of manifest exports")
    p.add_argument("--out", help="with --file: output path (default <name>.web.glb)")
    p.add_argument("--redo", action="store_true", help="optimize again from the kept original")
    p.add_argument("--confirm", action="store_true", help="write the files (it is free, but replaces exported files)")
    p.set_defaults(fn=cmd_optimize)

    p = sub.add_parser("angle", help="Blender (free): render models from the game camera's angle, front/side/top, on one sheet")
    p.add_argument("--only", nargs="*")
    p.add_argument("--batch", type=int)
    p.add_argument("--stage", choices=["model", "final"], default="model",
                   help="model: the raw Tripo model (default); final: the newest file (export, fixed or rigged)")
    p.add_argument("--elevation", type=float, help="camera degrees above the ground (default review.camera_elevation_deg or 45)")
    p.set_defaults(fn=cmd_angle)

    p = sub.add_parser("studio-plan", help="free: print the Studio MCP calls for the model stage (spends Studio credits)")
    p.add_argument("--only", nargs="*")
    p.add_argument("--batch", type=int)
    p.add_argument("--redo", action="store_true")
    p.set_defaults(fn=cmd_studio_plan)

    p = sub.add_parser("studio-import", help="free: record a model or rigged file downloaded from Tripo Studio")
    p.add_argument("stage", choices=["model", "rig"])
    p.add_argument("id")
    p.add_argument("--file", required=True, help="downloaded GLB")
    p.add_argument("--engine-file", help="the same asset exported in the engine's format (FBX for Unity/Unreal)")
    p.add_argument("--preview", help="preview image")
    p.add_argument("--task-id", help="Studio task id")
    p.add_argument("--model-id", help="Studio model id")
    p.add_argument("--credits", type=float, help="Studio credits spent, if known")
    p.add_argument("--animations", nargs="*", help="rig stage: animation names baked into the file")
    p.add_argument("--redo", action="store_true", help="replace a done or approved result")
    p.set_defaults(fn=cmd_studio_import)

    p = sub.add_parser("skip-prep", help="use the approved concept as the model input (single clean views only; free)")
    p.add_argument("ids", nargs="+")
    p.add_argument("--note")
    p.add_argument("--force", action="store_true", help="allow it for an asset that will be rigged")
    p.set_defaults(fn=cmd_skip_prep)

    for name, fn in (("concept", cmd_concept), ("prep", cmd_prep), ("model", cmd_model), ("rig", cmd_rig), ("export", cmd_export)):
        p = sub.add_parser(name, help=f"run the {name} stage ({PAID[name]}); prints a plan unless --confirm")
        p.add_argument("--only", nargs="*")
        p.add_argument("--batch", type=int)
        p.add_argument("--redo", action="store_true", help="regenerate even if already done/approved")
        p.add_argument("--confirm", action="store_true", help="actually spend: only after the user agreed to the plan")
        if name == "concept":
            p.add_argument("--model", help="override the Gemini image model")
            p.add_argument("--delay", type=float, default=1.5)
        p.set_defaults(fn=fn)

    args = ap.parse_args()
    # Accept ids separated by commas as well as spaces ("--only a,b c").
    for key in ("only", "ids"):
        if getattr(args, key, None):
            setattr(args, key, [x for s in getattr(args, key) for x in s.split(",") if x])
    args.fn(args)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)  # keep our lines in order with Tripo's live progress
    main()
