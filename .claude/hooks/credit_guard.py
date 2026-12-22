"""Защита кредитов: проверяет каждый вызов Higgsfield/Buzzy до запуска.

Бесплатное из списка FREE проходит. Всё остальное, включая незнакомые инструменты, требует «да» человека.
Блокируется: модель не названа или спрятана в ссылке, запрещённая модель, нет оценки цены,
повтор уже выполненной генерации, любой платный запуск после «стоп».
"""
import hashlib, json, os, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(os.environ.get("REELS_STATE_DIR") or ROOT / ".claude/state")
LEDGER = Path(os.environ.get("REELS_LEDGER") or ROOT / ("reels" if (ROOT / "reels").is_dir() else "logs") / "ledger.jsonl")
STOP = STATE / "STOP"
ESTIMATE_TTL = 24 * 3600

FREE = re.compile(
    r"^(get_\w+|list_\w+|search_\w+|estimate_\w+_cost|balance|transactions|jobs_wait|job_display|models_explore"
    r"|show_(generations|generation_by_ids|generation_comments|medias|reference_elements|result|usage_limits|plans_and_credits"
    r"|project_review_statuses|marketing_studio_generations)"
    r"|media_(upload|confirm|import_url|upload_widget)|sandbox_exec|animation_actions|find_assets_by_id"
    r"|workspace_(usage|credits)|elements_(get|search)|canvas_read"
    r"|ads_studio_(quote|get_\w+|list_\w+|cancel_run)|ai_influencer_(get_\w+|list_\w+|prepare)"
    r"|editing_room_(get|list)_\w+|scene_builder_3d_(get|list|search)_\w+"
    r"|gpu_(my|explore|list_\w+|job_status|job_quote|job_cancel|rental_stop|rental_logs)"
    r"|video_analysis_(jobs|status)|create_folder|create_project)$")
PRICED = re.compile(r"^generate_(image|video|audio)(_batch)?$")
DEFAULT_VIDEO = "muse_video_2_0"  # Muse Video 2.0, решение Татьяны
BANNED = re.compile(r"^sync(_|$)", re.I)                                   # запрещена полностью
NO_TALKING = re.compile(r"seedance|^wan|_wan|kling|minimax|hailuo", re.I)  # запрещены для говорящих сцен
IGNORED = {"context", "folder_id", "run_id", "preset_session_id", "drama_ads_id", "get_cost"}


def as_dict(p):
    if isinstance(p, str):
        try: p = json.loads(p)
        except ValueError: return None
    return p if isinstance(p, dict) else None


def digest(params):
    clean = {k: v for k, v in params.items() if k not in IGNORED and v is not None}
    if clean.get("count") == 1: del clean["count"]
    return hashlib.sha256(json.dumps(clean, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def items(tool, inp):
    """Список параметров генераций; None — параметры скрыты за ссылкой или не читаются."""
    if tool.endswith("_batch"):
        reqs = inp.get("requests")
        if isinstance(reqs, str):
            try: reqs = json.loads(reqs)
            except ValueError: return None
        if not isinstance(reqs, list) or not reqs: return None
        out = [as_dict(r.get("params")) if isinstance(r, dict) else None for r in reqs]
    else:
        out = [as_dict(inp.get("params"))]
    return None if any(p is None or "ref" in p for p in out) else out


def ledger():
    last = {}
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line); last[r["hash"]] = r
    return last


def estimate(h):
    f = STATE / "estimates" / h
    if f.exists() and time.time() - f.stat().st_mtime < ESTIMATE_TTL: return float(f.read_text())


def decide(kind, why):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                             "permissionDecisionReason": why}}, ensure_ascii=False))
    sys.exit(0)


