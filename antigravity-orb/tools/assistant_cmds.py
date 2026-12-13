#!/usr/bin/env python3
"""
assistant_cmds.py — Capacidades de asistente personal para antigravity-orb:
  - Temporizadores (timer), alarmas (alarm) y recordatorios (remind) con systemd-run --user
    (se disparan incluso si el orbe está cerrado con Win+V)
  - Notas rápidas (note) y lista de tareas (todo) persistentes
  - Clima actual y pronóstico (weather, Open-Meteo sin API key)
  - Calculadora segura (calc), conversor de unidades (convert) y divisas (fx)
  - Estado y controles del sistema (sys: batería, RAM, disco, Wi-Fi, BT, bloqueo, wl-copy)
"""
import ast
import datetime
import gzip
import json
import math
import operator
import os
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
import wave

HOME = os.path.expanduser("~")
ORB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORB_AGENT = os.path.join(ORB_DIR, "tools", "orb-agent")
STATE_DIR = os.path.join(HOME, ".local", "state", "antigravity-orb")
TIMERS_FILE = os.path.join(STATE_DIR, "timers.json")
NOTES_FILE = os.path.join(STATE_DIR, "notes.json")
GEO_FILE = os.path.join(STATE_DIR, "geo.json")
CHIME_WAV = os.path.join(STATE_DIR, "chime.wav")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
SOCK_PATH = os.environ.get("ORB_SOCK") or os.path.join(RUNTIME, "antigravity-orb.sock")
UA = "AntigravityOrb/1.0 (+https://antigravity.google; desktop-assistant)"


def _orb_send(payload: dict) -> bool:
    if not os.path.exists(SOCK_PATH):
        return False
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.8)
        s.connect(SOCK_PATH)
        s.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode())
        s.close()
        return True
    except Exception:
        return False


def _show_card(title="", body="", source="Asistente", query="", url="", items=None):
    _orb_send({
        "cmd": "show_card",
        "title": title,
        "body": body,
        "image": "",
        "source": source,
        "url": url,
        "query": query,
        "items": items or [],
    })


def _http_json(url, timeout=6):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(300_000)
        if r.headers.get("Content-Encoding", "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8", "replace"))


def _read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Sonido de alarma/temporizador (chime sintetizado limpio, sin dependencias)
# ---------------------------------------------------------------------------
def _ensure_chime_wav():
    if os.path.isfile(CHIME_WAV) and os.path.getsize(CHIME_WAV) > 1000:
        return CHIME_WAV
    os.makedirs(STATE_DIR, exist_ok=True)
    sr = 24000
    notes = [(587.33, 0.16), (783.99, 0.16), (1174.66, 0.34), (0.0, 0.20)]
    samples = []
    for freq, dur in notes:
        n = int(sr * dur)
        for i in range(n):
            if freq <= 0:
                samples.append(0)
                continue
            t = i / sr
            env = min(1.0, i / (sr * 0.015)) * math.exp(-t * 4.5)
            val = (0.65 * math.sin(2 * math.pi * freq * t)
                   + 0.25 * math.sin(2 * math.pi * freq * 2 * t)
                   + 0.10 * math.sin(2 * math.pi * freq * 3 * t))
            samples.append(int(max(-32767, min(32767, val * env * 22000))))
    with wave.open(CHIME_WAV, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return CHIME_WAV


def _play_chime(repeats=2):
    wav = _ensure_chime_wav()
    player = None
    if shutil.which("pw-play"):
        player = ["pw-play", wav]
    elif shutil.which("paplay"):
        player = ["paplay", wav]
    elif shutil.which("mpv"):
        player = ["mpv", "--no-video", "--no-terminal", wav]
    if not player:
        return
    for _ in range(repeats):
        try:
            subprocess.run(player, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4)
        except Exception:
            break


# ---------------------------------------------------------------------------
# Temporizadores, Alarmas y Recordatorios (systemd-run --user)
# ---------------------------------------------------------------------------
def _load_timers():
    now = time.time()
    data = _read_json(TIMERS_FILE, [])
    # Limpiar expirados antiguos (> 60s)
    alive = [t for t in data if t.get("fire_at", 0) > now - 60]
    if len(alive) != len(data):
        _write_json(TIMERS_FILE, alive)
    return alive


def _save_timers(items):
    _write_json(TIMERS_FILE, items)
    _orb_send({"cmd": "refresh_timers"})


def _parse_duration(text: str):
    """Devuelve segundos (int) a partir de expresiones como '5m', '1h 30m', '45 segundos', 'media hora'."""
    s = text.strip().lower()
    if "media hora" in s:
        return 1800
    if "cuarto de hora" in s:
        return 900
    s = s.replace(",", ".")
    total = 0.0
    found = False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hora|horas|m|min|mins|minuto|minutos|s|sec|secs|seg|segs|segundo|segundos)\b", s):
        found = True
        v = float(num)
        if unit.startswith("h"):
            total += v * 3600
        elif unit.startswith("m"):
            total += v * 60
        else:
            total += v
    if found and total > 0:
        return max(1, int(round(total)))
    # Número suelto: asumir minutos si <= 180, o segundos si explícito
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", s)
    if m:
        return max(1, int(round(float(m.group(1)) * 60)))
    return None


