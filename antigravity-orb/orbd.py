#!/usr/bin/env python3
"""
antigravity-orb daemon
======================
Mantiene un `agy` (Antigravity CLI oficial) vivo dentro de un PTY oculto y
expone su estado por un socket Unix para que la bolita flotante (Quickshell)
pueda controlarlo y "sentirse" como una sesión Live real.

No usa ninguna API: habla con el propio binario `agy`.

Socket:  $XDG_RUNTIME_DIR/antigravity-orb.sock
Estado:  ~/.local/state/antigravity-orb/state.json
"""

import os, sys, re, json, time, pty, select, socket, struct, fcntl, termios
import signal, subprocess, threading, glob, random, shutil

HOME = os.path.expanduser("~")
ORB_DIR = os.path.dirname(os.path.abspath(__file__))
AGY = os.environ.get("ORB_AGY") or shutil.which("agy") or os.path.join(HOME, ".local/bin/agy")
ORB_MODEL = os.environ.get("ORB_MODEL") or "gemini-3.8-flash-low"
ORB_EFFORT = os.environ.get("ORB_EFFORT") or "low"
CLI_DIR = os.path.join(HOME, ".gemini/antigravity-cli")
LOG_DIR = os.path.join(CLI_DIR, "log")
VOICE_CHATS = os.path.join(CLI_DIR, "voice_chats")
STATE_DIR = os.path.join(HOME, ".local/state/antigravity-orb")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
TIMERS_FILE = os.path.join(STATE_DIR, "timers.json")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
SOCK_PATH = os.environ.get("ORB_SOCK") or os.path.join(RUNTIME, "antigravity-orb.sock")
PID_PATH = os.path.join(RUNTIME, "antigravity-orb.pid")
COLS, ROWS = 160, 50

ANSI = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[()][A-Z0-9]|\x1b[=>]|\x1b\[[0-9]+ q|\x1b\[[0-9;]*m")
RAP = re.compile(r"\[voice-rap\] event (\w+) map\[([^\]]*)\]")

def strip_ansi(b: bytes) -> str:
    return ANSI.sub(b"", b).decode("utf-8", "replace")

def parse_map(s: str) -> dict:
    return dict(re.findall(r"([A-Za-z_][\w]*):([^\s]*)", s))

def log(*a):
    print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Estado compartido
# --------------------------------------------------------------------------
class Orb:
    def __init__(self):
        self.lock = threading.RLock()
        self.clients = []
        self.state = "idle"           # idle|connecting|listening|thinking|speaking|error
        self.session = False
        self.speaking = False
        self.user_speech = False
        self.level = 0.0
        self.note = ""
        self.last_transcript = []
        self.conversation_id = ""
        self.session_started_at = 0.0
        self.media = None
        self.pos = self._load_pos()
        self.stop_flag = False
        self._last_state_sent = None
        self._last_level_sent = 0.0

    def set_session(self, active: bool):
        if active and not self.session:
            self.session_started_at = time.time()
        self.session = active

    # ---- persistencia de posición -----------------------------------------
    def _load_pos(self):
        try:
            with open(STATE_FILE) as f:
                p = json.load(f).get("pos") or {}
                return {"x": int(p.get("x", 1500)), "y": int(p.get("y", 900))}
        except Exception:
            return {"x": 1500, "y": 900}

    def save_pos(self, x, y):
        with self.lock:
            self.pos = {"x": int(x), "y": int(y)}
            os.makedirs(STATE_DIR, exist_ok=True)
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"pos": self.pos}, f)
            os.replace(tmp, STATE_FILE)

    # ---- clientes ---------------------------------------------------------
    def add_client(self, conn):
        with self.lock:
            self.clients.append(conn)
        self.send(conn, self.snapshot())

    def del_client(self, conn):
        with self.lock:
            if conn in self.clients:
                self.clients.remove(conn)

    def load_active_timers(self):
        try:
            now = time.time()
            items = json.load(open(TIMERS_FILE))
            alive = [t for t in items if t.get("fire_at", 0) > now]
            alive.sort(key=lambda t: t["fire_at"])
            return alive[:4]
        except Exception:
            return []

    def snapshot(self):
        return {
            "t": "state", "state": self.state, "session": self.session,
            "speaking": self.speaking, "user": self.user_speech,
            "level": round(self.level, 3), "note": self.note,
            "transcript": self.last_transcript[-6:], "pos": self.pos,
            "media": self.media, "timers": self.load_active_timers(),
        }

    def send(self, conn, obj):
        try:
            conn.sendall((json.dumps(obj, ensure_ascii=False) + "\n").encode())
        except Exception:
            self.del_client(conn)

    def broadcast(self, obj):
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode()
        with self.lock:
            dead = []
            for c in self.clients:
                try:
                    c.sendall(data)
                except Exception:
                    dead.append(c)
            for c in dead:
                self.clients.remove(c)

    def broadcast_state(self, force=False):
        with self.lock:
            key = (self.state, self.session, self.speaking, self.user_speech, self.note)
            if not force and key == self._last_state_sent:
                return
            self._last_state_sent = key
        self.broadcast(self.snapshot())

    def broadcast_level(self, force=False):
        now = time.time()
        if not force and now - self._last_level_sent < 0.05:
            return
        self._last_level_sent = now
        self.broadcast({"t": "level", "v": round(self.level, 3)})