def pre(tool, inp):
    if FREE.match(tool): return
    if STOP.exists():
        decide("deny", "Действует команда «стоп»: платные операции заблокированы, пока Татьяна не напишет «продолжай».")
    if not PRICED.match(tool):
        decide("ask", f"Higgsfield: {tool}. Операция может быть платной, цена автоматически не известна. Разрешить?")
    gens = items(tool, inp)
    if gens is None:
        decide("deny", "Параметры скрыты за ссылкой (ref/quote) или не читаются. Передай модель и параметры полностью.")
    done, seen, total, lines, warn = ledger(), set(), 0.0, [], []
    for p in gens:
        model, h = str(p.get("model") or "auto"), digest(p)
        if model == "auto":
            hint = f"По умолчанию для видео: {DEFAULT_VIDEO}." if "video" in tool else "Укажи точную утверждённую модель."
            decide("deny", "Модель не названа: «auto» выбирает её сам сервис (для видео это Seedance). " + hint)
        if BANNED.search(model):
            decide("deny", f"Модель {model} запрещена. Другую модель предложи Татьяне с ценой.")
        talking = any("audio" in str(m.get("role", "")) for m in p.get("medias") or [] if isinstance(m, dict))
        if NO_TALKING.search(model):
            if talking: decide("deny", f"Модель {model} запрещена для говорящих сцен.")
            warn.append(f"{model} не для говорящих персонажей")
        if h in seen: decide("deny", "В пакете две одинаковые генерации.")
        seen.add(h)
        prev = done.get(h)
        if prev and prev["status"] == "done":
            if not (STATE / "allow_repeat" / h).exists():
                decide("deny", f"Такая генерация уже выполнена ({prev['time']}, {', '.join(prev['jobs'])}). Возьми готовый результат. "
                               f"Второй дубль только по прямой просьбе Татьяны: python \"{Path(__file__).resolve()}\" allow-repeat {h}")
            warn.append("ПОВТОР уже оплаченной генерации")
        elif prev:
            warn.append(f"такой запуск уже был {prev['time']}, итог неизвестен: сначала сверить show_generations")
        cost = estimate(h)
        if cost is None:
            decide("deny", "Нет оценки цены для этих параметров. Сначала вызови estimate_*_cost с теми же params.")
        total += cost
        lines.append(f"{model}, {p.get('duration', '?')} с, {p.get('count', 1)} шт., {cost:g} кр.: {str(p.get('prompt', ''))[:90]}")
    decide("ask", f"ПЛАТНО, всего {total:g} кр. " + " | ".join(lines[:4]) + (f" | и ещё {len(lines) - 4}" if len(lines) > 4 else "")
           + (". ВНИМАНИЕ: " + "; ".join(dict.fromkeys(warn)) if warn else ""))


def post(tool, inp, response, failed):
    text = json.dumps(response, ensure_ascii=False)
    if tool.startswith("estimate_"):
        p = as_dict(inp.get("params"))
        m = re.search(r'credits_exact\\*"\s*:\s*([\d.]+)', text) or re.search(r'credits\\*"\s*:\s*([\d.]+)', text)
        if p and m and not failed:
            f = STATE / "estimates" / digest(p); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(m.group(1))
        return
    if not PRICED.match(tool): return
    uuid = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    sent = set(re.findall(uuid, json.dumps(inp)))
    jobs = [j for j in dict.fromkeys(re.findall(uuid, text)) if j not in sent]
    gens = items(tool, inp) or []
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as f:
        for i, p in enumerate(gens):
            h = digest(p)
            mine = (jobs[i:i + 1] if len(jobs) == len(gens) else []) if len(gens) > 1 else jobs
            f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "hash": h, "model": p.get("model"),
                                "credits": estimate(h), "jobs": mine, "status": "done" if mine and not failed else "unknown"},
                               ensure_ascii=False) + "\n")
            (STATE / "allow_repeat" / h).unlink(missing_ok=True)


def prompt(text):
    t = text.strip().lower()
    if re.match(r"(продолжай|продолжаем|продолжим|возобнов|continue\b)", t):
        STOP.unlink(missing_ok=True)
    elif len(t) <= 60 and re.match(r"(стоп|stop|остановись|остановите|останови|хватит|прекрати)\b", t):
        STATE.mkdir(parents=True, exist_ok=True); STOP.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


def main():
    d = json.loads(sys.stdin.buffer.read().decode("utf-8")); event = d["hook_event_name"]
    if event == "UserPromptSubmit": return prompt(d.get("prompt") or "")
    tool, inp = d["tool_name"].split("__")[-1], d.get("tool_input") or {}
    if event == "PreToolUse": pre(tool, inp)
    elif event == "PostToolUse": post(tool, inp, d.get("tool_response"), False)
    elif event == "PostToolUseFailure": post(tool, inp, d.get("error"), True)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr): stream.reconfigure(encoding="utf-8")  # Windows
    if len(sys.argv) == 3 and sys.argv[1] == "allow-repeat" and re.fullmatch(r"[0-9a-f]{16}", sys.argv[2]):
        f = STATE / "allow_repeat" / sys.argv[2]; f.parent.mkdir(parents=True, exist_ok=True); f.touch()
        print("Разрешён один повтор. Подтверждение перед запуском всё равно появится."); sys.exit()
    try: main()
    except Exception as e:  # любая поломка = запрет, а не пропуск
        print(f"Защита кредитов не сработала, вызов заблокирован: {e!r}", file=sys.stderr); sys.exit(2)
