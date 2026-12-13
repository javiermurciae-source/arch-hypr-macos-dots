---
name: desktop-agent
description: >-
  Control the user's Hyprland Linux desktop by voice or text: launch apps, switch
  workspaces and focus windows, control music/audio/brightness, find files and
  latest recordings/screenshots at maximum speed using fd + fzf, open videos or
  files (normal or floating), and display floating image previews directly in the
  Antigravity Orb overlay. Use whenever the user asks to open apps, move around
  the desktop, play/control music, find or open files/videos/images, or show a
  floating image/video preview.
---

# Desktop Agent (`orb-agent`)

Tool path: `__USER_HOME__/antigravity-orb/tools/orb-agent`

Every `find` and `latest` invocation automatically stores its ordered results so a follow-up like *"ábrelo"*, *"muéstralo flotante"*, or *"abre el segundo"* can immediately pass `#1`, `#2`, etc.

## 1. Rich Floating Cards, People/Info & Clipboard Web Summaries
- **"¿Quién es X?" / "¿Qué es X?"** (fetches Wikipedia summary + portrait and displays floating glass card immediately):
  `orb-agent who "Ryan Gosling" --question "¿Quién es Ryan Gosling?"`
- **"Resume esta web del portapapeles"** (reads URL or text from `wl-paste`, extracts title, `og:image`, and clean text):
  1. `orb-agent fetch clipboard` (or `orb-agent fetch "https://..."` or `orb-agent clipboard`)
  2. Summarize concisely and display it in the floating glass card:
     `orb-agent card --title "<title>" --body "<concise summary>" --image "<og:image if present>" --source "<domain>" --url "<url>"`
- **Hide the floating card**:
  `orb-agent hide-card`

## 2. Fast File & Media Search (`fd` + `fzf`)
- Fuzzy search across `$HOME`:
  `orb-agent find "<query>"`
- Filter by type (`video`, `image`, `audio`, `doc`, `dir`) or folder:
  `orb-agent find "<query>" --type video --limit 8`
  `orb-agent find "<query>" --dir ~/Proyectos`
- Find the newest recording, video, screenshot, image, audio, or download:
  - Last screen recording (`~/.cache/gsr_last_saved` + `~/Vídeos/Grabaciones`):
    `orb-agent latest recording`
  - Last video / screenshot / image / audio / download:
    `orb-agent latest video`
    `orb-agent latest screenshot`
    `orb-agent latest image`
    `orb-agent latest audio`
    `orb-agent latest download`

## 2. Opening Files & Floating Previews
- Open exact path, `#N` from last search, or direct fuzzy query:
  `orb-agent open "#1"`
  `orb-agent open "/path/to/file.mp4"`
- Open a **floating pinned video** window (`mpv` floating + pinned in Hyprland):
  `orb-agent open "#1" --float`
- Show a **floating image preview** directly on the orb overlay:
  `orb-agent show-image "#1"`
  `orb-agent show-image latest`
  `orb-agent show-image "<query>"`
- Hide the floating image preview:
  `orb-agent hide-image`
- Force opening an image in an external app instead of the floating overlay:
  `orb-agent open "#1" --external`

## 3. Launching Apps
- Fuzzy-matches `.desktop` launchers and `$PATH` (with Spanish aliases like *navegador*, *archivos*, *terminal*, *calculadora*, *ajustes*):
  `orb-agent app "firefox"`
  `orb-agent app "calculadora"`

## 4. Hyprland Desktop & Window Navigation
- Switch workspace (`1`..`10`, `next`, `prev`, `previous`, `special`):
  `orb-agent desk ws 2`
  `orb-agent desk ws next`
  `orb-agent desk ws special`
- List open windows:
  `orb-agent desk windows`
- Focus an open window via `fzf` fuzzy match:
  `orb-agent desk focus "firefox"`
- Move active window (or matched window) to workspace N:
  `orb-agent desk move 3`
  `orb-agent desk move 3 "kitty"`
- Window actions:
  `orb-agent desk float` / `fullscreen` / `close` / `minimize` / `restore`
- Volume & brightness:
  `orb-agent desk vol up` / `down` / `mute` / `60%`
  `orb-agent desk bright up` / `down` / `70%`
- Screenshot & screen recording:
  `orb-agent desk screenshot output` (or `region` / `window`)
  `orb-agent desk record screen` (or `region` — toggles start/stop)

## 5. Music & Audio Playback
- **Play any song or artist immediately in YouTube Music** (auto-launches YouTube Music with local API if closed, resolves `videoId` instantly, jumps to it in queue, and starts playback):
  `orb-agent music play "<song or artist>"`
  - Ejemplos por voz: *"reproduce Suzuki de Fuerza Regida"*, *"pon Calocha"*, *"pon Dani Flow"*, *"reproduce Canserbero Épico"*.
  - Si una búsqueda informal o coloquial no arroja el título exacto, busca el tema/artista real y ejecuta `orb-agent music play "<artista> <tema>"`.
- Control active MPRIS player (YouTube Music / Chromium / Firefox / Spotify):
  `orb-agent music status`
  `orb-agent music toggle` / `play` / `pause` / `next` / `prev` / `stop`
- Play a local audio file via `fd` + `fzf` (`mpv --no-video` in background):
  `orb-agent music play-file "<song or artist>"`

## 6. Personal Assistant (Timers, Alarms, Reminders, Notes, Weather, Calc & System)
All timers, alarms, and reminders use `systemd-run --user` so they trigger with sound + notification even if the orb is closed.
- **Timers**: `orb-agent timer set "5m" "Pasta"` / `timer list` / `timer cancel 1` (or `all`)
- **Alarms**: `orb-agent alarm set "07:30" "Despertar"` / `alarm list` / `alarm cancel all`
- **Reminders**: `orb-agent remind set "20m" "Revisar correo"` / `remind set "16:00" "Reunión"` / `remind list`
- **Notes & To-Do**: `orb-agent note add "..."` / `note list` / `note del 1` · `orb-agent todo add "..."` / `todo list` / `todo done 1` / `todo clear`
- **Weather**: `orb-agent weather` (auto-detects location) or `orb-agent weather "Bogotá"`
- **Math, Units & Currency**:
  - `orb-agent calc "15% de 240"`
  - `orb-agent convert 10 km mi` (or `30 c f`, `500 mb gb`)
  - `orb-agent fx 100 USD COP`
- **System, Terminals & Power (user-level, no `sudo`)**:
  - `orb-agent sys status` (battery, RAM, disk, Wi-Fi, audio)
  - `orb-agent sys time`
  - `orb-agent sys copy "<text>"` (copies to Wayland clipboard)
  - `orb-agent sys lock` / `sys wifi on|off|status` / `sys bt on|off|status`
  - `orb-agent sys power off|reboot|suspend` (executes `tools/power.sh` via `systemctl`)
  - `orb-agent term open [dir]` / `term run "<cmd>"` / `term float ["<cmd>"]` (opens visible or floating `kitty` terminal)
