import filecmp
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import urllib.request
import webbrowser
import zipfile
from tkinter import messagebox, scrolledtext

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
SERVER_PATH = os.path.join(BASE_DIR, "server.py")
LOG_PATH = os.path.join(BASE_DIR, "markosc.log")
ZIP_URL = "https://github.com/ideoforms/AbletonOSC/archive/refs/heads/master.zip"
TARGET = os.path.join(os.path.expanduser("~"), "Documents" if sys.platform == "win32" else "Music",
                      "Ableton", "User Library", "Remote Scripts", "AbletonOSC")

DEFAULTS = {"web_host": "0.0.0.0", "web_port": 5050, "osc_host": "127.0.0.1",
            "osc_send_port": 11000, "osc_listen_port": 11001}
BG, CARD, FIELD = "#101218", "#1a1e28", "#0c0e13"
TEXT, MUTED, GREEN, RED, BTN = "#f4f6fa", "#98a1b6", "#38d479", "#ff6b6b", "#2c3242"


def install_extra():
    """Copie MarkOSCExtra dans Live s'il manque ou s'il a changé. Retourne True si copié."""
    source = os.path.join(BASE_DIR, "MarkOSCExtra", "__init__.py")
    folder = os.path.join(os.path.dirname(TARGET), "MarkOSCExtra")
    target = os.path.join(folder, "__init__.py")
    if os.path.isfile(target) and filecmp.cmp(source, target, shallow=False):
        return False
    os.makedirs(folder, exist_ok=True)
    shutil.copyfile(source, target)
    return True


