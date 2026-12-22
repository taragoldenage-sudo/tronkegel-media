"""Проверка защиты кредитов на поддельных вызовах. К Higgsfield не обращается, кредиты не тратит."""
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARD = str(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / ".claude/hooks/credit_guard.py")
sys.stdout.reconfigure(encoding="utf-8")
tmp = Path(tempfile.mkdtemp())
env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT), "REELS_STATE_DIR": str(tmp / "s"), "REELS_LEDGER": str(tmp / "l.jsonl")}
J1, J2, MEDIA = ("%s1111111-1111-4111-8111-111111111111" % c for c in "abc")
bad = 0


def call(event, tool="", inp=None, raw=None, **kw):
    body = raw or json.dumps({"hook_event_name": event, "tool_name": f"mcp__Higgsfield__{tool}", "tool_input": inp or {}, **kw})
    r = subprocess.run([sys.executable, GUARD], input=body, capture_output=True, text=True, encoding="utf-8", env=env)
    if r.returncode: return "deny" if r.returncode == 2 else f"exit{r.returncode}", r.stderr
    o = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None
    return (o["permissionDecision"], o["permissionDecisionReason"]) if o else ("pass", "")


def t(name, want, got, has=""):
    global bad
    ok = got[0] == want and has in got[1]; bad += not ok
    print("OK    " if ok else "ОШИБКА", name, "" if ok else got)


pre = lambda tool, inp=None: call("PreToolUse", tool, inp)
P = {"model": "muse_video_2_0", "prompt": "тест", "duration": 8, "medias": [{"role": "image", "value": MEDIA}]}
est = lambda p, c=8: call("PostToolUse", "estimate_video_cost", {"params": p}, tool_response={"cost": {"credits": c, "credits_exact": c}})
say = lambda s: call("UserPromptSubmit", prompt=s)

for x in ("balance", "estimate_video_cost", "show_generations", "media_upload", "jobs_wait", "get_presets"): t(f"бесплатно: {x}", "pass", pre(x))
for x in ("upscale_video", "gpu_rent", "execute_preset", "canvas_run", "generate_3d", "season_pass", "show_characters", "новый_инструмент"): t(f"спросить: {x}", "ask", pre(x))
t("нет оценки цены", "deny", pre("generate_video", {"params": P}), "Нет оценки")
est(P)
t("есть оценка", "ask", pre("generate_video", {"params": P}), "8 кр.")
t("params строкой", "ask", pre("generate_video", {"params": json.dumps(P)}), "8 кр.")
t("другая длительность = нужна новая оценка", "deny", pre("generate_video", {"params": {**P, "duration": 9}}))
t("ref скрывает параметры", "deny", pre("generate_video", {"params": {"ref": "quote:x"}}))
t("params отсутствует", "deny", pre("generate_video", {}))
t("модель auto", "deny", pre("generate_video", {"params": {**P, "model": "auto"}}), "muse_video_2_0")
t("модель не указана", "deny", pre("generate_video", {"params": {"prompt": "x"}}))
t("Sync Lipsync", "deny", pre("generate_video", {"params": {"model": "sync_so"}}), "запрещена")
S = {"model": "seedance_2_6", "prompt": "пейзаж"}; est(S, 70)
t("Seedance без речи: спросить", "ask", pre("generate_video", {"params": S}), "ВНИМАНИЕ")
t("Seedance с голосом", "deny", pre("generate_video", {"params": {**S, "medias": [{"role": "audio_references", "value": "x"}]}}))
Q = {**P, "prompt": "вторая"}; est(Q, 10); batch = lambda *p: {"requests": [{"index": i, "params": x} for i, x in enumerate(p)]}
t("пакет: сумма", "ask", pre("generate_video_batch", batch(P, Q)), "всего 18 кр.")
t("пакет: дубль внутри", "deny", pre("generate_video_batch", batch(P, P)), "одинаковые")
t("пакет: ref внутри", "deny", pre("generate_video_batch", batch(P, {"ref": "quote:x"})))
call("PostToolUse", "generate_video", {"params": P}, tool_response={"results": [{"id": J1}]})
t("повтор выполненного", "deny", pre("generate_video", {"params": P}), J1)
h = json.loads((tmp / "l.jsonl").read_text(encoding="utf-8").splitlines()[0])["hash"]
subprocess.run([sys.executable, GUARD, "allow-repeat", h], env=env, capture_output=True)
t("разрешённый повтор: спросить", "ask", pre("generate_video", {"params": P}), "ПОВТОР")
call("PostToolUse", "generate_video", {"params": P}, tool_response={"results": [{"id": J2}]})
t("разрешение одноразовое", "deny", pre("generate_video", {"params": P}))
call("PostToolUseFailure", "generate_video", {"params": Q}, error=f"timeout {MEDIA}")
t("после сбоя: спросить с предупреждением", "ask", pre("generate_video", {"params": Q}), "итог неизвестен")
say("Стоп!"); t("после «стоп» платное", "deny", pre("generate_video", {"params": Q}), "стоп"); t("после «стоп» незнакомое", "deny", pre("upscale_video"))
t("после «стоп» бесплатное", "pass", pre("balance"))
say("а что там с роликом"); t("«стоп» держится", "deny", pre("upscale_video"))
say("Продолжай"); t("после «продолжай»", "ask", pre("upscale_video"))
say("стопроцентно подходит"); t("«стопроцентно» не стоп", "ask", pre("upscale_video"))
t("битый ввод = запрет", "deny", call("", raw="{не json"))
(tmp / "l.jsonl").write_text("{битая строка\n", encoding="utf-8"); t("битый журнал = запрет", "deny", pre("generate_video", {"params": Q}))
print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" if not bad else f"ОШИБОК: {bad}"); sys.exit(bool(bad))
