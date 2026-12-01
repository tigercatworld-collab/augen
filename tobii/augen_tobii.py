#!/usr/bin/env python3
"""
Augen-Kommunikation mit Tobii-Pro-Eyetracker (Tobii Pro SDK / tobii_research).

Vollbild mit 8 großen Feldern. Wer ein Feld ca. 2 Sekunden ansieht, wählt es aus:
Signalton + Satz wird vorgelesen + wiederholt sich, bis jemand Leertaste drückt.

Start:   python augen_tobii.py          (sucht automatisch einen Tobii-Pro-Tracker)
Test:    python augen_tobii.py --sim    (ohne Tracker: Maus = Blick)

Tasten (für Angehörige/Pflege):
  Leertaste / Enter  Meldung erledigt
  K                  Kalibrieren (9 Punkte)
  M                  Modus wechseln: Blick  <->  Durchlauf (Augen schließen = auswählen)
  P                  Pause
  + / -              Haltezeit länger / kürzer
  Esc zweimal        Beenden
"""
import json, math, os, queue, subprocess, sys, threading, time
from datetime import datetime
import tkinter as tk

# ------------------------------------------------------------ Einstellungen
ITEMS = [  # Reihenfolge: oben links → unten rechts (Mitte = Ruhezone)
    ("Umlagern", "Bitte umlagern."),
    ("Essen", "Ich möchte essen."),
    ("Trinken", "Ich möchte trinken."),
    ("Zudecken / Abdecken", "Bitte zudecken oder abdecken."),
    ("Fenster auf / zu", "Bitte das Fenster auf- oder zumachen."),
    ("Augen reiben", "Bitte meine Augen reiben."),
    ("Fernseher an / aus", "Bitte den Fernseher an- oder ausmachen."),
    ("Etwas anderes", "Ich möchte etwas anderes. Bitte frag mich."),
]
CELLS = [0, 1, 2, 3, 5, 6, 7, 8]
HERE = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(HERE, "einstellungen.json")
LOG_FILE = os.path.join(HERE, "verlauf.txt")
DEFAULTS = {"dwell": 2.0, "repeat": 20, "hyst": 0.05, "scan": 2.5, "blink": 1.0,
            "mode": "gaze", "show_dot": True, "items": ITEMS}

BG, TILE, LINE, ACC, HOT, INK, MUTE = "#f3f0e8", "#ffffff", "#d8d2c5", "#0b6e4f", "#e3f2ea", "#1c1b18", "#6b675e"


