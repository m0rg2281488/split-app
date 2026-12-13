"""Small Split launcher.

The launcher is tiny. On first run it downloads the full GPU build once,
then starts it. Later runs start the saved build immediately.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.request

API = "https://api.github.com/repos/piptiktrofim5-dot/split-app/releases/latest"
APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Split")
APP_EXE = os.path.join(APP_DIR, "Split-GPU.exe")
TITLE = "Сплит"


def launch_app():
    subprocess.Popen([APP_EXE], cwd=os.path.dirname(APP_EXE), close_fds=True)
    sys.exit(0)


def find_asset():
    req = urllib.request.Request(API, headers={"User-Agent": "Split-Launcher/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower() == "split.exe":
            return asset
    raise RuntimeError("В обновлении нет файла Split.exe")


def download(asset, progress):
    os.makedirs(APP_DIR, exist_ok=True)
    total = int(asset.get("size") or 0)
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".exe", dir=APP_DIR)
    tmp.close()
    got = 0
    req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "Split-Launcher/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp.name, "wb") as out:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if total:
                    progress(min(0.99, got / total))
        if got < 20 * 1024 * 1024:
            raise RuntimeError("Скачался слишком маленький файл")
        os.replace(tmp.name, APP_EXE)
    except Exception:
        try:
            os.remove(tmp.name)
        except OSError:
            pass
        raise


class Window:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(TITLE)
        self.root.geometry("420x170")
        self.root.resizable(False, False)
        self.root.configure(bg="#121212")
        self.status = tk.StringVar(value="Скачиваю программу…")
        tk.Label(self.root, text=TITLE, fg="#ffffff", bg="#121212",
                 font=("Segoe UI", 20, "bold")).pack(pady=(18, 4))
        tk.Label(self.root, textvariable=self.status, fg="#bdbdbd", bg="#121212",
                 font=("Segoe UI", 10)).pack()
        self.bar = ttk.Progressbar(self.root, length=340, mode="determinate", maximum=100)
        self.bar.pack(pady=16)
        self.retry = tk.Button(self.root, text="Повторить", command=self.start,
                               bg="#2b2b2b", fg="#ffffff", activebackground="#3a3a3a",
                               activeforeground="#ffffff", relief="flat", padx=18, pady=6)
        self.busy = False
        self.root.after(100, self.start)

    def start(self):
        if self.busy:
            return
        self.busy = True
        self.retry.pack_forget()
        self.status.set("Скачиваю программу…")
        self.bar["value"] = 0
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            asset = find_asset()
            download(asset, self.set_progress)
            self.root.after(0, launch_app)
        except Exception as exc:
            self.root.after(0, lambda: self.fail(str(exc)))

    def set_progress(self, value):
        self.root.after(0, lambda: self.bar.configure(value=value * 100))

    def fail(self, text):
        self.busy = False
        self.status.set("Не удалось скачать программу")
        self.retry.pack(pady=4)
        messagebox.showerror(TITLE, "Ошибка загрузки:\n" + text)

    def run(self):
        self.root.mainloop()


def main():
    if os.path.isfile(APP_EXE):
        launch_app()
    Window().run()


if __name__ == "__main__":
    main()