ORB = Orb()


# --------------------------------------------------------------------------
# CLI dentro de un PTY
# --------------------------------------------------------------------------
class AgySession:
    def __init__(self):
        self.proc = None
        self.master = None
        self.tui = ""
        self.lock = threading.Lock()
        self._conversation = None
        self.ready = False
        self._ready_at = 0.0
        self._tui_error = ""
        self._connect_gen = 0
        self._stopping_until = 0.0
        self._last_start_cmd_at = 0.0
        self._start()

    def _start(self, conversation=None):
        with self.lock:
            if conversation:
                self._conversation = conversation
            self._kill()
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            env["RTK_TELEMETRY_DISABLED"] = "1"
            local_bin = os.path.join(HOME, ".local", "bin")
            if local_bin not in env.get("PATH", "").split(":"):
                env["PATH"] = local_bin + ":" + env.get("PATH", "")
            env.pop("ANTIGRAVITY_MIC", None)
            try:
                args = [AGY, "--model", ORB_MODEL, "--effort", ORB_EFFORT]
                if os.environ.get("ORB_AUTO_APPROVE", "1") != "0":
                    args.append("--dangerously-skip-permissions")
                if conversation:
                    args.append("--conversation=" + conversation)
                self.proc = subprocess.Popen(
                    args, stdin=slave, stdout=slave, stderr=slave,
                    cwd=ORB_DIR, env=env, start_new_session=True, close_fds=True,
                )
            finally:
                os.close(slave)
            self.master = master
            self.tui = ""
            self.ready = False
            self._ready_at = 0.0
            self._tui_error = ""
            log("agy arrancado pid", self.proc.pid)
        threading.Thread(target=self._read_loop, args=(master,), daemon=True).start()

    def _kill(self):
        proc = self.proc
        self.proc = None
        master = self.master
        self.master = None
        if proc and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                try: proc.kill()
                except Exception: pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
        elif proc:
            try:
                proc.wait(timeout=0.5)
            except Exception:
                pass
        if master is not None:
            try: os.close(master)
            except Exception: pass

    def _read_loop(self, master):
        buf = b""
        prev_tail = ""
        while not ORB.stop_flag and self.master == master:
            try:
                r, _, _ = select.select([master], [], [], 0.5)
                if not r:
                    continue
                chunk = os.read(master, 65536)
                if not chunk:
                    break
            except OSError:
                break
            buf += chunk
            if len(buf) > 1_000_000:
                buf = buf[-200_000:]
            self.tui = strip_ansi(buf)[-4000:]
            delta = prev_tail + strip_ansi(chunk)
            consumed = self._react(delta)
            prev_tail = "" if consumed else delta[-160:]
        if not ORB.stop_flag and self.master == master:
            log("agy terminó, reiniciando en 2s")
            with ORB.lock:
                ORB.set_session(False)
                ORB.speaking = False
                ORB.user_speech = False
                ORB.state = "error"
                ORB.note = "CLI cerrado, reiniciando"
            ORB.broadcast_state(force=True)
            time.sleep(2)
            if not ORB.stop_flag and self.master == master:
                self._start(conversation=self._conversation)

    def _react(self, delta):
        # Aceptar automáticamente el diálogo de confianza
        if "Do you trust the contents" in delta:
            self.write("\r")
            return True

        was_ready = self.ready
        # Detectar que la TUI ya está lista para recibir comandos
        if not self.ready and "for shortcuts" in delta:
            self.ready = True
            self._ready_at = time.time()
            log("agy TUI lista")
            # Descartar el texto anterior a "for shortcuts" (historial de --conversation)
            idx = delta.rfind("for shortcuts")
            delta = delta[idx:]
            if ORB.state == "connecting" and ORB.note == "iniciando CLI":
                with ORB.lock:
                    if ORB.state == "connecting":
                        ORB.note = "conectando"
                ORB.broadcast_state(force=True)

        if not self.ready:
            return False

        # Ignorar el historial re-renderizado justo al abrir la TUI
        if not was_ready:
            return False

        # Errores concretos de voz desde la TUI (solo durante un intento activo)
        if ORB.state == "connecting" and (time.time() - self._last_start_cmd_at) < 6.0:
            low = delta.lower()
            if "already using voice input" in low:
                self._tui_error = "otra sesión usa voz"
                log("error TUI:", self._tui_error)
                with ORB.lock:
                    if not ORB.session:
                        ORB.state = "error"
                        ORB.note = self._tui_error
                ORB.broadcast_state(force=True)
                return True
            if "live mode isn't available" in low or "live mode is not available" in low:
                self._tui_error = "voz no disponible"
                log("error TUI:", self._tui_error)
                return True

        # Detectar cambios de sesión de voz en la UI evitando falsos positivos
        # por redibujos completos del viewport de Bubbletea
        last_start = delta.rfind("Started voice chat")
        last_stop = delta.rfind("Stopped voice chat")
        if last_start >= 0 and last_start > last_stop:
            if not ORB.session and time.time() > self._stopping_until:
                rec, _ = self.audio_procs()
                if ORB.state == "connecting" or rec:
                    with ORB.lock:
                        ORB.set_session(True)
                        ORB.state = "speaking" if ORB.speaking else "listening"
                        ORB.note = ""
                    ORB.broadcast_state(force=True)
                    return True
        if last_stop >= 0 and last_stop > last_start and ORB.session:
            rec, _ = self.audio_procs()
            if not rec:
                with ORB.lock:
                    ORB.set_session(False)
                    ORB.speaking = False
                    ORB.user_speech = False
                    ORB.state = "idle"
                    ORB.note = ""
                    ORB.level = 0.0
                ORB.broadcast_state(force=True)
                self._load_transcript_async()
                return True
        return False

    def write(self, s: str):
        with self.lock:
            if self.master is not None:
                try:
                    os.write(self.master, s.encode())
                    return True
                except OSError:
                    pass
        return False

    # ---- descubrir hijos de audio ----------------------------------------
    def children(self):
        if not self.proc:
            return []
        out, pids = [], {self.proc.pid}
        try:
            for d in os.listdir("/proc"):
                if not d.isdigit():
                    continue
                try:
                    stat = open(f"/proc/{d}/stat", "rb").read().decode("utf-8", "replace")
                    ppid = int(stat.rsplit(")", 1)[1].split()[1])
                except Exception:
                    continue
                if ppid in pids:
                    pids.add(int(d))
                    try:
                        cmd = open(f"/proc/{d}/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
                    except Exception:
                        cmd = ""
                    out.append(cmd)
        except Exception:
            pass
        return out

    def audio_procs(self):
        rec = play = False
        for cmd in self.children():
            if "pw-record" in cmd and "--rate=16000" in cmd.replace(" ", ""):
                rec = True
            if ("pw-cat" in cmd and "--playback" in cmd) or "paplay" in cmd:
                play = True
        return rec, play

    def _send_command(self, text: str):
        # Limpiar cualquier autocompletado o texto residual antes de enviar
        self.write("\x1b\x15")
        time.sleep(0.06)
        self.write(text)
        time.sleep(0.12)
        self.write("\r")

    def start_voice(self):
        with ORB.lock:
            if ORB.session or ORB.state == "connecting":
                return
            self._connect_gen += 1
            gen = self._connect_gen
            self._tui_error = ""
            self._stopping_until = 0.0
            ORB.state = "connecting"
            ORB.note = "conectando" if self.ready else "iniciando CLI"
        ORB.broadcast_state(force=True)

        def connect_worker():
            # 1. Esperar a que la TUI esté lista (<= 20 s)
            deadline = time.time() + 20.0
            while not self.ready and time.time() < deadline:
                if ORB.stop_flag or self._connect_gen != gen or ORB.session:
                    return
                time.sleep(0.1)
            if ORB.stop_flag or self._connect_gen != gen or ORB.session:
                return
            if not self.ready:
                with ORB.lock:
                    if self._connect_gen == gen and not ORB.session and ORB.state == "connecting":
                        ORB.state = "error"
                        ORB.note = "no conectó"
                ORB.broadcast_state(force=True)
                return

            # Pequeña pausa si la TUI acaba de aparecer para que termine de hidratarse
            while time.time() - self._ready_at < 0.4:
                if ORB.stop_flag or self._connect_gen != gen or ORB.session:
                    return
                time.sleep(0.05)

            with ORB.lock:
                if self._connect_gen == gen and ORB.state == "connecting" and ORB.note != "conectando":
                    ORB.note = "conectando"
                    ORB.broadcast_state(force=True)

            # 2. Enviar /voice live hasta 3 veces con ventanas de 6 s
            for attempt in range(3):
                if ORB.stop_flag or self._connect_gen != gen or ORB.session:
                    return
                self._tui_error = ""
                self._last_start_cmd_at = time.time()
                log(f"enviando /voice live (intento {attempt + 1}/3)")
                self._send_command("/voice live")
                win_end = time.time() + 6.0
                retry_early = False
                while time.time() < win_end:
                    if ORB.stop_flag or self._connect_gen != gen or ORB.session:
                        return
                    if self._tui_error:
                        # Durante los primeros 12 s tras arrancar agy, "Live mode isn't available"
                        # puede ser transitorio mientras cargan OAuth y los flags de experimentos.
                        if (self._tui_error == "voz no disponible"
                                and attempt < 2
                                and (time.time() - self._ready_at) < 12.0):
                            log("voz no disponible aún (arranque CLI), reintentando en 2.5s")
                            self._tui_error = ""
                            retry_early = True
                            break
                        with ORB.lock:
                            if self._connect_gen == gen and not ORB.session:
                                ORB.state = "error"
                                ORB.note = self._tui_error
                        ORB.broadcast_state(force=True)
                        return
                    rec, _ = self.audio_procs()
                    if rec:
                        with ORB.lock:
                            if self._connect_gen == gen and not ORB.session:
                                ORB.set_session(True)
                                ORB.state = "speaking" if ORB.speaking else "listening"
                                ORB.note = ""
                        ORB.broadcast_state(force=True)
                        return
                    time.sleep(0.15)
                if retry_early:
                    for _ in range(25):
                        if ORB.stop_flag or self._connect_gen != gen or ORB.session:
                            return
                        time.sleep(0.1)

            with ORB.lock:
                if self._connect_gen == gen and not ORB.session and ORB.state == "connecting":
                    ORB.state = "error"
                    ORB.note = self._tui_error or "no conectó"
            ORB.broadcast_state(force=True)

        threading.Thread(target=connect_worker, daemon=True).start()

    def stop_voice(self):
        with ORB.lock:
            was_active = ORB.session or ORB.state == "connecting"
            self._connect_gen += 1
            gen = self._connect_gen
            self._stopping_until = time.time() + 2.5
            ORB.set_session(False)
            ORB.speaking = False
            ORB.user_speech = False
            ORB.state = "idle"
            ORB.note = ""
            ORB.level = 0.0
        ORB.broadcast_state(force=True)
        if was_active:
            self._load_transcript_async()

        rec_now, _ = self.audio_procs()
        if not was_active and not rec_now:
            return

        def escalation():
            # Enviar /voice stop limpio
            if self.ready:
                self._send_command("/voice stop")
            # Si el agente está en mitad de un turno, escalamos a Esc en prompt
            # vacío (cuelga sin volver a abrir voz), luego otro /voice stop y,
            # como último recurso, reiniciamos el CLI manteniendo la conversación.
            for delay, action in ((1.3, "esc"), (1.6, "cmd")):
                time.sleep(delay)
                if ORB.stop_flag or self._connect_gen != gen:
                    return
                rec, _ = self.audio_procs()
                if not rec:
                    return
                if action == "esc":
                    self.write("\x15")
                    time.sleep(0.05)
                    self.write("\x1b")
                else:
                    self._send_command("/voice stop")
            time.sleep(1.8)
            if ORB.stop_flag or self._connect_gen != gen:
                return
            rec, _ = self.audio_procs()
            if rec:
                cid = ORB.conversation_id
                log("reiniciando CLI para soltar la voz, conversación", cid)
                self._start(conversation=cid)
                with ORB.lock:
                    if self._connect_gen == gen:
                        ORB.set_session(False)
                        ORB.speaking = False
                        ORB.user_speech = False
                        ORB.state = "idle"
                        ORB.note = ""
                ORB.broadcast_state(force=True)
        threading.Thread(target=escalation, daemon=True).start()

    def toggle_voice(self):
        if ORB.session or ORB.state == "connecting":
            self.stop_voice()
        else:
            self.start_voice()

    def _load_transcript_async(self):
        def run():
            cid = ORB.conversation_id
            if not cid:
                return
            path = os.path.join(VOICE_CHATS, cid + ".json")
            for _ in range(40):
                try:
                    with open(path) as f:
                        data = json.load(f)
                    chats = data.get("chats") or []
                    if chats:
                        lines = chats[-1].get("lines") or []
                        out = []
                        for ln in lines[-8:]:
                            role = ln.get("role")
                            if role == "ROLE_USER":
                                out.append({"role": "user", "text": ln.get("text", "")})
                            elif role == "ROLE_VOICE":
                                out.append({"role": "gemini", "text": ln.get("text", "")})
                        if out:
                            with ORB.lock:
                                ORB.last_transcript = out
                            ORB.broadcast({"t": "transcript", "lines": out})
                            return
                except Exception:
                    pass
                time.sleep(0.25)
        threading.Thread(target=run, daemon=True).start()

    def shutdown(self):
        self.stop_voice()
        self._kill()


AGY_SESSION = None


# --------------------------------------------------------------------------
# Seguidor del log (eventos estructurados de voz)
# --------------------------------------------------------------------------
class LogTail:
    def __init__(self):
        self.path = None
        self.inode = None
        self.offset = 0
        self.buf = ""

    def current_log(self):
        link = os.path.join(CLI_DIR, "cli.log")
        try:
            if os.path.islink(link):
                p = os.path.realpath(link)
                if os.path.isfile(p):
                    return p
        except Exception:
            pass
        try:
            files = glob.glob(os.path.join(LOG_DIR, "*.log"))
            return max(files, key=os.path.getmtime) if files else None
        except Exception:
            return None

    def follow(self, on_event):
        while not ORB.stop_flag:
            p = self.current_log()
            if p and p != self.path:
                first_attach = self.path is None
                self.path = p
                try:
                    self.inode = os.stat(p).st_ino
                    self.offset = os.path.getsize(p) if first_attach else 0
                except Exception:
                    self.offset = 0
                self.buf = ""
            if self.path:
                try:
                    st = os.stat(self.path)
                    if st.st_ino != self.inode or st.st_size < self.offset:
                        self.inode = st.st_ino
                        self.offset = 0
                    if st.st_size > self.offset:
                        with open(self.path, "rb") as f:
                            f.seek(self.offset)
                            data = f.read(1_000_000)
                            self.offset = f.tell()
                        self.buf += data.decode("utf-8", "replace")
                        *lines, self.buf = self.buf.split("\n")
                        for line in lines:
                            if "voice-rap" in line:
                                on_event(line)
                except FileNotFoundError:
                    self.path = None
                except Exception:
                    pass
            time.sleep(0.2)


def on_voice_event(line: str):
    m = RAP.search(line)
    if not m:
        return
    name, raw = m.group(1), m.group(2)
    f = parse_map(raw)
    now = time.time()

    if name == "voice_session_start":
        if AGY_SESSION and time.time() < AGY_SESSION._stopping_until:
            return
        with ORB.lock:
            ORB.set_session(True)
            ORB.conversation_id = f.get("conversation_id", ORB.conversation_id)
            ORB.state = "speaking" if ORB.speaking else "listening"
            ORB.note = ""
        ORB.broadcast_state(force=True)
        return

    if name == "voice_activity":
        typ = f.get("type", "")
        try:
            rms = float(f.get("mic_rms", "0"))
        except ValueError:
            rms = 0.0
        if typ == "SPEECH_STARTED":
            with ORB.lock:
                ORB.user_speech = True
                if ORB.session and not ORB.speaking:
                    ORB.state = "listening"
                    ORB.note = ""
            ORB.broadcast_state()
        elif typ == "SPEECH_ENDED":
            with ORB.lock:
                ORB.user_speech = False
                if ORB.session and not ORB.speaking:
                    ORB.state = "thinking"
            ORB.broadcast_state()
        return

    if name == "voice_handoff":
        with ORB.lock:
            ORB.last_turn = {"outcome": f.get("outcome", ""), "chars": f.get("answer_chars", "0")}
        return


# --------------------------------------------------------------------------
# Vigilancia de procesos (hablando / grabando)
# --------------------------------------------------------------------------
def proc_watch():
    last_rec = 0.0
    while not ORB.stop_flag:
        rec, play = AGY_SESSION.audio_procs() if AGY_SESSION else (False, False)
        changed = False
        with ORB.lock:
            if play != ORB.speaking:
                ORB.speaking = play
                changed = True
            if play and ORB.state != "speaking":
                ORB.state = "speaking"
                ORB.user_speech = False
                ORB.note = ""
                changed = True
            elif not play and ORB.state == "speaking":
                ORB.state = "listening"
                changed = True
            if rec:
                last_rec = time.time()
                if (not ORB.session and AGY_SESSION
                        and time.time() > AGY_SESSION._stopping_until):
                    ORB.set_session(True)
                    ORB.state = "speaking" if play else "listening"
                    ORB.note = ""
                    changed = True
            elif ORB.session and (time.time() - max(last_rec, ORB.session_started_at)) > 6.0:
                # la sesión murió sin avisar
                ORB.set_session(False)
                ORB.speaking = False
                ORB.user_speech = False
                ORB.state = "idle"
                ORB.note = ""
                changed = True
        if changed:
            ORB.broadcast_state(force=True)
        time.sleep(0.25)


# --------------------------------------------------------------------------
# Medidor de micrófono (para el anillo reactivo)
# --------------------------------------------------------------------------
def mic_meter():
    proc = None
    last_start = 0.0
    last_loud = 0.0
    while not ORB.stop_flag:
        active = ORB.session
        if active and proc is None and time.time() - last_start > 0.5:
            cmd = None
            for c in (["pw-record", "--rate=16000", "--channels=1", "--format=s16", "--raw", "-"],
                      ["parec", "--rate=16000", "--channels=1", "--format=s16le", "--raw"]):
                if subprocess.run(["sh", "-c", f"command -v {c[0]}"],
                                  capture_output=True).returncode == 0:
                    cmd = c
                    break
            if cmd:
                try:
                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    last_start = time.time()
                    log("medidor de micro activo")
                except Exception:
                    proc = None
        if not active and proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except Exception:
                try: proc.kill()
                except Exception: pass
            proc = None
            with ORB.lock:
                ORB.level = 0.0
            ORB.broadcast_level(force=True)
            log("medidor de micro parado")

        if proc is not None and proc.stdout is not None:
            try:
                r, _, _ = select.select([proc.stdout], [], [], 0.2)
                if r:
                    chunk = os.read(proc.stdout.fileno(), 640)  # 20 ms
                    if chunk:
                        import array
                        a = array.array("h")
                        a.frombytes(chunk[: len(chunk) // 2 * 2])
                        if a:
                            rms = (sum(v * v for v in a) / len(a)) ** 0.5
                            lvl = min(1.0, rms / 6000.0)
                            loud = lvl > 0.06
                            if loud:
                                last_loud = time.time()
                            with ORB.lock:
                                ORB.level = lvl
                                if ORB.session and not ORB.speaking:
                                    if loud:
                                        ORB.user_speech = True
                                    elif ORB.user_speech and time.time() - last_loud > 0.7:
                                        ORB.user_speech = False
                                        ORB.state = "thinking"
                            ORB.broadcast_level()
                            ORB.broadcast_state()
            except Exception:
                pass
        else:
            time.sleep(0.2)


# --------------------------------------------------------------------------
# Servidor de socket
# --------------------------------------------------------------------------
def handle_client(conn):
    ORB.add_client(conn)
    f = conn.makefile("rb")
    try:
        for raw in f:
            try:
                msg = json.loads(raw.decode())
            except Exception:
                continue
            cmd = msg.get("cmd", "")
            if cmd == "toggle":
                AGY_SESSION.toggle_voice()
            elif cmd == "start":
                if not ORB.session:
                    AGY_SESSION.start_voice()
            elif cmd == "stop":
                AGY_SESSION.stop_voice()
            elif cmd == "status":
                ORB.send(conn, ORB.snapshot())
            elif cmd == "transcript":
                ORB.send(conn, {"t": "transcript", "lines": ORB.last_transcript})
            elif cmd == "pos":
                x, y = int(msg.get("x", 0)), int(msg.get("y", 0))
                ORB.save_pos(x, y)
                ORB.broadcast({"t": "pos", "x": x, "y": y})
            elif cmd == "prompt":
                AGY_SESSION.write((msg.get("text", "") + "\r").replace("\n", " "))
            elif cmd == "say":
                # Enviar locución para que la voz nativa de Gemini la diga
                text = str(msg.get("text") or "").strip()
                if text:
                    AGY_SESSION.write(f"Di en voz alta exactamente esto con tu mejor estilo de locutor DJ: {text}\r")
                ORB.send(conn, {"t": "ok", "cmd": "say"})
            elif cmd == "raw":
                AGY_SESSION.write(msg.get("data", ""))
                ORB.send(conn, {"t": "ok", "cmd": "raw"})
            elif cmd == "show_card":
                img = msg.get("image") or ""
                if img:
                    img = os.path.abspath(os.path.expanduser(img))
                    if not os.path.isfile(img):
                        img = ""
                items = msg.get("items") or []
                if not isinstance(items, list):
                    items = []
                card = {
                    "kind": "card",
                    "title": str(msg.get("title") or ""),
                    "body": str(msg.get("body") or ""),
                    "image": img,
                    "source": str(msg.get("source") or ""),
                    "url": str(msg.get("url") or img),
                    "query": str(msg.get("query") or ""),
                    "items": items[:8],
                }
                with ORB.lock:
                    ORB.media = card
                ORB.broadcast({"t": "media", "media": ORB.media})
                ORB.send(conn, {"t": "ok", "cmd": "show_card"})
            elif cmd == "open_item":
                target = str(msg.get("path") or "")
                flt = bool(msg.get("float"))
                if target:
                    cmd_args = [os.path.join(ORB_DIR, "tools/orb-agent"), "open", target]
                    if flt:
                        cmd_args.append("--float")
                    elif msg.get("external"):
                        cmd_args.append("--external")
                    subprocess.Popen(cmd_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ORB.send(conn, {"t": "ok", "cmd": "open_item"})
            elif cmd == "show_image":
                path = os.path.abspath(os.path.expanduser(msg.get("path", "")))
                if os.path.isfile(path):
                    caption = msg.get("caption") or os.path.basename(path)
                    with ORB.lock:
                        ORB.media = {
                            "kind": "card",
                            "title": caption,
                            "body": "",
                            "image": path,
                            "source": "Imagen local",
                            "url": path,
                            "query": "",
                            "items": [],
                        }
                    ORB.broadcast({"t": "media", "media": ORB.media})
                    ORB.send(conn, {"t": "ok", "cmd": "show_image", "path": path})
                else:
                    ORB.send(conn, {"t": "error", "msg": "file not found"})
            elif cmd == "hide_image":
                with ORB.lock:
                    ORB.media = None
                ORB.broadcast({"t": "media", "media": None})
                ORB.send(conn, {"t": "ok", "cmd": "hide_image"})
            elif cmd == "open_media":
                target = ""
                if ORB.media:
                    target = ORB.media.get("url") or ORB.media.get("image") or ORB.media.get("path") or ""
                if target:
                    subprocess.Popen(
                        ["hyprctl", "dispatch", "exec", f"xdg-open {json.dumps(target)}"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                ORB.send(conn, {"t": "ok", "cmd": "open_media"})
            elif cmd == "refresh_timers":
                ORB.broadcast({"t": "timers", "timers": ORB.load_active_timers()})
                ORB.send(conn, {"t": "ok", "cmd": "refresh_timers"})
            elif cmd == "list_timers":
                subprocess.Popen(
                    [os.path.join(ORB_DIR, "tools/orb-agent"), "timer", "list"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                ORB.send(conn, {"t": "ok", "cmd": "list_timers"})
            elif cmd == "debug":
                ORB.send(conn, {"t": "debug", "ready": AGY_SESSION.ready,
                                "tui": AGY_SESSION.tui[-1500:],
                                "cid": ORB.conversation_id, "note": ORB.note})
            elif cmd == "quit":
                ORB.stop_flag = True
                ORB.send(conn, {"t": "ok", "cmd": "quit"})
                break
    except Exception:
        pass
    finally:
        ORB.del_client(conn)
        try: conn.close()
        except Exception: pass


def serve():
    try:
        os.unlink(SOCK_PATH)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK_PATH)
    os.chmod(SOCK_PATH, 0o600)
    srv.listen(8)
    srv.settimeout(0.5)
    log("socket en", SOCK_PATH)
    while not ORB.stop_flag:
        try:
            conn, _ = srv.accept()
            threading.Thread(target=handle_client, args=(conn,), daemon=True).start()
        except socket.timeout:
            continue
        except OSError:
            break
    try: srv.close()
    except Exception: pass
    try: os.unlink(SOCK_PATH)
    except Exception: pass


def main():
    global AGY_SESSION
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(PID_PATH, "w") as f:
        f.write(str(os.getpid()))
    AGY_SESSION = AgySession()
    threading.Thread(target=LogTail().follow, args=(on_voice_event,), daemon=True).start()
    threading.Thread(target=proc_watch, daemon=True).start()
    threading.Thread(target=mic_meter, daemon=True).start()
    def bye(*_):
        ORB.stop_flag = True
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    try:
        serve()
    finally:
        ORB.stop_flag = True
        time.sleep(0.3)
        AGY_SESSION.shutdown()
        try: os.unlink(PID_PATH)
        except Exception: pass
        log("daemon terminado")


if __name__ == "__main__":
    main()
