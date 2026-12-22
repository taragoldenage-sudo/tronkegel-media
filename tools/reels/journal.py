"""Журнал этапов ролика: после сбоя видно, что готово и с чего продолжать.

  journal.py new ID | status [ID] | done ID ЭТАП [--file ПУТЬ] [--note ТЕКСТ] | approve ID ЭТАП | reopen ID ЭТАП
  journal.py scene ID СЦЕНА --job JOB_ID | allow-repeat HASH
Репозиторий публичный: сценарии, промпты и личные данные сюда не писать.
"""
import argparse, hashlib, json, os, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.environ.get("REELS_JOURNAL_DIR") or ROOT / "reels/state")
STATE = Path(os.environ.get("REELS_STATE_DIR") or ROOT / ".claude/state")
STAGES = ["script", "frames", "voice", "animation", "edit", "qc", "publish"]
NEEDS_APPROVAL = {"script", "frames", "animation", "edit"}
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = ap.add_subparsers(dest="cmd", required=True)
for c in ("new", "status", "done", "approve", "reopen", "scene"):
    s = sub.add_parser(c); s.add_argument("id", nargs="?" if c == "status" else None)
    if c in ("done", "approve", "reopen"): s.add_argument("stage", choices=STAGES)
    if c == "done": s.add_argument("--file"); s.add_argument("--note", default="")
    if c == "scene": s.add_argument("scene"); s.add_argument("--job", required=True)
sub.add_parser("allow-repeat").add_argument("hash")
a = ap.parse_args()

if a.cmd == "allow-repeat":
    if not re.fullmatch(r"[0-9a-f]{16}", a.hash): sys.exit("Неверный hash")
    f = STATE / "allow_repeat" / a.hash; f.parent.mkdir(parents=True, exist_ok=True); f.touch()
    print("Разрешён один повтор. Подтверждение перед запуском всё равно появится."); sys.exit()


def path(i):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", i): sys.exit("ID: латиница, цифры, дефис")
    return DIR / f"{i}.json"


def load(i):
    if not path(i).exists(): sys.exit(f"Нет ролика {i}")
    return json.loads(path(i).read_text(encoding="utf-8"))


def save(d):
    DIR.mkdir(parents=True, exist_ok=True); f = path(d["id"]); t = f.with_suffix(".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"); t.replace(f)


def ready(d, s):
    """Этап готов, утверждён (если нужно), а его файл на месте и не изменился."""
    r = d["stages"].get(s)
    if not r: return False, "не сделан"
    if r.get("file"):
        f = ROOT / r["file"]
        if not f.exists(): return False, f"файл пропал: {r['file']}"
        if sha(f) != r["sha256"]: return False, f"файл изменился: {r['file']}"
    if s in NEEDS_APPROVAL and not r.get("approved"): return False, "ждёт утверждения Татьяны"
    return True, "готов"


if a.cmd == "status":
    for i in [a.id] if a.id else sorted(p.stem for p in DIR.glob("*.json")):
        d = load(i); nxt = None; print(f"== {i}")
        for s in STAGES:
            ok, why = ready(d, s); print(f"  {'OK ' if ok else '-- '}{s}: {why}")
            if not ok and not nxt: nxt = s
        for n, j in d["scenes"].items(): print(f"  сцена «{n}»: {j}")
        print(f"  Продолжать с: {nxt or 'всё готово'}")
    sys.exit()

if a.cmd == "new":
    if path(a.id).exists(): sys.exit(f"{a.id} уже есть, продолжайте его: status {a.id}")
    d = {"id": a.id, "created": now(), "stages": {}, "scenes": {}}
else:
    d = load(a.id)
    if a.cmd == "done":
        for s in STAGES[:STAGES.index(a.stage)]:
            ok, why = ready(d, s)
            if not ok: sys.exit(f"Рано: этап {s} — {why}")
        if ready(d, a.stage)[0]: sys.exit(f"{a.stage} уже готов. Переделать: reopen {a.id} {a.stage}")
        r = {"time": now(), "note": a.note}
        if a.file:
            f = Path(a.file).resolve()
            if not f.is_relative_to(ROOT): sys.exit("Файл должен лежать в репозитории, иначе он пропадёт с контейнером")
            r |= {"file": str(f.relative_to(ROOT)), "sha256": sha(f)}
        d["stages"][a.stage] = r
    elif a.cmd == "approve":
        if a.stage not in d["stages"]: sys.exit("Этап ещё не сделан")
        d["stages"][a.stage]["approved"] = now()
    elif a.cmd == "reopen":
        for s in STAGES[STAGES.index(a.stage):]: d["stages"].pop(s, None)
    elif a.cmd == "scene":
        d["scenes"][a.scene] = a.job
save(d); print("OK")
