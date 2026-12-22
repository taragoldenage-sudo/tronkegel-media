"""Проверка готового ролика по самому файлу. Код выхода 1, если есть ошибки.

  python3 tools/reels/qc.py ролик.mp4 [ещё.mp4 ...] [--aspect 9:16|16:9|any] [--sheet DIR]
Проверяет целостность, формат, звук, длину дорожек, громкость, чёрные и застывшие кадры.
--sheet сохраняет лист кадров: лица, одежду, губы и надписи проверять по нему глазами.
"""
import argparse, json, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("files", nargs="+"); ap.add_argument("--aspect", default="9:16"); ap.add_argument("--sheet")
a = ap.parse_args()
run = lambda c: subprocess.run(c, capture_output=True, text=True)


def check(f):
    err, warn = [], []
    p = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", f])
    streams = json.loads(p.stdout or "{}").get("streams", [])
    v = next((s for s in streams if s["codec_type"] == "video"), None)
    au = next((s for s in streams if s["codec_type"] == "audio"), None)
    if not v: return f, ["файл не читается или нет видео"], [], ""
    w, h, vd = v["width"], v["height"], float(v.get("duration") or 0)
    if a.aspect != "any":
        x, y = map(int, a.aspect.split(":"))
        if abs(w / h - x / y) > 0.02: err.append(f"формат {w}x{h}, нужен {a.aspect}")
    if min(w, h) < 1080: warn.append(f"разрешение {w}x{h} ниже 1080")
    if v["codec_name"] != "h264" or "420p" not in v.get("pix_fmt", ""): err.append(f"кодек {v['codec_name']}/{v.get('pix_fmt')}")
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-threads", "2", "-i", f, "-map", "0:v:0", "-vf", "scale=270:-2,blackdetect=d=0.4:pix_th=0.05,freezedetect=n=0.001:d=2"]
    if au: cmd += ["-map", "0:a:0", "-af", "ebur128=peak=true,silencedetect=n=-50dB:d=2.5"]
    log = run(cmd + ["-f", "null", "-"]).stderr
    if re.search(r"Error while decoding|Invalid data|corrupt|error while decoding", log): err.append("повреждённые кадры")
    for m in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log): warn.append(f"чёрный экран {m[0]}–{m[1]} с")
    for m in re.findall(r"freeze_start: ([\d.]+)", log): warn.append(f"застывший кадр с {float(m):.1f} с")
    info = f"{w}x{h}, {vd:.1f} с"
    if not au: err.append("нет аудиодорожки")
    else:
        ad = float(au.get("duration") or 0)
        if abs(vd - ad) > 0.5: err.append(f"звук {ad:.1f} с, видео {vd:.1f} с")
        s = log[log.rfind("Summary:"):]
        lufs, peak = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", s), re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", s)
        if lufs and peak:
            l, k = float(lufs[1]), float(peak[1]); info += f", {l:.1f} LUFS, пик {k:.1f}"
            if l < -40: err.append(f"почти тишина: {l:.1f} LUFS")
            elif not -19 <= l <= -11: warn.append(f"громкость {l:.1f} LUFS, норма около −16…−14")
            if k > 0: warn.append(f"перегруз звука, пик {k:+.1f} dB")
        else: err.append("не удалось измерить громкость")
        for m in re.findall(r"silence_start: (-?[\d.]+)", log): warn.append(f"тишина с {float(m):.1f} с")
    if a.sheet:
        Path(a.sheet).mkdir(parents=True, exist_ok=True)
        run(["ffmpeg", "-y", "-v", "error", "-i", f, "-vf", f"fps=12/{max(vd, 1)},scale=360:-2,tile=4x3", "-frames:v", "1", str(Path(a.sheet) / (Path(f).stem + ".jpg"))])
    return f, err, warn, info


bad = 0
with ThreadPoolExecutor(2) as ex:
    for f, err, warn, info in ex.map(check, a.files):
        bad += bool(err); print(f"{'ОШИБКА' if err else 'ВНИМАНИЕ' if warn else 'OK'} {f} [{info}]")
        for e in err: print("   ✗", e)
        for x in warn: print("   !", x)
print(f"Проверено: {len(a.files)}, с ошибками: {bad}. Лица, губы и речь проверяются отдельно.")
sys.exit(bool(bad))