def lan_ip():
    """Adresse de cet ordinateur sur le réseau local (pour tablette / téléphone)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # aucun paquet envoyé
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class Button(tk.Label):
    """Sur macOS, tk.Button ignore les couleurs de fond : on utilise un Label."""

    def __init__(self, parent, text, command, bg=BTN, fg=TEXT):
        super().__init__(parent, text=text, bg=bg, fg=fg, padx=14, pady=8,
                         cursor="hand2", font=("Helvetica", 12, "bold"))
        self.colors = (bg, fg)
        self.command = command
        self.enabled = True
        self.bind("<Button-1>", lambda e: self.enabled and self.command())

    def enable(self, value):
        self.enabled = value
        bg, fg = self.colors if value else (BTN, MUTED)
        self.config(bg=bg, fg=fg, cursor="hand2" if value else "arrow")


class App:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.log_stamp = None
        root.title("MarkOSC")
        root.geometry("720x600")
        root.minsize(640, 500)
        root.configure(bg=BG, padx=20, pady=16)
        self.cfg = self.load_config()
        self.build()
        self.set_running(False)
        self.poll()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(300, self.auto_install_extra)

    def auto_install_extra(self):
        try:
            if install_extra():
                messagebox.showinfo(
                    "MarkOSC",
                    "MarkOSCExtra a été installé.\n\nRedémarre Live. La première fois, ajoute-le "
                    "comme deuxième Control Surface dans Link, Tempo & MIDI.")
        except OSError as exc:
            messagebox.showerror("MarkOSC", f"Installation de MarkOSCExtra impossible :\n{exc}")

    def load_config(self):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                return {**DEFAULTS, **json.load(f)}
        except (OSError, ValueError):
            return dict(DEFAULTS)

    def card(self, expand=False):
        frame = tk.Frame(self.root, bg=CARD, padx=16, pady=14)
        frame.pack(fill="both" if expand else "x", expand=expand, pady=(0, 12))
        return frame

    def label(self, parent, text="", fg=TEXT, size=11, **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=fg, font=("Helvetica", size), **kw)

    def build(self):
        server = self.card()
        self.status = self.label(server, size=16)
        self.status.pack(anchor="w")
        self.url = self.label(server, fg=MUTED)
        self.url.pack(anchor="w", pady=(2, 10))
        row = tk.Frame(server, bg=CARD)
        row.pack(fill="x")
        self.btn_start = Button(row, "▶ Démarrer", self.start, GREEN, "#07150d")
        self.btn_start.pack(side="left", padx=(0, 8))
        self.btn_stop = Button(row, "■ Arrêter", self.stop, RED, "#1d0505")
        self.btn_stop.pack(side="left")
        Button(row, "Ouvrir la page web", self.open_web).pack(side="right")
        Button(row, "QR code", self.show_qr).pack(side="right", padx=8)

        settings = self.card()
        self.entries = {}
        fields = [("Port web", "web_port"), ("Hôte Ableton", "osc_host"),
                  ("Port envoi OSC", "osc_send_port"), ("Port écoute OSC", "osc_listen_port")]
        for i, (text, key) in enumerate(fields):
            r, c = divmod(i, 2)
            self.label(settings, text, MUTED).grid(row=r, column=c * 2, sticky="w", padx=(0, 8), pady=4)
            var = tk.StringVar(value=str(self.cfg[key]))
            tk.Entry(settings, textvariable=var, width=14, bg=FIELD, fg=TEXT, relief="flat",
                     insertbackground=GREEN).grid(row=r, column=c * 2 + 1, padx=(0, 18), pady=4, ipady=4)
            self.entries[key] = var
        Button(settings, "Enregistrer", self.save).grid(row=0, column=4, rowspan=2)

        remote = self.card()
        installed = os.path.isfile(os.path.join(TARGET, "__init__.py"))
        self.osc_label = self.label(remote, "AbletonOSC installé" if installed else "AbletonOSC non installé",
                                    GREEN if installed else MUTED)
        self.osc_label.pack(side="left")
        self.btn_install = Button(remote, "Installer / mettre à jour", self.install)
        self.btn_install.pack(side="right")

        logs = self.card(expand=True)
        head = tk.Frame(logs, bg=CARD)
        head.pack(fill="x", pady=(0, 8))
        self.label(head, "Journal").pack(side="left")
        Button(head, "Effacer", self.clear_logs).pack(side="right")
        self.log_box = scrolledtext.ScrolledText(logs, height=8, state="disabled", bg=FIELD, fg=TEXT,
                                                 relief="flat", font=("Consolas" if sys.platform == "win32" else "Menlo", 10))
        self.log_box.pack(fill="both", expand=True)

    def save(self):
        """Enregistre les réglages. Retourne False s'ils sont invalides."""
        try:
            cfg = dict(self.cfg)
            cfg["osc_host"] = self.entries["osc_host"].get().strip() or "127.0.0.1"
            for key in ("web_port", "osc_send_port", "osc_listen_port"):
                cfg[key] = int(self.entries[key].get())
                if not 1 <= cfg[key] <= 65535:
                    raise ValueError
        except ValueError:
            messagebox.showerror("MarkOSC", "Chaque port doit être un nombre entre 1 et 65535.")
            return False
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        self.cfg = cfg
        self.set_running(self.proc is not None)
        return True

    def set_running(self, running):
        self.status.config(text="En ligne" if running else "Arrêté", fg=GREEN if running else MUTED)
        self.url.config(text=f"Tablette / téléphone (même Wi-Fi) : http://{lan_ip()}:{self.cfg['web_port']}")
        self.btn_start.enable(not running)
        self.btn_stop.enable(running)

    def start(self):
        if self.proc or not self.save():
            return
        # Tout ce que le serveur affiche, erreurs comprises, va dans le journal
        with open(LOG_PATH, "w", encoding="utf-8"):
            pass
        with open(LOG_PATH, "a", encoding="utf-8") as out:
            self.proc = subprocess.Popen([sys.executable, "-u", SERVER_PATH], cwd=BASE_DIR,
                                         stdout=out, stderr=subprocess.STDOUT,
                                         env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.set_running(True)

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        self.set_running(False)

    def open_web(self):
        webbrowser.open(f"http://127.0.0.1:{self.cfg['web_port']}")

    def show_qr(self):
        try:
            import qrcode
        except ImportError:
            messagebox.showerror("MarkOSC", "Installe d'abord : pip install qrcode")
            return
        qr = qrcode.QRCode(border=4)
        qr.add_data(f"http://{lan_ip()}:{self.cfg['web_port']}")
        matrix = qr.get_matrix()
        size = 8
        window = tk.Toplevel(self.root)
        window.title("Scanne avec ton téléphone")
        canvas = tk.Canvas(window, width=len(matrix) * size, height=len(matrix) * size,
                           bg="white", highlightthickness=0)
        canvas.pack()
        for y, line in enumerate(matrix):
            for x, dark in enumerate(line):
                if dark:
                    canvas.create_rectangle(x * size, y * size, (x + 1) * size, (y + 1) * size,
                                            fill="black", width=0)

    def clear_logs(self):
        with open(LOG_PATH, "w", encoding="utf-8"):
            pass

    def install(self):
        self.btn_install.enable(False)
        threading.Thread(target=self._install, daemon=True).start()

    def _install(self):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                archive = os.path.join(tmp, "osc.zip")
                if sys.platform == "darwin" and shutil.which("curl"):  # évite les erreurs de certificat SSL de Python sur macOS
                    subprocess.run(["curl", "-fsSL", ZIP_URL, "-o", archive], check=True, timeout=120)
                else:
                    urllib.request.urlretrieve(ZIP_URL, archive)
                with zipfile.ZipFile(archive) as zf:
                    zf.extractall(tmp)
                source = os.path.join(tmp, "AbletonOSC-master")
                if not os.path.isfile(os.path.join(source, "__init__.py")):
                    raise RuntimeError("Archive AbletonOSC inattendue.")
                os.makedirs(os.path.dirname(TARGET), exist_ok=True)
                shutil.rmtree(TARGET, ignore_errors=True)
                shutil.copytree(source, TARGET)
            self.root.after(0, self._installed, None)
        except Exception as exc:
            self.root.after(0, self._installed, str(exc))

    def _installed(self, error):
        self.btn_install.enable(True)
        if error:
            messagebox.showerror("Installation impossible", error)
            return
        self.osc_label.config(text="AbletonOSC installé", fg=GREEN)
        messagebox.showinfo("MarkOSC", "Redémarre Live, puis choisis AbletonOSC dans "
                                       "Réglages > Link, Tempo & MIDI > Control Surface.")

    def poll(self):
        if self.proc and self.proc.poll() is not None:
            self.proc = None
            self.set_running(False)
            self.status.config(text="Le serveur s'est arrêté : voir le journal", fg=RED)
        try:
            stamp = os.stat(LOG_PATH)
            stamp = (stamp.st_mtime_ns, stamp.st_size)
            if stamp != self.log_stamp:
                self.log_stamp = stamp
                with open(LOG_PATH, encoding="utf-8", errors="replace") as f:
                    content = f.read()[-20000:]
                self.log_box.config(state="normal")
                self.log_box.delete("1.0", tk.END)
                self.log_box.insert(tk.END, content)
                self.log_box.see(tk.END)
                self.log_box.config(state="disabled")
        except OSError:
            pass
        self.root.after(600, self.poll)

    def close(self):
        self.stop()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()