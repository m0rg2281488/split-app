"""Split — local server for vocal / instrumental separation.

Serves index.html and runs Demucs (a neural network) on uploaded songs.
Stdlib only; Demucs is started as a sub process.
"""

import atexit
import json
import multiprocessing
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = None


try:
    import bsdiff4
    HAS_BSDIFF = True
except Exception:
    HAS_BSDIFF = False


# format -> (extension, content type, ffmpeg args)
AUDIO_FORMATS = {
    "wav16": ("wav", "audio/wav", []),
    "wav24": ("wav", "audio/wav", ["-c:a", "pcm_s24le"]),
    "mp4": ("mp4", "audio/mp4", ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]),
    "mp3": ("mp3", "audio/mpeg", ["-c:a", "libmp3lame", "-b:a", "192k"]),
    "flac": ("flac", "audio/flac", ["-c:a", "flac", "-compression_level", "5"]),
    "ogg": ("ogg", "audio/ogg", ["-c:a", "libvorbis", "-q:a", "6"]),
}


# the four stems Demucs can make, in the order the site shows them
STEMS = ["vocals", "drums", "bass", "other"]
STEM_TITLES = {
    "vocals": "вокал",
    "drums": "барабаны",
    "bass": "бас",
    "other": "остальное",
}


def friendly_error(text):
    """Turn a technical error into one short sentence in Russian."""
    low = (text or "").lower()
    if "out of memory" in low or "cuda oom" in low:
        return "Не хватило памяти видеокарты. Закрой другие программы и попробуй снова."
    if "no space" in low or "errno 28" in low or "disk full" in low:
        return "На диске мало места. Освободи место и попробуй снова."
    if ("cuda" in low or "cuda capabilities" in low) and (
            "not available" in low or "no kernel image" in low or "driver" in low
            or "capabilities" in low):
        return "Видеокарта не подходит для этой версии программы. Обнови драйвер NVIDIA и попробуй снова."
    if "permission" in low:
        return "Нет доступа к файлу. Закрой программу, которая его использует."
    if "urlopen" in low or "connection" in low or "timed out" in low or "ssl" in low:
        return "Нет связи с интернетом. Проверь соединение и попробуй снова."
    if "invalid data" in low or "decode" in low or "ffmpeg" in low or "unknown format" in low:
        return "Файл не читается. Попробуй другой файл или формат MP3, WAV, M4A, OGG, FLAC."
    return ""


def error_text(prefix, detail):
    """Short Russian reason, with the raw text only when it says nothing."""
    nice = friendly_error(detail)
    if nice:
        return nice
    return prefix + (detail or "неизвестная ошибка")[:200]


def available_formats():
    if not FFMPEG:
        return ["wav16"]
    return ["wav16", "wav24", "mp4", "mp3", "flac", "ogg"]


ALLOWED_FX = {"reverb", "echo", "bass", "treble", "speed"}


def fx_filters(fx):
    """Turn a list of effect names into an ffmpeg -af chain."""
    out = []
    if "bass" in fx:
        out.append("bass=g=8")
    if "treble" in fx:
        out.append("treble=g=6")
    if "echo" in fx:
        out.append("aecho=0.8:0.88:350:0.4")
    if "reverb" in fx:
        out.append("aecho=0.8:0.88:40:0.4")
    if "speed" in fx:
        out.append("atempo=1.25")
    return out


def get_converted(job, part, fmt, fx=""):
    """Convert one stem to the requested format once, then reuse it."""
    fx = ",".join(sorted(set(x for x in (fx or "").split(",") if x in ALLOWED_FX)))
    key = part + ":" + fmt + ":" + (fx or "none")
    cache = job.setdefault("converted", {})
    if key in cache and os.path.isfile(cache[key]):
        return cache[key]
    src = (job.get("stems") or {}).get(part)
    if not src:
        raise RuntimeError("нет такой дорожки")
    ext, _ctype, args = AUDIO_FORMATS[fmt]
    filters = fx_filters(fx.split(",") if fx else [])
    if fmt == "wav16" and not filters:
        out = src
    else:
        slug = (fx or "none").replace(",", "-")
        out = os.path.splitext(src)[0] + "-" + fmt + "-" + slug + "." + ext
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", src]
        if filters:
            cmd += ["-af", ",".join(filters)]
        cmd += args + [out]
        res = subprocess.run(cmd, capture_output=True, timeout=600)
        if res.returncode != 0 or not os.path.isfile(out):
            msg = res.stderr.decode("utf-8", "ignore").strip()[-200:]
            raise RuntimeError("ffmpeg: " + (msg or "ошибка %d" % res.returncode))
    cache[key] = out
    return out