def load_cfg():
    cfg = dict(DEFAULTS)
    try:
        with open(CFG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    if len(cfg.get("items", [])) != 8:
        cfg["items"] = ITEMS
    return cfg


def save_cfg(cfg):
    try:
        with open(CFG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ------------------------------------------------------------ Sprache
def speak(text):
    """Liest Text auf Deutsch vor – ohne Zusatzpakete (Windows/macOS/Linux)."""
    try:
        if sys.platform.startswith("win"):
            q = "'" + text.replace("'", "''") + "'"
            ps = ("Add-Type -AssemblyName System.Speech;"
                  "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                  "try{$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'de*'}|select -First 1;"
                  "if($v){$s.SelectVoice($v.VoiceInfo.Name)}}catch{};"
                  f"$s.Rate=-1;$s.Speak({q})")
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif sys.platform == "darwin":
            subprocess.Popen(["say", "-v", "Anna", text])
        else:
            for cmd in (["spd-say", "-l", "de", text], ["espeak", "-v", "de", text]):
                try:
                    subprocess.Popen(cmd); break
                except FileNotFoundError:
                    continue
    except Exception as e:
        print("Sprachausgabe nicht möglich:", e)


# ------------------------------------------------------------ Filter
class OneEuro:
    """Glättet den Blickpunkt: ruhig bei stillem Blick, schnell bei echtem Blickwechsel."""
    def __init__(self, min_cutoff=1.0, beta=0.7):
        self.mc, self.beta, self.x, self.dx, self.t = min_cutoff, beta, None, 0.0, None

    @staticmethod
    def _a(cutoff, dt):
        return 1.0 / (1.0 + 1.0 / (2 * math.pi * cutoff * dt))

    def __call__(self, x, t):
        if self.x is None:
            self.x, self.t = x, t
            return x
        dt = max(t - self.t, 1e-3); self.t = t
        d = (x - self.x) / dt
        self.dx += self._a(1.0, dt) * (d - self.dx)
        self.x += self._a(self.mc + self.beta * abs(self.dx), dt) * (x - self.x)
        return self.x

    def reset(self):
        self.x = None


# ------------------------------------------------------------ Blickquellen
class TobiiSource:
    """Liest Blickdaten vom ersten gefundenen Tobii-Pro-Eyetracker."""
    def __init__(self):
        import tobii_research as tr  # pip install tobii-research
        self.tr = tr
        found = tr.find_all_eyetrackers()
        if not found:
            raise RuntimeError("Kein Tobii-Pro-Eyetracker gefunden (USB? Treiber? Eye Tracker Manager?).")
        self.et = found[0]
        self.name = f"{self.et.model} ({self.et.serial_number})"
        self.point, self.valid_t, self.closed_since = None, 0.0, None
        self.et.subscribe_to(tr.EYETRACKER_GAZE_DATA, self._cb, as_dictionary=True)

    def _cb(self, g):
        pts = []
        for side in ("left", "right"):
            if g.get(f"{side}_gaze_point_validity") == 1:
                x, y = g[f"{side}_gaze_point_on_display_area"]
                if not (math.isnan(x) or math.isnan(y)):
                    pts.append((x, y))
        now = time.monotonic()
        if pts:
            self.point = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            self.valid_t, self.closed_since = now, None
        else:
            self.point = None
            if self.closed_since is None:
                self.closed_since = now

    def read(self):
        """(x, y) in 0..1 oder None; dazu Sekunden, seit keine Augen erkannt werden."""
        closed = time.monotonic() - self.closed_since if self.closed_since else 0.0
        return self.point, closed

    def calibrate(self, show_point, points):
        tr = self.tr
        cal = tr.ScreenBasedCalibration(self.et)
        cal.enter_calibration_mode()
        try:
            for (x, y) in points:
                show_point(x, y)
                time.sleep(0.9)
                if cal.collect_data(x, y) != tr.CALIBRATION_STATUS_SUCCESS:
                    time.sleep(0.4)
                    cal.collect_data(x, y)  # ein zweiter Versuch
            res = cal.compute_and_apply()
            return res.status == tr.CALIBRATION_STATUS_SUCCESS, len(res.calibration_points)
        finally:
            cal.leave_calibration_mode()

    def close(self):
        try:
            self.et.unsubscribe_from(self.tr.EYETRACKER_GAZE_DATA, self._cb)
        except Exception:
            pass


class MouseSource:
    """Simulation ohne Tracker: Mauszeiger = Blick, rechte Maustaste gedrückt = Augen zu."""
    name = "Simulation (Maus)"

    def __init__(self, root):
        self.root, self.down_since = root, None
        root.bind("<ButtonPress-3>", lambda e: setattr(self, "down_since", time.monotonic()))
        root.bind("<ButtonRelease-3>", lambda e: setattr(self, "down_since", None))

    def read(self):
        if self.down_since:
            return None, time.monotonic() - self.down_since
        w, h = self.root.winfo_width(), self.root.winfo_height()
        x, y = self.root.winfo_pointerx() - self.root.winfo_rootx(), self.root.winfo_pointery() - self.root.winfo_rooty()
        return (x / max(w, 1), y / max(h, 1)), 0.0

    def calibrate(self, show_point, points):
        for p in points:
            show_point(*p); time.sleep(0.5)
        return True, len(points)

    def close(self):
        pass


# ------------------------------------------------------------ App
class App:
    def __init__(self, sim):
        self.cfg = load_cfg()
        self.root = tk.Tk()
        self.root.title("Augen-Kommunikation (Tobii)")
        self.root.configure(bg=BG)
        self.root.attributes("-fullscreen", True)
        self.cv = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.ui = queue.Queue()
        self.fx, self.fy = OneEuro(), OneEuro()
        self.cur, self.pend, self.pend_t, self.dwell = 4, 4, 0.0, 0.0
        self.armed, self.paused, self.calibrating, self.overlay = True, False, False, None
        self.scan_i, self.scan_t, self.blink_fired = 0, time.monotonic(), False
        self.last_t, self.esc_t, self.repeat_job, self.status = time.monotonic(), 0.0, None, ""

        if sim:
            self.src = MouseSource(self.root)
        else:
            try:
                self.src = TobiiSource()
            except Exception as e:
                print("Tobii nicht verfügbar:", e, "\n→ Starte im Simulationsmodus (Maus).")
                self.src = MouseSource(self.root)
                self.status = "Kein Tobii-Tracker gefunden – Simulation mit Maus"

        for key, fn in {"<space>": self.dismiss, "<Return>": self.dismiss, "<Escape>": self.esc,
                        "k": self.calibrate, "K": self.calibrate, "m": self.toggle_mode, "M": self.toggle_mode,
                        "p": self.toggle_pause, "P": self.toggle_pause,
                        "+": lambda e=None: self.change_dwell(0.5), "-": lambda e=None: self.change_dwell(-0.5)}.items():
            self.root.bind(key, lambda e, f=fn: f())
        self.root.bind("<Configure>", lambda e: self.draw())
        self.root.after(300, self.draw)
        self.root.after(33, self.tick)
        if isinstance(self.src, TobiiSource) and self.cfg["mode"] == "gaze":
            self.root.after(1500, self.calibrate)

    # ---------- Zeichnen
    def geom(self):
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        g = max(8, int(min(w, h) * 0.012))
        return w, h, g, (w - 4 * g) / 3, (h - 4 * g) / 3

    def draw(self):
        cv = self.cv
        cv.delete("all")
        w, h, g, cw, ch = self.geom()
        if w < 50:
            return
        fs = max(18, int(min(cw, ch) * 0.14))
        for c in range(9):
            col, row = c % 3, c // 3
            x0, y0 = g + col * (cw + g), g + row * (ch + g)
            hot = c == self.cur and c != 4 and self.cfg["mode"] == "gaze"
            scan = self.cfg["mode"] == "scan" and c == CELLS[self.scan_i]
            cv.create_rectangle(x0, y0, x0 + cw, y0 + ch, fill=HOT if (hot or scan) else TILE,
                                outline=ACC if (hot or scan) else LINE, width=10 if scan else 4,
                                dash=(8, 6) if c == 4 else None)
            if c == 4:
                mode = "Blick" if self.cfg["mode"] == "gaze" else "Durchlauf"
                cv.create_text(x0 + cw / 2, y0 + ch * 0.38, text="Ruhezone", fill=MUTE, font=("Helvetica", int(fs * .7), "bold"))
                cv.create_text(x0 + cw / 2, y0 + ch * 0.62, width=cw * .9, fill=MUTE, justify="center",
                               font=("Helvetica", max(12, int(fs * .32))),
                               text=f"{self.status}\n{self.src.name} · Modus: {mode} · Haltezeit {self.cfg['dwell']:.1f} s\nK kalibrieren · M Modus · P Pause")
            else:
                label = self.cfg["items"][CELLS.index(c)][0]
                cv.create_text(x0 + cw / 2, y0 + ch / 2, text=label, width=cw * .9, justify="center",
                               fill=INK, font=("Helvetica", fs, "bold"))
                if hot and self.dwell > 0:
                    frac = min(1.0, self.dwell / self.cfg["dwell"])
                    cv.create_rectangle(x0 + 4, y0 + ch - 18, x0 + 4 + (cw - 8) * frac, y0 + ch - 4, fill=ACC, width=0)
        if self.overlay:
            label, phrase = self.overlay
            cv.create_rectangle(0, 0, w, h, fill=ACC, width=0)
            cv.create_text(w / 2, h * .40, text=label, fill="white", width=w * .9, justify="center",
                           font=("Helvetica", int(min(w, h) * .11), "bold"))
            cv.create_text(w / 2, h * .58, text=phrase, fill="white", width=w * .8, justify="center",
                           font=("Helvetica", int(min(w, h) * .045)))
            cv.create_text(w / 2, h * .9, text="Leertaste oder Klick = erledigt", fill="white",
                           font=("Helvetica", int(min(w, h) * .025)))
        self.dot = None

    def draw_dot(self, x, y):
        self.cv.delete("dot")
        if self.cfg.get("show_dot") and not self.overlay:
            w, h = self.cv.winfo_width(), self.cv.winfo_height()
            r = max(10, int(min(w, h) * .016))
            self.cv.create_oval(x * w - r, y * h - r, x * w + r, y * h + r, outline=ACC, width=3, tags="dot")

    # ---------- Logik
    def cell_at(self, x, y):
        m = self.cfg["hyst"]
        ox, oy = self.cur % 3, self.cur // 3
        if ox / 3 - m < x < (ox + 1) / 3 + m and oy / 3 - m < y < (oy + 1) / 3 + m:
            return self.cur  # Hysterese: am Feldrand nicht hin- und herspringen
        cx, cy = min(2, max(0, int(x * 3))), min(2, max(0, int(y * 3)))
        return cy * 3 + cx

    def tick(self):
        try:
            while True:
                self.ui.get_nowait()()
        except queue.Empty:
            pass
        now = time.monotonic()
        dt, self.last_t = min(now - self.last_t, 0.2), now
        if not (self.paused or self.calibrating or self.overlay):
            pt, closed = self.src.read()
            if self.cfg["mode"] == "scan":
                self.do_scan(now, pt, closed)
            else:
                self.do_gaze(now, dt, pt)
        self.root.after(33, self.tick)

    def do_gaze(self, now, dt, pt):
        if pt is None:
            self.cv.delete("dot")
            return
        x = self.fx(min(1.1, max(-.1, pt[0])), now)
        y = self.fy(min(1.1, max(-.1, pt[1])), now)
        self.draw_dot(x, y)
        z = self.cell_at(x, y)
        if z != self.pend:
            self.pend, self.pend_t = z, now
        changed = False
        if z != self.cur and now - self.pend_t > 0.12:
            self.cur, self.dwell, changed = z, 0.0, True
        if self.cur == 4:
            self.armed, self.dwell = True, 0.0
        elif self.armed:
            self.dwell += dt
            changed = True
            if self.dwell >= self.cfg["dwell"]:
                self.select(self.cur)
                return
        if changed:
            self.draw(); self.draw_dot(x, y)

    def do_scan(self, now, pt, closed):
        if closed >= self.cfg["blink"] and not self.blink_fired:
            self.blink_fired = True
            self.select(CELLS[self.scan_i])
            return
        if closed == 0:
            self.blink_fired = False
            if now - self.scan_t >= self.cfg["scan"]:
                self.scan_i, self.scan_t = (self.scan_i + 1) % 8, now
                self.draw()

    def select(self, c):
        label, phrase = self.cfg["items"][CELLS.index(c)]
        self.overlay, self.armed, self.dwell = (label, phrase), False, 0.0
        self.draw()
        self.ring(phrase)
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%d.%m.%Y %H:%M}  {label}\n")
        except Exception:
            pass
        self.cv.bind("<Button-1>", lambda e: self.dismiss())

    def ring(self, phrase):
        if not self.overlay:
            return
        for i in range(3):
            self.root.after(i * 220, self.root.bell)
        self.root.after(700, lambda: speak(phrase))
        if self.cfg["repeat"] > 0:
            self.repeat_job = self.root.after(int(self.cfg["repeat"] * 1000), lambda: self.ring(phrase))

    def dismiss(self):
        if not self.overlay:
            return
        self.overlay = None
        if self.repeat_job:
            self.root.after_cancel(self.repeat_job); self.repeat_job = None
        self.cv.unbind("<Button-1>")
        self.blink_fired, self.scan_t = True, time.monotonic()
        self.draw()

    def calibrate(self):
        if self.calibrating:
            return
        self.calibrating, self.overlay = True, None
        pts = [(.5, .5), (.1, .1), (.5, .1), (.9, .1), (.9, .5), (.9, .9), (.5, .9), (.1, .9), (.1, .5)]

        def show(x, y):
            def f():
                self.cv.delete("all")
                w, h = self.cv.winfo_width(), self.cv.winfo_height()
                r = int(min(w, h) * .03)
                self.cv.create_text(w / 2, h * .96, text="Bitte auf den grünen Punkt schauen", fill=MUTE,
                                    font=("Helvetica", int(min(w, h) * .03)))
                self.cv.create_oval(x * w - r * 1.8, y * h - r * 1.8, x * w + r * 1.8, y * h + r * 1.8, fill=HOT, width=0)
                self.cv.create_oval(x * w - r, y * h - r, x * w + r, y * h + r, fill=ACC, width=0)
                self.cv.create_oval(x * w - r * .3, y * h - r * .3, x * w + r * .3, y * h + r * .3, fill="white", width=0)
            self.ui.put(f)

        def run():
            speak("Bitte auf den grünen Punkt schauen.")
            try:
                ok, n = self.src.calibrate(show, pts)
                msg = f"Kalibrierung OK ({n} Punkte)" if ok else "Kalibrierung fehlgeschlagen – K für neuen Versuch"
            except Exception as e:
                msg = f"Kalibrierung nicht möglich: {e}"
            def done():
                self.calibrating, self.status, self.armed = False, msg, False
                self.fx.reset(); self.fy.reset(); self.draw()
            self.ui.put(done)

        threading.Thread(target=run, daemon=True).start()

    def toggle_mode(self):
        self.cfg["mode"] = "scan" if self.cfg["mode"] == "gaze" else "gaze"
        save_cfg(self.cfg); self.scan_t = time.monotonic(); self.draw()

    def toggle_pause(self):
        self.paused = not self.paused
        self.status = "Pausiert (P = weiter)" if self.paused else ""
        self.draw()

    def change_dwell(self, d):
        self.cfg["dwell"] = min(5.0, max(0.5, self.cfg["dwell"] + d)); save_cfg(self.cfg); self.draw()

    def esc(self):
        now = time.monotonic()
        if self.overlay:
            self.dismiss()
        elif now - self.esc_t < 1.5:
            self.src.close(); self.root.destroy()
        else:
            self.esc_t, self.status = now, "Nochmal Esc zum Beenden"
            self.draw()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App(sim="--sim" in sys.argv).run()