def _parse_clock_time(text: str):
    """Devuelve datetime local futuro para expresiones como '7:30', '7:30 am', '6 pm', '18:45'."""
    s = text.strip().lower()
    s = re.sub(r"^(?:a\s+las?|las?)\s+", "", s).strip()
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?$", s)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2) or 0)
    ss = int(m.group(3) or 0)
    ampm = (m.group(4) or "").replace(".", "")
    if ampm == "pm" and hh < 12:
        hh += 12
    elif ampm == "am" and hh == 12:
        hh = 0
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None
    now = datetime.datetime.now()
    target = now.replace(hour=hh, minute=mm, second=ss, microsecond=0)
    if target <= now + datetime.timedelta(seconds=2):
        target += datetime.timedelta(days=1)
    return target


def _fmt_remaining(sec):
    sec = max(0, int(round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:d}h {m:02d}m {s:02d}s"
    if m > 0:
        return f"{m:d}m {s:02d}s"
    return f"{s:d}s"


def _schedule_unit(entry):
    unit = entry["unit"]
    delay = max(1, int(round(entry["fire_at"] - time.time())))
    cmd = [
        "systemd-run", "--user", "--quiet",
        f"--unit={unit}",
        f"--description=Antigravity Orb {entry['kind']}: {entry['label']}",
        "--timer-property=AccuracySec=1s",
    ]
    if entry["kind"] == "alarm":
        dt_str = datetime.datetime.fromtimestamp(entry["fire_at"]).strftime("%Y-%m-%d %H:%M:%S")
        cmd.append(f"--on-calendar={dt_str}")
    else:
        cmd.append(f"--on-active={delay}s")
    cmd.extend(["--", ORB_AGENT, "_fire", entry["id"]])
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0, res.stderr.strip()


def _cancel_unit(unit):
    if not unit:
        return
    subprocess.run(["systemctl", "--user", "stop", f"{unit}.timer", f"{unit}.service"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["systemctl", "--user", "reset-failed", f"{unit}.timer", f"{unit}.service"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _list_timers_card(kind_filter=None):
    now = time.time()
    items = [t for t in _load_timers() if t.get("fire_at", 0) > now]
    if kind_filter:
        items = [t for t in items if t.get("kind") == kind_filter]
    items.sort(key=lambda t: t["fire_at"])
    titles = {"timer": "Temporizadores activos", "alarm": "Alarmas activas", "reminder": "Recordatorios activos"}
    title = titles.get(kind_filter, "Alarmas y temporizadores")
    if not items:
        msg = f"No hay {title.lower()}."
        print(msg)
        _show_card(title=title, body=msg, source="Reloj")
        return
    lines = []
    for i, t in enumerate(items, 1):
        ico = {"alarm": "⏰", "timer": "⏱️", "reminder": "🔔"}.get(t["kind"], "⏱️")
        when = datetime.datetime.fromtimestamp(t["fire_at"]).strftime("%H:%M:%S")
        rem = _fmt_remaining(t["fire_at"] - now)
        lbl = f" — {t['label']}" if t.get("label") else ""
        line = f"{i}. {ico} {when} (en {rem}){lbl}  [id: {t['id']}]"
        lines.append(line)
        print(line)
    _show_card(title=title, body="\n".join(lines), source="Reloj · systemd")


def cmd_timer(args):
    act = args.action
    rest = args.params
    if act == "list":
        _list_timers_card("timer")
        return
    if act == "cancel":
        _cancel_timers(rest[0] if rest else "all", kind_filter="timer")
        return
    if act == "set":
        if not rest:
            print("Indica una duración (ej: 5m, 30s, 1h30m).", file=sys.stderr)
            sys.exit(1)
        # Separar duración y etiqueta opcional
        dur = None
        label = ""
        for split_i in range(min(len(rest), 4), 0, -1):
            d = _parse_duration(" ".join(rest[:split_i]))
            if d is not None:
                dur = d
                label = " ".join(rest[split_i:]).strip()
                break
        if dur is None:
            print(f"No entendí la duración: {' '.join(rest)}", file=sys.stderr)
            sys.exit(1)
        tid = uuid.uuid4().hex[:6]
        fire_at = time.time() + dur
        entry = {
            "id": tid, "kind": "timer", "label": label or "Temporizador",
            "created_at": time.time(), "fire_at": fire_at,
            "unit": f"antigravity-orb-t-{tid}",
        }
        ok, err = _schedule_unit(entry)
        if not ok:
            print(f"Error programando temporizador: {err}", file=sys.stderr)
            sys.exit(1)
        timers = _load_timers()
        timers.append(entry)
        _save_timers(timers)
        when = datetime.datetime.fromtimestamp(fire_at).strftime("%H:%M:%S")
        msg = f"⏱️ {entry['label']} — suena en {_fmt_remaining(dur)} (a las {when})"
        print(f"{msg} [id: {tid}]")
        _show_card(title="Temporizador iniciado", body=msg, source="Reloj · systemd")
        return
    print(f"Acción timer desconocida: {act}", file=sys.stderr)
    sys.exit(1)


def cmd_alarm(args):
    act = args.action
    rest = args.params
    if act == "list":
        _list_timers_card("alarm")
        return
    if act == "cancel":
        _cancel_timers(rest[0] if rest else "all", kind_filter="alarm")
        return
    if act == "set":
        if not rest:
            print("Indica una hora (ej: 07:30, 6:45 pm, 18:00).", file=sys.stderr)
            sys.exit(1)
        dt = None
        label = ""
        for split_i in range(min(len(rest), 3), 0, -1):
            cand = _parse_clock_time(" ".join(rest[:split_i]))
            if cand is not None:
                dt = cand
                label = " ".join(rest[split_i:]).strip()
                break
        if dt is None:
            print(f"No entendí la hora: {' '.join(rest)}", file=sys.stderr)
            sys.exit(1)
        tid = uuid.uuid4().hex[:6]
        fire_at = dt.timestamp()
        entry = {
            "id": tid, "kind": "alarm", "label": label or "Alarma",
            "created_at": time.time(), "fire_at": fire_at,
            "unit": f"antigravity-orb-a-{tid}",
        }
        ok, err = _schedule_unit(entry)
        if not ok:
            print(f"Error programando alarma: {err}", file=sys.stderr)
            sys.exit(1)
        timers = _load_timers()
        timers.append(entry)
        _save_timers(timers)
        day_txt = "hoy" if dt.date() == datetime.date.today() else "mañana"
        msg = f"⏰ {entry['label']} — {day_txt} a las {dt.strftime('%H:%M')} (en {_fmt_remaining(fire_at - time.time())})"
        print(f"{msg} [id: {tid}]")
        _show_card(title="Alarma programada", body=msg, source="Reloj · systemd")
        return
    print(f"Acción alarm desconocida: {act}", file=sys.stderr)
    sys.exit(1)


def cmd_remind(args):
    act = args.action
    rest = args.params
    if act == "list":
        _list_timers_card("reminder")
        return
    if act == "cancel":
        _cancel_timers(rest[0] if rest else "all", kind_filter="reminder")
        return
    if act == "set":
        if not rest:
            print("Uso: remind set <tiempo_o_hora> <mensaje>", file=sys.stderr)
            sys.exit(1)
        fire_at = None
        label = ""
        for split_i in range(min(len(rest), 3), 0, -1):
            chunk = " ".join(rest[:split_i])
            d = _parse_duration(chunk)
            if d is not None:
                fire_at = time.time() + d
                label = " ".join(rest[split_i:]).strip()
                break
            dt = _parse_clock_time(chunk)
            if dt is not None:
                fire_at = dt.timestamp()
                label = " ".join(rest[split_i:]).strip()
                break
        if fire_at is None:
            print(f"No entendí cuándo recordar: {' '.join(rest)}", file=sys.stderr)
            sys.exit(1)
        tid = uuid.uuid4().hex[:6]
        entry = {
            "id": tid, "kind": "reminder", "label": label or "Recordatorio",
            "created_at": time.time(), "fire_at": fire_at,
            "unit": f"antigravity-orb-r-{tid}",
        }
        ok, err = _schedule_unit(entry)
        if not ok:
            print(f"Error programando recordatorio: {err}", file=sys.stderr)
            sys.exit(1)
        timers = _load_timers()
        timers.append(entry)
        _save_timers(timers)
        dt = datetime.datetime.fromtimestamp(fire_at)
        msg = f"🔔 {entry['label']} — a las {dt.strftime('%H:%M')} (en {_fmt_remaining(fire_at - time.time())})"
        print(f"{msg} [id: {tid}]")
        _show_card(title="Recordatorio guardado", body=msg, source="Recordatorios · systemd")
        return
    print(f"Acción remind desconocida: {act}", file=sys.stderr)
    sys.exit(1)


def _cancel_timers(target, kind_filter=None):
    timers = _load_timers()
    kept = []
    removed = []
    t_low = (target or "all").strip().lower()
    matching = [t for t in timers if (not kind_filter or t.get("kind") == kind_filter)]
    matching.sort(key=lambda t: t["fire_at"])
    idx_target = None
    if re.fullmatch(r"#?(\d+)", t_low):
        idx_target = int(t_low.lstrip("#")) - 1

    target_id = matching[idx_target]["id"] if (idx_target is not None and 0 <= idx_target < len(matching)) else None
    for t in timers:
        match_kind = (not kind_filter or t.get("kind") == kind_filter)
        if match_kind and (
            t_low in ("all", "todo", "todos", "todas")
            or t["id"] == t_low
            or (target_id and t["id"] == target_id)
            or (t_low in (t.get("label") or "").lower())
        ):
            _cancel_unit(t.get("unit"))
            removed.append(t)
        else:
            kept.append(t)
    _save_timers(kept)
    if removed:
        msg = f"Cancelados ({len(removed)}): " + ", ".join(r.get("label") or r["id"] for r in removed)
        print(msg)
        _show_card(title="Cancelado", body=msg, source="Reloj")
    else:
        print("No había nada coincidente para cancelar.")


def cmd_fire(args):
    tid = args.id
    timers = _load_timers()
    entry = next((t for t in timers if t.get("id") == tid), None)
    kept = [t for t in timers if t.get("id") != tid]
    _save_timers(kept)

    kind = (entry or {}).get("kind", "timer")
    label = (entry or {}).get("label", "Tiempo cumplido")
    title = {"alarm": "⏰ ¡Alarma!", "timer": "⏱️ ¡Temporizador terminado!", "reminder": "🔔 Recordatorio"}.get(kind, "⏰ Aviso")
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    body = f"{label}\nHora: {now_str}"

    if shutil.which("notify-send"):
        subprocess.Popen(
            ["notify-send", "-u", "critical", "-a", "Antigravity Orb", "-i", "alarm-symbolic", title, label],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    _show_card(title=title, body=body, source="Reloj")
    _play_chime(repeats=3 if kind == "alarm" else 2)


# ---------------------------------------------------------------------------
# Notas rápidas y Lista de tareas sincronizada con Dynamic Island
# ---------------------------------------------------------------------------
ISLAND_STATE_FILE = os.path.join(HOME, ".local", "share", "quickshell", "island", "state.json")
MACOS_QS = os.path.join(HOME, ".config", "quickshell", "macos")


def _load_notes():
    d = _read_json(NOTES_FILE, {"notes": []})
    d.setdefault("notes", [])
    return d


def _load_island_state():
    d = _read_json(ISLAND_STATE_FILE, {
        "waterDateKey": datetime.date.today().isoformat(),
        "waterMl": 0, "waterGoalMl": 1500, "waterReminderOn": False,
        "waterIntervalMin": 45, "waterHourly": {},
        "todos": [], "shelfItems": [], "statusRingMode": "battery",
    })
    if not isinstance(d.get("todos"), list):
        d["todos"] = []
    return d


def _save_island_state(d):
    _write_json(ISLAND_STATE_FILE, d)
    if shutil.which("qs"):
        subprocess.Popen(
            ["qs", "ipc", "-p", MACOS_QS, "call", "island", "reloadState"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )


def cmd_note(args):
    data = _load_notes()
    act = args.action
    rest = " ".join(args.params).strip()

    if act == "add":
        if not rest:
            sys.exit(1)
        data["notes"].append({"text": rest, "ts": time.time()})
        _write_json(NOTES_FILE, data)
        print(f"Nota #{len(data['notes'])} guardada: {rest}")
        _show_card(title="Nota guardada", body=f"📝 {rest}", source="Notas")
    elif act == "del":
        if rest.lower() in ("all", "todas"):
            data["notes"] = []
        elif rest.lstrip("#").isdigit():
            idx = int(rest.lstrip("#")) - 1
            if 0 <= idx < len(data["notes"]):
                data["notes"].pop(idx)
        _write_json(NOTES_FILE, data)
        print("Nota eliminada.")
        cmd_note(argparse.Namespace(action="list", params=[]))
    else:
        if not data["notes"]:
            print("No tienes notas guardadas.")
            _show_card(title="Notas rápidas", body="No tienes notas guardadas.", source="Notas")
            return
        lines = []
        for i, n in enumerate(data["notes"], 1):
            ts = datetime.datetime.fromtimestamp(n["ts"]).strftime("%d/%m %H:%M")
            ln = f"{i}. {n['text']}  ({ts})"
            lines.append(ln)
            print(ln)
        _show_card(title="Notas rápidas", body="\n".join(lines), source="Notas")


def cmd_todo(args):
    st = _load_island_state()
    todos = st["todos"]
    act = args.action
    rest = " ".join(args.params).strip()
    due = getattr(args, "due", "") or ""

    if act == "add":
        if not rest:
            sys.exit(1)
        item = {"id": int(time.time() * 1000), "text": rest, "done": False}
        if due.strip():
            item["due"] = due.strip()
        todos.append(item)
        _save_island_state(st)
        print(f"Tarea #{len(todos)} añadida a la Isla: {rest}" + (f" (límite: {due.strip()})" if due.strip() else ""))
    elif act == "done":
        if rest.lstrip("#").isdigit():
            idx = int(rest.lstrip("#")) - 1
            if 0 <= idx < len(todos):
                todos[idx]["done"] = not todos[idx].get("done", False)
                _save_island_state(st)
                print(f"Tarea #{idx+1} actualizada en la Isla.")
    elif act == "del":
        if rest.lstrip("#").isdigit():
            idx = int(rest.lstrip("#")) - 1
            if 0 <= idx < len(todos):
                todos.pop(idx)
                _save_island_state(st)
                print(f"Tarea #{idx+1} eliminada de la Isla.")
    elif act == "clear":
        st["todos"] = [t for t in todos if not t.get("done")]
        todos = st["todos"]
        _save_island_state(st)
        print("Tareas completadas limpiadas en la Isla.")

    if not todos:
        print("Lista de tareas en la Isla vacía.")
        _show_card(title="Tareas · Isla", body="No hay tareas pendientes.", source="Dynamic Island")
        return
    lines = []
    for i, t in enumerate(todos, 1):
        box = "☑" if t.get("done") else "☐"
        dtxt = f"  [límite: {t['due']}]" if t.get("due") else ""
        ln = f"{i}. {box} {t['text']}{dtxt}"
        lines.append(ln)
        print(ln)
    _show_card(title="Tareas · Isla", body="\n".join(lines), source="Dynamic Island")


# ---------------------------------------------------------------------------
# Análisis rápido de repositorios (GitHub / GitLab desde portapapeles o URL)
# ---------------------------------------------------------------------------
def cmd_repo(args):
    target = " ".join(args.target).strip()
    if not target or target.lower() in ("clipboard", "portapapeles", "clip"):
        if shutil.which("wl-paste"):
            val = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True).stdout.strip()
            m = re.search(r"https?://[^\s<>\"']+", val)
            target = m.group(0) if m else val
    m = re.search(r"github\.com/([^/\s]+)/([^/\s#?]+)", target, re.I)
    if not m:
        print(f"No encontré una URL válida de repositorio GitHub en: {target}", file=sys.stderr)
        sys.exit(1)
    owner, repo = m.group(1), m.group(2).removesuffix(".git")
    try:
        meta = _http_json(f"https://api.github.com/repos/{owner}/{repo}", timeout=7)
    except Exception as e:
        print(f"Error consultando GitHub API: {e}", file=sys.stderr)
        sys.exit(1)

    branch = meta.get("default_branch") or "main"
    readme = ""
    for fname in ("README.md", "readme.md", "README.rst", "README"):
        try:
            req = urllib.request.Request(
                f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{fname}",
                headers={"User-Agent": UA, "Accept-Encoding": "gzip"},
            )
            with urllib.request.urlopen(req, timeout=6) as r:
                raw = r.read(120_000)
                if r.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                readme = raw.decode("utf-8", "replace")
                break
        except Exception:
            continue

    tree_files = []
    try:
        contents = _http_json(f"https://api.github.com/repos/{owner}/{repo}/contents", timeout=6)
        if isinstance(contents, list):
            tree_files = [c.get("name", "") for c in contents[:40]]
    except Exception:
        pass

    print(f"REPO: {meta.get('full_name', owner + '/' + repo)}")
    print(f"URL: {meta.get('html_url', target)}")
    print(f"DESCRIPCION: {meta.get('description') or 'Sin descripción'}")
    print(f"LENGUAJE: {meta.get('language') or '?'} | ESTRELLAS: {meta.get('stargazers_count', 0)} | LICENCIA: {(meta.get('license') or {}).get('spdx_id', '?')}")
    if meta.get("topics"):
        print(f"TOPICS: {', '.join(meta['topics'][:10])}")
    if tree_files:
        print(f"ARCHIVOS RAIZ: {', '.join(tree_files)}")
    print("README:")
    print(readme[:3000])


# ---------------------------------------------------------------------------
# Clima (Open-Meteo, sin API key, ultrarrápido con gzip)
# ---------------------------------------------------------------------------
WMO_ES = {
    0: ("☀️", "Despejado"), 1: ("🌤️", "Mayormente despejado"),
    2: ("⛅", "Parcialmente nublado"), 3: ("☁️", "Nublado"),
    45: ("🌫️", "Niebla"), 48: ("🌫️", "Niebla con escarcha"),
    51: ("🌦️", "Llovizna ligera"), 53: ("🌦️", "Llovizna moderada"), 55: ("🌧️", "Llovizna intensa"),
    61: ("🌧️", "Lluvia ligera"), 63: ("🌧️", "Lluvia moderada"), 65: ("🌧️", "Lluvia fuerte"),
    71: ("❄️", "Nieve ligera"), 73: ("❄️", "Nieve moderada"), 75: ("❄️", "Nieve intensa"),
    80: ("🌦️", "Chubascos ligeros"), 81: ("🌧️", "Chubascos moderados"), 82: ("⛈️", "Chubascos fuertes"),
    95: ("⛈️", "Tormenta eléctrica"), 96: ("⛈️", "Tormenta con granizo"), 99: ("⛈️", "Tormenta fuerte con granizo"),
}


def _detect_geo():
    cached = _read_json(GEO_FILE, {})
    if cached and (time.time() - cached.get("ts", 0)) < 21600:
        return cached
    try:
        d = _http_json("https://ipinfo.io/json", timeout=4)
        lat, lon = [float(x) for x in d["loc"].split(",")]
        info = {"city": d.get("city", "Tu ubicación"), "country": d.get("country", ""), "lat": lat, "lon": lon, "ts": time.time()}
        _write_json(GEO_FILE, info)
        return info
    except Exception:
        return None


def cmd_weather(args):
    city = " ".join(args.city).strip()
    if city:
        geo = _http_json(
            "https://geocoding-api.open-meteo.com/v1/search?name="
            + urllib.parse.quote(city) + "&count=1&language=es&format=json",
            timeout=6,
        )
        res = (geo.get("results") or [])
        if not res:
            print(f"No encontré la ciudad: {city}", file=sys.stderr)
            sys.exit(1)
        g = res[0]
        loc_name = f"{g.get('name', city)}, {g.get('country', '')}".strip(", ")
        lat, lon = g["latitude"], g["longitude"]
    else:
        g = _detect_geo()
        if not g:
            print("No pude detectar tu ubicación; dime la ciudad.", file=sys.stderr)
            sys.exit(1)
        loc_name = f"{g['city']}, {g['country']}".strip(", ")
        lat, lon = g["lat"], g["lon"]

    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation_probability"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone=auto&forecast_days=1"
    )
    w = _http_json(url, timeout=6)
    cur = w.get("current") or {}
    day = w.get("daily") or {}
    ico, desc = WMO_ES.get(cur.get("weather_code", -1), ("🌡️", "Variable"))
    temp = cur.get("temperature_2m", "?")
    feels = cur.get("apparent_temperature", "?")
    hum = cur.get("relative_humidity_2m", "?")
    wind = cur.get("wind_speed_10m", "?")
    tmin = (day.get("temperature_2m_min") or ["?"])[0]
    tmax = (day.get("temperature_2m_max") or ["?"])[0]
    rain = (day.get("precipitation_probability_max") or [cur.get("precipitation_probability", "?")])[0]

    body = (
        f"{ico} {temp}°C — {desc}\n"
        f"Sensación: {feels}°C · Mín {tmin}° / Máx {tmax}°\n"
        f"Humedad: {hum}% · Viento: {wind} km/h · Prob. lluvia: {rain}%"
    )
    print(f"Clima en {loc_name}:\n{body}")
    _show_card(title=f"Clima · {loc_name}", body=body, source="Open-Meteo")


# ---------------------------------------------------------------------------
# Calculadora, Conversor de Unidades y Divisas
# ---------------------------------------------------------------------------
_SAFE_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
}
_SAFE_FUNCS = {
    "sqrt": math.sqrt, "abs": abs, "round": round, "sin": math.sin, "cos": math.cos,
    "tan": math.tan, "log": math.log10, "ln": math.log, "pow": pow, "floor": math.floor, "ceil": math.ceil,
}
_SAFE_CONSTS = {"pi": math.pi, "e": math.e}


def _eval_math(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id.lower() in _SAFE_CONSTS:
        return _SAFE_CONSTS[node.id.lower()]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_eval_math(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_eval_math(node.left), _eval_math(node.right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.lower() if False else (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.lower() in _SAFE_FUNCS
    ):
        fn = _SAFE_FUNCS[node.func.id.lower()]
        return fn(*[_eval_math(a) for a in node.args])
    raise ValueError("Expresión no permitida")


def cmd_calc(args):
    raw = " ".join(args.expr).strip()
    expr = raw.replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", ".")
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*(?:de|of)\s*(\d+(?:\.\d+)?)", r"(\1/100)*\2", expr, flags=re.I)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_math(tree.body)
        res_str = f"{val:,.6f}".rstrip("0").rstrip(".") if isinstance(val, float) else f"{val:,}"
    except Exception as e:
        print(f"No pude calcular '{raw}': {e}", file=sys.stderr)
        sys.exit(1)
    print(f"{raw} = {res_str}")
    _show_card(title=f"= {res_str}", body=raw, source="Calculadora")


def cmd_convert(args):
    val = float(args.value.replace(",", "."))
    u1 = args.src.lower().strip()
    u2 = args.dst.lower().strip()

    # Temperatura
    temp_map = {"c": "c", "°c": "c", "celsius": "c", "f": "f", "°f": "f", "fahrenheit": "f", "k": "k", "kelvin": "k"}
    if u1 in temp_map and u2 in temp_map:
        a, b = temp_map[u1], temp_map[u2]
        c = val if a == "c" else ((val - 32) * 5 / 9 if a == "f" else val - 273.15)
        out = c if b == "c" else (c * 9 / 5 + 32 if b == "f" else c + 273.15)
        txt = f"{val:g} °{a.upper()} = {out:.2f} °{b.upper()}"
        print(txt)
        _show_card(title=f"{out:.2f} °{b.upper()}", body=txt, source="Conversor")
        return

    groups = [
        {"m": 1.0, "km": 1000.0, "cm": 0.01, "mm": 0.001, "mi": 1609.344, "millas": 1609.344, "ft": 0.3048, "pies": 0.3048, "in": 0.0254, "pulgadas": 0.0254, "yd": 0.9144},
        {"kg": 1.0, "g": 0.001, "mg": 1e-6, "lb": 0.45359237, "libras": 0.45359237, "oz": 0.0283495, "t": 1000.0},
        {"l": 1.0, "litros": 1.0, "ml": 0.001, "gal": 3.785411784, "galones": 3.785411784},
        {"b": 1.0, "kb": 1024.0, "mb": 1024.0**2, "gb": 1024.0**3, "tb": 1024.0**4},
        {"kmh": 1.0, "km/h": 1.0, "mph": 1.609344, "m/s": 3.6, "ms": 3.6},
    ]
    for grp in groups:
        if u1 in grp and u2 in grp:
            out = val * grp[u1] / grp[u2]
            txt = f"{val:g} {args.src} = {out:,.4f}".rstrip("0").rstrip(".") + f" {args.dst}"
            print(txt)
            _show_card(title=txt.split(" = ", 1)[1], body=txt, source="Conversor")
            return
    print(f"No sé convertir de {args.src} a {args.dst}.", file=sys.stderr)
    sys.exit(1)


def cmd_fx(args):
    amt = float(args.amount.replace(",", "."))
    src = args.src.upper().strip()
    dst = args.dst.upper().strip()
    cache_path = os.path.join(RUNTIME, f"antigravity-orb-fx-{src}.json")
    data = _read_json(cache_path, {})
    if not data or (time.time() - data.get("_ts", 0)) > 7200:
        data = _http_json(f"https://open.er-api.com/v6/latest/{urllib.parse.quote(src)}", timeout=6)
        data["_ts"] = time.time()
        _write_json(cache_path, data)
    rates = data.get("rates") or {}
    if dst not in rates:
        print(f"Divisa no encontrada: {dst}", file=sys.stderr)
        sys.exit(1)
    rate = rates[dst]
    out = amt * rate
    out_fmt = f"{out:,.2f}"
    body = f"{amt:,.2f} {src} = {out_fmt} {dst}\nTasa: 1 {src} = {rate:,.4f} {dst}"
    print(body)
    _show_card(title=f"{out_fmt} {dst}", body=body, source="Divisas · ER-API")


# ---------------------------------------------------------------------------
# Estado y controles del sistema
# ---------------------------------------------------------------------------
def cmd_sys(args):
    act = args.action
    rest = args.params

    if act == "time":
        now = datetime.datetime.now()
        dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
        meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
        fecha = f"{dias[now.weekday()].capitalize()}, {now.day} de {meses[now.month - 1]} de {now.year}"
        hora = now.strftime("%H:%M")
        active = [t for t in _load_timers() if t.get("fire_at", 0) > time.time()]
        extra = f"\nActivos: {len(active)} alarma(s)/temporizador(es)" if active else ""
        print(f"{hora} — {fecha}{extra}")
        _show_card(title=hora, body=f"{fecha}{extra}", source="Reloj")
        return

    if act == "status":
        lines = []
        # Batería
        bat_cap = "/sys/class/power_supply/BAT1/capacity"
        bat_st = "/sys/class/power_supply/BAT1/status"
        if os.path.isfile(bat_cap):
            cap = open(bat_cap).read().strip()
            st = open(bat_st).read().strip() if os.path.isfile(bat_st) else ""
            lines.append(f"🔋 Batería: {cap}% ({st})")
        # RAM
        try:
            mem = {}
            for ln in open("/proc/meminfo"):
                k, v = ln.split(":", 1)
                mem[k] = int(v.strip().split()[0])
            used_gb = (mem["MemTotal"] - mem["MemAvailable"]) / 1048576
            tot_gb = mem["MemTotal"] / 1048576
            lines.append(f"🧠 RAM: {used_gb:.1f} / {tot_gb:.1f} GB")
        except Exception:
            pass
        # Disco /
        try:
            du = shutil.disk_usage(HOME)
            lines.append(f"💾 Disco: {(du.total - du.free)/1e9:.0f} / {du.total/1e9:.0f} GB ({du.free/1e9:.0f} GB libres)")
        except Exception:
            pass
        # Wi-Fi
        if shutil.which("nmcli"):
            r = subprocess.run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"], capture_output=True, text=True)
            ssid = next((ln.split(":", 1)[1] for ln in r.stdout.splitlines() if ln.startswith("yes:")), "")
            lines.append(f"📶 Wi-Fi: {ssid or 'Desconectado'}")
        # Volumen
        if shutil.which("wpctl"):
            v = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True).stdout.strip()
            lines.append(f"🔊 Audio: {v}")
        body = "\n".join(lines)
        print(body)
        _show_card(title="Estado del sistema", body=body, source="Sistema")
        return

    if act == "copy":
        txt = " ".join(rest)
        if not txt:
            sys.exit(1)
        subprocess.run(["wl-copy"], input=txt, text=True, check=False)
        print(f"Copiado al portapapeles ({len(txt)} caracteres).")
        return

    if act == "lock":
        subprocess.Popen(["bash", os.path.expanduser("~/.config/hypr/scripts/macos_lock.sh")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        print("Pantalla bloqueada.")
        return

    if act == "wifi":
        st = (rest[0] if rest else "status").lower()
        if st in ("on", "activar", "encender"):
            subprocess.run(["nmcli", "radio", "wifi", "on"], check=False)
            print("Wi-Fi activado.")
        elif st in ("off", "desactivar", "apagar"):
            subprocess.run(["nmcli", "radio", "wifi", "off"], check=False)
            print("Wi-Fi desactivado.")
        else:
            r = subprocess.run(["nmcli", "radio", "wifi"], capture_output=True, text=True)
            print("Wi-Fi:", r.stdout.strip())
        return

    if act == "bt":
        st = (rest[0] if rest else "status").lower()
        if st in ("on", "activar", "encender"):
            subprocess.run(["bluetoothctl", "power", "on"], capture_output=True)
            print("Bluetooth activado.")
        elif st in ("off", "desactivar", "apagar"):
            subprocess.run(["bluetoothctl", "power", "off"], capture_output=True)
            print("Bluetooth desactivado.")
        else:
            r = subprocess.run(["bluetoothctl", "show"], capture_output=True, text=True)
            pw = next((ln.strip() for ln in r.stdout.splitlines() if "Powered:" in ln), "Bluetooth: ?")
            print(pw)
        return

    if act == "power":
        mode = (rest[0] if rest else "").lower()
        power_sh = os.path.join(ORB_DIR, "tools", "power.sh")
        if mode not in ("off", "poweroff", "shutdown", "apagar", "reboot", "restart", "reiniciar", "suspend", "sleep", "suspender"):
            print("Uso: sys power <off|reboot|suspend>", file=sys.stderr)
            sys.exit(1)
        subprocess.Popen(["bash", power_sh, mode], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        print(f"Ejecutando acción de energía: {mode}")
        return

    print(f"Acción sys desconocida: {act}", file=sys.stderr)
    sys.exit(1)