def app_root():
    """Folder with index.html: bundle folder inside the exe, else the script folder."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


ROOT = app_root()
FROZEN = bool(getattr(sys, "frozen", False))
PORT = 8765
if "--port" in sys.argv:
    try:
        PORT = int(sys.argv[sys.argv.index("--port") + 1])
    except (IndexError, ValueError):
        pass
MAX_UPLOAD = 1600 * 1024 * 1024  # 1,6 GB: about 40 minutes of WAV

# --- auto update ---------------------------------------------------------
VERSION = "1.4.2.5"
# set by the small Сплит.exe wrapper when it starts this cached copy:
# the update must replace the wrapper, not this file
LAUNCHER = os.environ.get("SPLIT_LAUNCHER", "")
UPDATE_OWNER = "piptiktrofim5-dot"
UPDATE_REPO = "split-app"
UPDATE_LOCK = threading.Lock()
PREPARE_EVENT = threading.Event()
PREPARE_EVENT.set()
UPDATE = {
    "checked_at": 0.0,
    "latest": "",
    "url": "",
    "size": 0,
    "mode": "full",        # full | patch
    "patch_url": "",
    "patch_size": 0,
    "full_url": "",
    "full_size": 0,
    "error": "",
    "phase": "idle",       # idle | downloading | ready | failed
    "download": 0.0,
    "message": "",
    "prepared_exe": "",
    "prepared_version": "",
    "preparing": False,
    "prepare_download": 0.0,
    "prepare_message": "",
    "prepare_error": "",
    "prepared": False,
}

JOBS = {}
JOBS_LOCK = threading.Lock()
JOB_QUEUE = queue.Queue()
WORK_DIRS = []


def make_work_dir():
    d = tempfile.mkdtemp(prefix="split-")
    WORK_DIRS.append(d)
    return d


def cleanup():
    """Stop running Demucs children, then delete the temp folders."""
    with JOBS_LOCK:
        procs = [job.get("proc") for job in JOBS.values()]
    for proc in procs:
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                pass
    for d in WORK_DIRS:
        shutil.rmtree(d, ignore_errors=True)


atexit.register(cleanup)


def find_stems(out_dir):
    """Return {stem name: wav path} for the stems demucs wrote."""
    found = {}
    for base, _dirs, files in os.walk(out_dir):
        for f in files:
            name = os.path.splitext(f)[0]
            if f.lower().endswith(".wav") and name in STEMS and name not in found:
                found[name] = os.path.join(base, f)
    return found


PCT = re.compile(r"(\d{1,3})%")

# words PyTorch prints when the video card is too old for this build
CUDA_BAD = re.compile(
    r"no kernel image|cuda capabilities|not compatible with the current pytorch|"
    r"cuda driver|no nvidia driver|torch not compiled with cuda|cuda is not available",
    re.I,
)


def cuda_unsupported(text):
    """True when the video card cannot run this build of PyTorch."""
    return bool(CUDA_BAD.search(text or ""))


def worker():
    while True:
        job_id = JOB_QUEUE.get()
        job = JOBS.get(job_id)
        if job is None:
            continue
        try:
            run_demucs(job_id)
        except Exception as exc:  # keep the worker alive
            with JOBS_LOCK:
                job["state"] = "error"
                job["message"] = error_text("Сбой нейросети: ", str(exc))
        finally:
            JOB_QUEUE.task_done()


def run_demucs(job_id):
    job = JOBS[job_id]
    src = job["src"]
    out_dir = job["out"]
    with JOBS_LOCK:
        job["state"] = "working"
        job["progress"] = 0.02
        job["message"] = "Нейросеть загружается…"
        job["started"] = time.time()

    model = job.get("model") or "htdemucs"
    quality = job.get("quality") or "fast"
    label = "точная модель" if model == "htdemucs_ft" else "быстрая модель"

    # no -d: Demucs itself picks the video card (cuda) when it is there,
    # otherwise the processor. The server never loads torch, so it starts fast.
    # If the video card is too old for this PyTorch build, run again on the CPU.
    base_args = [
        "-n", model,
        "-j", "1",
        "-o", out_dir,
    ]
    if quality == "max":
        # two shifted passes, more overlap between chunks and float math
        base_args += ["--shifts", "2", "--overlap", "0.5", "--float32"]
    total_models = 4 if model == "htdemucs_ft" else 1
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    returncode = 0
    tail = []

    for device in ("", "cpu"):
        if device == "cpu":
            # old video card: start over on the processor instead of failing
            with JOBS_LOCK:
                if job.get("cancel"):
                    break
                job["progress"] = 0.02
                job["message"] = "Видеокарта не подходит — считаю на процессоре, это дольше…"
            shutil.rmtree(out_dir, ignore_errors=True)
        demucs_args = list(base_args)
        if device:
            demucs_args += ["-d", device]
        demucs_args += [src]
        if FROZEN:
            # inside the exe there is no "-m demucs": the exe runs it with a flag
            cmd = [sys.executable, "--demucs"] + demucs_args
        else:
            cmd = [sys.executable, "-m", "demucs"] + demucs_args
        os.makedirs(out_dir, exist_ok=True)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=out_dir,
            env=env,
        )
        with JOBS_LOCK:
            job["proc"] = proc
            job["cancel"] = False

        bar_index = 0
        last_pct = -1
        tail = []
        cuda_bad = False
        buf = b""
        while True:
            chunk = proc.stdout.read(256)
            if not chunk:
                break
            buf += chunk
            text = buf.decode("utf-8", "ignore")
            pieces = re.split(r"[\r\n]+", text)
            buf = pieces.pop().encode("utf-8", "ignore")
            for line in pieces:
                line = line.strip()
                if not line:
                    continue
                tail.append(line)
                tail[:] = tail[-12:]
                if not cuda_bad and CUDA_BAD.search(line):
                    cuda_bad = True
                m = PCT.search(line)
                if m:
                    pct = min(99, int(m.group(1)))
                    # every model in the bag starts its own progress bar at 0%
                    if last_pct >= 0 and pct + 5 < last_pct:
                        bar_index = min(bar_index + 1, total_models - 1)
                    last_pct = pct
                    overall = (bar_index + pct / 100.0) / total_models
                    with JOBS_LOCK:
                        job["progress"] = max(job.get("progress", 0), min(0.96, overall))
                        job["message"] = "Отделяю дорожки: " + label
            if job.get("cancel"):
                break
        proc.wait()
        returncode = proc.returncode

        if job.get("cancel") or returncode == 0:
            break
        if device == "" and (cuda_bad or cuda_unsupported("\n".join(tail))):
            log_line("cuda too old for this build, retry on cpu")
            continue
        break

    if job.get("cancel"):
        with JOBS_LOCK:
            job["state"] = "error"
            job["message"] = "Отменено."
        return

    with JOBS_LOCK:
        job["progress"] = 0.97
        job["message"] = "Сохраняю дорожки…"

    if returncode != 0:
        lines = [ln for ln in tail if ln and "%|" not in ln]
        detail = " / ".join(lines[-3:])[-400:] if lines else "ошибка %d" % returncode
        with JOBS_LOCK:
            job["state"] = "error"
            job["message"] = error_text("Ошибка нейросети: ", detail)
        return

    stems = find_stems(out_dir)
    if "vocals" not in stems:
        with JOBS_LOCK:
            job["state"] = "error"
            job["message"] = "Нейросеть не вернула дорожки. Попробуй другой файл."
        return

    with JOBS_LOCK:
        job["stems"] = stems
        job["vocals"] = stems.get("vocals")
        job["other"] = stems.get("other") or stems.get("vocals")
        job["state"] = "done"
        job["progress"] = 1
        job["message"] = "Готово"
        job["elapsed"] = round(time.time() - job.get("started", time.time()), 1)


def _dir_size(path):
    total = 0
    for base, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return total


def clean_cache():
    """Delete old app versions and leftover temp folders. Keep this version and active jobs."""
    freed = 0
    removed = 0
    current = ""
    if FROZEN:
        current = os.path.abspath(
            os.path.join(os.path.dirname(os.path.abspath(sys.executable)), os.pardir))
    targets = []
    local = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Split")
    try:
        for name in os.listdir(local):
            full = os.path.abspath(os.path.join(local, name))
            if os.path.isdir(full) and name.lower().startswith("app-") and full != current:
                targets.append(full)
    except OSError:
        pass
    temp = tempfile.gettempdir()
    active = [os.path.abspath(d) for d in WORK_DIRS]
    prepared = UPDATE.get("prepared_exe") or ""
    prepared_dir = os.path.abspath(os.path.dirname(prepared)) if prepared else ""
    try:
        for name in os.listdir(temp):
            if not name.lower().startswith("split-"):
                continue
            full = os.path.abspath(os.path.join(temp, name))
            if not os.path.isdir(full) or full in active or full == prepared_dir:
                continue
            targets.append(full)
    except OSError:
        pass
    seen = set()
    for full in targets:
        if full in seen:
            continue
        seen.add(full)
        size = _dir_size(full)
        shutil.rmtree(full, ignore_errors=True)
        if not os.path.exists(full):
            freed += size
            removed += 1
    log_line("cache cleaned: %d folders, %d bytes" % (removed, freed))
    return freed, removed


def version_tuple(text):
    parts = re.findall(r"\d+", (text or "").lstrip("vV"))
    return tuple(int(p) for p in parts[:4]) or (0,)


def check_update(force=False):
    """Ask GitHub for the newest release; the answer is kept for 10 minutes."""
    now = time.time()
    with UPDATE_LOCK:
        if not force and now - UPDATE["checked_at"] < 600:
            return dict(UPDATE)
    info = {
        "checked_at": now, "latest": "", "url": "", "size": 0,
        "error": "", "phase": "idle", "download": 0.0, "message": "",
    }
    if not FROZEN:
        info["error"] = "обновление работает только в exe"
        with UPDATE_LOCK:
            UPDATE.update(info)
            return dict(UPDATE)
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/%s/%s/releases/latest" % (UPDATE_OWNER, UPDATE_REPO),
            headers={"User-Agent": "Split/" + VERSION, "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        info["latest"] = str(data.get("tag_name") or "").lstrip("vV")
        full_asset = None
        patch_asset = None
        for asset in data.get("assets") or []:
            name = str(asset.get("name") or "")
            lower = name.lower()
            if lower.endswith(".exe") and full_asset is None:
                full_asset = asset
            if ("patch" in lower or lower.endswith(".bspatch") or lower.endswith(".patch")) and VERSION in name and info["latest"] in name:
                if patch_asset is None or int(asset.get("size") or 0) < int(patch_asset.get("size") or 0):
                    patch_asset = asset
        latest_tuple = version_tuple(info["latest"])
        current_tuple = version_tuple(VERSION)
        if latest_tuple > current_tuple:
            if HAS_BSDIFF and patch_asset and not LAUNCHER and int(patch_asset.get("size") or 0) > 0:
                info["mode"] = "patch"
                info["patch_url"] = patch_asset.get("browser_download_url") or ""
                info["patch_size"] = int(patch_asset.get("size") or 0)
                if full_asset:
                    info["full_url"] = full_asset.get("browser_download_url") or ""
                    info["full_size"] = int(full_asset.get("size") or 0)
                info["url"] = info["patch_url"]
                info["size"] = info["patch_size"]
            elif full_asset:
                info["mode"] = "full"
                info["full_url"] = full_asset.get("browser_download_url") or ""
                info["full_size"] = int(full_asset.get("size") or 0)
                info["url"] = info["full_url"]
                info["size"] = info["full_size"]
            if FROZEN:
                start_prepare_update(info)
            else:
                info["mode"] = "full"
                info["error"] = "в последней версии нет файла exe"
        else:
            info["mode"] = "full"
            if full_asset:
                info["full_url"] = full_asset.get("browser_download_url") or ""
                info["full_size"] = int(full_asset.get("size") or 0)
    except Exception as exc:
        info["error"] = "нет связи с сервером обновлений: %s" % exc
    with UPDATE_LOCK:
        UPDATE.update(info)
        return dict(UPDATE)


def _download_file(url, dest, progress_key="download"):
    """Download one file and return its size."""
    req = urllib.request.Request(url, headers={"User-Agent": "Split/" + VERSION})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
            got += len(chunk)
            with UPDATE_LOCK:
                if total:
                    UPDATE[progress_key] = min(0.99, got / total)
    return got


def start_prepare_update(info):
    """Start a background download and patch application for a newer version."""
    latest = str(info.get("latest") or "")
    if not FROZEN or not latest:
        return
    with UPDATE_LOCK:
        if UPDATE.get("preparing"):
            return
        if UPDATE.get("prepared_version") == latest and UPDATE.get("prepared_exe") and os.path.isfile(UPDATE["prepared_exe"]):
            return
        UPDATE["preparing"] = True
        UPDATE["prepare_download"] = 0.0
        UPDATE["prepare_message"] = "Подготавливаю обновление…"
        UPDATE["prepare_error"] = ""
        UPDATE["prepared"] = False
        PREPARE_EVENT.clear()
    log_line("prepare start %s mode=%s url=%s" % (latest, info.get("mode"), info.get("url")))
    threading.Thread(target=_prepare_update, args=(info,), daemon=True, name="prepare-update").start()


def _prepare_update(info):
    """Download and apply an update in the background."""
    latest = str(info.get("latest") or "")
    mode = info.get("mode", "full")
    url = info.get("url", "")
    patch_url = info.get("patch_url", "")
    full_url = info.get("full_url", "") or url
    folder = tempfile.mkdtemp(prefix="split-prepare-")
    new_exe = os.path.join(folder, "split-prepared.exe")
    try:
        if mode == "patch":
            patch_path = os.path.join(folder, "update.bspatch")
            _download_file(patch_url, patch_path, "prepare_download")
            if os.path.getsize(patch_path) < 1:
                raise RuntimeError("файл обновления слишком маленький")
            with UPDATE_LOCK:
                UPDATE["prepare_download"] = 1.0
                UPDATE["prepare_message"] = "Применяю обновление…"
            target = LAUNCHER or os.path.abspath(sys.executable)
            with open(target, "rb") as f:
                old_data = f.read()
            with open(patch_path, "rb") as f:
                patch_data = f.read()
            new_data = bsdiff4.patch(old_data, patch_data)
            if len(new_data) < 20 * 1024 * 1024 or new_data[:2] != b"MZ":
                raise RuntimeError("файл обновления не подошёл")
            with open(new_exe, "wb") as out:
                out.write(new_data)
        else:
            _download_file(full_url, new_exe, "prepare_download")
            if os.path.getsize(new_exe) < 20 * 1024 * 1024:
                raise RuntimeError("файл обновления слишком маленький")
        with UPDATE_LOCK:
            UPDATE["prepared_exe"] = new_exe
            UPDATE["prepared_version"] = latest
            UPDATE["prepared"] = True
            UPDATE["prepare_download"] = 1.0
            UPDATE["prepare_message"] = "Обновление готово."
            UPDATE["preparing"] = False
            UPDATE["prepare_error"] = ""
        log_line("update prepared: %s (%d bytes)" % (latest, os.path.getsize(new_exe)))
    except Exception as exc:
        log_line("prepare failed: %s" % exc)
        shutil.rmtree(folder, ignore_errors=True)
        with UPDATE_LOCK:
            UPDATE["preparing"] = False
            UPDATE["prepared"] = False
            UPDATE["prepare_error"] = str(exc)
            UPDATE["prepare_message"] = "Не удалось подготовить обновление: %s" % exc
    finally:
        PREPARE_EVENT.set()


def download_update():
    """Download the new version. A small patch is preferred when it exists."""
    with UPDATE_LOCK:
        latest = UPDATE.get("latest", "")
        UPDATE["phase"] = "downloading"
        UPDATE["download"] = 0.0
        UPDATE["message"] = "Скачиваю обновление…"
    # a background prepare may still be downloading: wait for it and show its progress
    while True:
        with UPDATE_LOCK:
            prepared_exe = UPDATE.get("prepared_exe", "")
            prepared_version = UPDATE.get("prepared_version", "")
            preparing = UPDATE.get("preparing", False)
            if preparing:
                UPDATE["download"] = min(0.99, float(UPDATE.get("prepare_download") or 0.0))
        if prepared_exe and prepared_version == latest and os.path.isfile(prepared_exe):
            with UPDATE_LOCK:
                UPDATE["phase"] = "ready"
                UPDATE["download"] = 1.0
                UPDATE["message"] = "Обновление скачано. Программа перезапускается."
                UPDATE["prepared_exe"] = ""
                UPDATE["prepared"] = False
                UPDATE["prepare_message"] = "Обновление применено."
            log_line("update ready from prepare")
            start_updater(prepared_exe)
            return
        if not preparing:
            break
        time.sleep(0.3)
    with UPDATE_LOCK:
        mode = UPDATE.get("mode", "full")
        url = UPDATE["url"]
        full_url = UPDATE.get("full_url", "")
        full_size = int(UPDATE.get("full_size") or 0)
        UPDATE["phase"] = "downloading"
        UPDATE["download"] = 0.0
        UPDATE["message"] = "Скачиваю обновление…"
    log_line("update download start mode=%s url=%s" % (mode, url))
    folder = tempfile.mkdtemp(prefix="split-update-")
    new_exe = os.path.join(folder, "split-new.exe")
    try:
        if mode == "patch":
            patch_path = os.path.join(folder, "update.bspatch")
            try:
                _download_file(url, patch_path)
                if os.path.getsize(patch_path) < 1:
                    raise RuntimeError("файл обновления слишком маленький")
                with UPDATE_LOCK:
                    UPDATE["download"] = 1.0
                    UPDATE["message"] = "Применяю обновление…"
                target = LAUNCHER or os.path.abspath(sys.executable)
                with open(target, "rb") as f:
                    old_data = f.read()
                with open(patch_path, "rb") as f:
                    patch_data = f.read()
                new_data = bsdiff4.patch(old_data, patch_data)
                if len(new_data) < 20 * 1024 * 1024 or new_data[:2] != b"MZ":
                    raise RuntimeError("файл обновления не подошёл")
                with open(new_exe, "wb") as out:
                    out.write(new_data)
                log_line("update patched: %d bytes" % len(new_data))
            except Exception as exc:
                log_line("patch failed, falling back to full file: %s" % exc)
                if not full_url:
                    raise
                mode = "full"
                url = full_url
                with UPDATE_LOCK:
                    UPDATE["mode"] = "full"
                    UPDATE["url"] = full_url
                    UPDATE["size"] = full_size
                    UPDATE["download"] = 0.0
                    UPDATE["message"] = "Скачиваю обновление…"
        if mode == "full":
            _download_file(url, new_exe)
            if os.path.getsize(new_exe) < 20 * 1024 * 1024:
                raise RuntimeError("файл обновления слишком маленький")
            log_line("update downloaded: %d bytes" % os.path.getsize(new_exe))
        with UPDATE_LOCK:
            UPDATE["phase"] = "ready"
            UPDATE["download"] = 1.0
            UPDATE["message"] = "Обновление скачано. Программа перезапускается."
        start_updater(new_exe)
    except Exception as exc:
        log_line("update failed: %s" % exc)
        with UPDATE_LOCK:
            UPDATE["phase"] = "failed"
            UPDATE["message"] = "Не скачалось обновление: %s" % exc


def start_updater(new_exe):
    """Wait for this exe to exit, replace it, and start the new one."""
    target = LAUNCHER or os.path.abspath(sys.executable)
    script = os.path.join(os.path.dirname(new_exe), "update.ps1")
    body = """$ErrorActionPreference = 'Continue'
$log = Join-Path $env:TEMP 'split.exe.log'
function Say($m) {
  $line = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss') + ' updater: ' + $m
  $line | Out-File -FilePath $log -Append -Encoding utf8
}
$old = '%s'
$src = '%s'
Say 'waiting for the app to close'
Start-Sleep -Seconds 2
$done = $false
for ($i = 0; $i -lt 240; $i++) {
  try {
    [System.IO.File]::Copy($src, $old, $true)
    $done = $true
    break
  } catch {
    Start-Sleep -Milliseconds 500
  }
}
if ($done) { Say 'file replaced' } else { Say 'could not replace the file' }
Remove-Item -LiteralPath $src -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
for ($k = 1; $k -le 4; $k++) {
  try {
    & explorer.exe $old
  } catch {
    Say ('launch error: ' + $_.Exception.Message)
  }
  Start-Sleep -Seconds 6
  $p = $null
  try { $p = Get-Process | Where-Object { $_.Path -eq $old } } catch { $p = $null }
  if ($p) {
    Say ('app started on try ' + $k)
    break
  }
  Say ('try ' + $k + ' did not stay')
  Start-Sleep -Seconds 3
}
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
""" % (target.replace("'", "''"), new_exe.replace("'", "''"))
    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(body)
    # the helper needs its own console, otherwise the new exe cannot start
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-File", script],
        creationflags=flags,
        close_fds=True,
    )
    log_line("updater started, target=%s" % target)
    threading.Timer(1.5, shutdown_for_update).start()


def shutdown_for_update():
    try:
        cleanup()
    finally:
        os._exit(0)


class Handler(BaseHTTPRequestHandler):
    server_version = "Split/" + VERSION

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype):
        try:
            size = os.path.getsize(path)
            f = open(path, "rb")
        except OSError:
            self._json({"error": "not found"}, 404)
            return
        with f:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 18)
            except OSError:
                pass

    def _send_file(self, path, ctype, filename):
        try:
            size = os.path.getsize(path)
            f = open(path, "rb")
        except OSError:
            self._json({"error": "not found"}, 404)
            return
        ext = os.path.splitext(filename)[1] or ".wav"
        fallback = "track" + ext
        quoted = urllib.parse.quote(filename)
        with f:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Disposition",
                "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (fallback, quoted),
            )
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 18)
            except OSError:
                pass

    def do_GET(self):
        path = self.path.split("?")[0]
        query = {}
        if "?" in self.path:
            for part in self.path.split("?", 1)[1].split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    query[k] = v

        if path in ("/", "/index.html"):
            self._file(os.path.join(ROOT, "index.html"), "text/html; charset=utf-8")
            return

        if path == "/api/health":
            self._json({
                "ok": True,
                "engine": "htdemucs",
                "pid": os.getpid(),
                "version": VERSION,
                "frozen": FROZEN,
                "formats": available_formats(),
                "stems": STEMS,
                "max_upload": MAX_UPLOAD,
            })
            return

        if path == "/api/update":
            force = query.get("force") == "1"
            state = check_update(force)
            self._json({
                "version": VERSION,
                "frozen": FROZEN,
                "latest": state["latest"],
                "available": version_tuple(state["latest"]) > version_tuple(VERSION),
                "phase": state["phase"],
                "download": round(state["download"], 3),
                "message": state["message"],
                "error": state["error"],
                "preparing": bool(state.get("preparing")),
                "prepare_download": round(float(state.get("prepare_download") or 0.0), 3),
                "prepare_message": state.get("prepare_message") or "",
                "prepare_error": state.get("prepare_error") or "",
                "prepared": bool(state.get("prepared")),
            })
            return

        if path == "/api/cancel":
            job = JOBS.get(query.get("id", ""))
            if not job:
                self._json({"error": "no job"}, 404)
                return
            job["cancel"] = True
            proc = job.get("proc")
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            self._json({"ok": True})
            return

        if path == "/api/status":
            job = JOBS.get(query.get("id", ""))
            if not job:
                self._json({"error": "no job"}, 404)
                return
            self._json({
                "state": job["state"],
                "progress": round(job.get("progress", 0), 3),
                "message": job.get("message", ""),
                "elapsed": job.get("elapsed"),
                "model": job.get("model"),
                "stems": sorted((job.get("stems") or {}).keys(), key=STEMS.index),
            })
            return

        base = os.path.basename(path)
        if base and path == "/" + base and base not in ("server.py", "index.html"):
            full = os.path.join(ROOT, base)
            if os.path.isfile(full):
                ext = os.path.splitext(base)[1].lower()
                ctype = {
                    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
                    ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
                    ".css": "text/css", ".js": "application/javascript",
                }.get(ext, "application/octet-stream")
                self._file(full, ctype)
                return

        if path == "/api/download":
            job = JOBS.get(query.get("id", ""))
            part = query.get("part", "vocals")
            fmt = query.get("format", "wav16")
            fx = query.get("fx", "")
            if not job or job.get("state") != "done":
                self._json({"error": "not ready"}, 404)
                return
            if fmt not in AUDIO_FORMATS or (fmt != "wav16" and not FFMPEG):
                self._json({"error": "bad format"}, 400)
                return
            if part not in (job.get("stems") or {}):
                self._json({"error": "bad part"}, 404)
                return
            try:
                file_path = get_converted(job, part, fmt, fx)
            except Exception as exc:
                self._json({"error": str(exc)}, 500)
                return
            label = STEM_TITLES.get(part, part)
            base = os.path.splitext(job.get("name") or "song.wav")[0]
            filename = "%s — %s.%s" % (base, label, AUDIO_FORMATS[fmt][0])
            self._send_file(file_path, AUDIO_FORMATS[fmt][1], filename)
            return

        if path == "/api/stem":
            job = JOBS.get(query.get("id", ""))
            part = query.get("part", "vocals")
            if not job or job.get("state") != "done":
                self._json({"error": "not ready"}, 404)
                return
            path_stem = (job.get("stems") or {}).get(part)
            if not path_stem or not os.path.isfile(path_stem):
                self._json({"error": "not found"}, 404)
                return
            self._file(path_stem, "audio/wav")
            return

        self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]

        if path == "/api/update":
            if not FROZEN:
                self._json({"error": "обновление работает только в exe"}, 400)
                return
            info = check_update()
            if version_tuple(info["latest"]) <= version_tuple(VERSION) or not info["url"]:
                self._json({"error": info["error"] or "новая версия не найдена"}, 400)
                return
            with UPDATE_LOCK:
                busy = UPDATE["phase"] == "downloading"
                UPDATE["url"] = info["url"] or UPDATE["url"]
            if not busy:
                threading.Thread(target=download_update, daemon=True).start()
            self._json({"ok": True})
            return

        if path == "/api/cleanup":
            freed, removed = clean_cache()
            self._json({"ok": True, "freed": freed, "removed": removed})
            return

        if path == "/api/convert":
            query = {}
            if "?" in self.path:
                for part in self.path.split("?", 1)[1].split("&"):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        query[k] = v
            fmt = query.get("format", "wav16")
            if fmt not in AUDIO_FORMATS or (fmt != "wav16" and not FFMPEG):
                self._json({"error": "bad format"}, 400)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0:
                self._json({"error": "empty"}, 400)
                return
            if length > MAX_UPLOAD + 200 * 1024 * 1024:
                self._json({"error": "too big"}, 413)
                return
            ext, ctype, args = AUDIO_FORMATS[fmt]
            tmpdir = tempfile.mkdtemp(prefix="split-mix-")
            src = os.path.join(tmpdir, "mix.wav")
            out = os.path.join(tmpdir, "mix-out." + ext)
            try:
                remaining = length
                with open(src, "wb") as f:
                    while remaining > 0:
                        chunk = self.rfile.read(min(65536, remaining))
                        if not chunk:
                            break
                        f.write(chunk)
                        remaining -= len(chunk)
                if not args:
                    shutil.copyfile(src, out)
                else:
                    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", src] + args + [out]
                    res = subprocess.run(cmd, capture_output=True, timeout=1200)
                    if res.returncode != 0 or not os.path.isfile(out):
                        msg = res.stderr.decode("utf-8", "ignore").strip()[-200:]
                        self._json({"error": "ffmpeg: " + (msg or "ошибка")}, 500)
                        return
                name = urllib.parse.unquote(self.headers.get("X-Name", "")) or ("result." + ext)
                name = os.path.basename(name)
                if not name.lower().endswith("." + ext):
                    name = os.path.splitext(name)[0] + "." + ext
                self._send_file(out, ctype, name)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
            return

        if path != "/api/separate":
            self._json({"error": "not found"}, 404)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            self._json({"error": "Файл пустой. Выбери другой файл."}, 400)
            return
        if length > MAX_UPLOAD:
            self._json({
                "error": "Файл больше 1,6 ГБ. Это очень долгая запись. Раздели её на части."
            }, 413)
            return

        name = self.headers.get("X-Filename", "song")
        ext = os.path.splitext(name)[1].lower()
        if ext not in (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".wma", ".aiff", ".aif"):
            ext = ".mp3"

        job_id = uuid.uuid4().hex[:12]
        work = make_work_dir()
        src = os.path.join(work, "input" + ext)
        remaining = length
        with open(src, "wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)

        quality = self.headers.get("X-Quality", "fast")
        if quality in ("best", "max"):
            model = "htdemucs_ft"
        else:
            model = "htdemucs"

        with JOBS_LOCK:
            JOBS[job_id] = {
                "state": "queued",
                "progress": 0.0,
                "message": "В очереди",
                "src": src,
                "out": os.path.join(work, "out"),
                "name": os.path.basename(name),
                "model": model,
                "quality": quality,
            }
        JOB_QUEUE.put(job_id)
        self._json({"id": job_id, "queued": JOB_QUEUE.qsize()})


class Server(ThreadingHTTPServer):
    # on Windows SO_REUSEADDR lets a second copy silently share the port
    allow_reuse_address = False


def run_demucs_cli():
    import torch
    torch.backends.cudnn.enabled = False
    from demucs.separate import main as demucs_main

    sys.argv = ["demucs"] + sys.argv[2:]
    demucs_main()


DEBUG_LOG = os.path.join(tempfile.gettempdir(), "split.exe.log")


def log_line(msg):
    """Write a line to a log file in %TEMP%, so a silent error is never lost."""
    try:
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def open_browser(url):
    """Open the page in the default browser, and always print the link."""
    print("Открываю сайт: %s" % url, flush=True)
    print("Если браузер не открылся, вставь эту ссылку в адресную строку.", flush=True)
    log_line("open_browser " + url)
    if os.name == "nt":
        try:
            os.startfile(url)  # the most reliable way on Windows
            log_line("startfile ok")
            return
        except OSError as exc:
            log_line("startfile failed: %s" % exc)
    try:
        if webbrowser.open(url):
            log_line("webbrowser ok")
            return
        log_line("webbrowser returned False")
    except Exception as exc:
        log_line("webbrowser failed: %s" % exc)
    try:
        subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)
        log_line("cmd start sent")
    except Exception as exc:
        log_line("cmd start failed: %s" % exc)


def main():
    if "--demucs" in sys.argv:
        run_demucs_cli()
        return

    open_page = "--open" in sys.argv or (FROZEN and len(sys.argv) == 1)
    log_line("start argv=%r frozen=%s open_page=%s" % (sys.argv, FROZEN, open_page))

    threading.Thread(target=worker, daemon=True).start()

    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        print("Сплит уже запущен. Открываю сайт...")
        open_browser("http://127.0.0.1:%d/" % PORT)
        return
    url = "http://127.0.0.1:%d/" % PORT
    print("Сплит запущен: %s" % url)
    print("Это окно закрывать нельзя, пока работаешь с сайтом.")
    print("Чтобы остановить сайт, закрой это окно.")
    if open_page:
        threading.Timer(1.5, lambda: open_browser(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
