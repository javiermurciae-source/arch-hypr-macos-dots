# antigravity-orb

Bolita flotante para el **Antigravity CLI oficial** (`agy`) en Hyprland.
No usa API key, no usa proxys ni endpoints internos: el CLI original queda
oculto en un PTY y la bolita es la cara visible, con estados reales.

## Cómo funciona

```
rol lock ──► Quickshell (orbe, layer Overlay)
                 │  socket Unix
                 ▼
              orbd.py  ──PTY──►  agy  (CLI oficial)
                 │
                 ├─ log cli-*.log  →  eventos [voice-rap]
                 ├─ /proc         →  hijos pw-record / pw-cat
                 └─ pw-record     →  nivel del micro (anillo reactivo)
```

- **Escuchando**: `pw-record` activo + eventos `voice_activity`.
- **Pensando**: terminó tu voz y todavía no hay audio de salida.
- **Hablando**: el CLI lanza `pw-cat --playback --rate 24000` (PCM 24 kHz).
- La transcripción se lee al final de `voice_chats/<conversation>.json`.

## Uso

```bash
./run.sh                       # arranca el daemon y la bolita
./orbctl toggle                # conectar / colgar (lo que hace el clic)
./orbctl start                 # forzar conexión
./orbctl stop                  # forzar corte
./orbctl status                # estado + últimas frases
./orbctl transcript            # transcripción completa de la sesión
./orbctl pos 1740 880          # mover la bolita
```

Ratón:

- **Clic izquierdo** → conectar/colgar.
- **Arrastrar** → mover (se guarda en `~/.local/state/antigravity-orb/state.json`).
- **Clic derecho** → colgar.
- **Hover** → muestra el estado y la última frase.

Colores: gris = en espera · ámbar = conectando · azul/cian = escuchando ·
violeta = pensando · verde = hablando · rojo = error.

## Atajos (opcional)

Añadir a `~/.config/hypr/hyprland.conf`:

```
bind = SUPER, V, exec, __USER_HOME__/antigravity-orb/orbctl toggle
bind = SUPER SHIFT, V, exec, __USER_HOME__/antigravity-orb/orbctl stop
```

## Autostart (opcional)

```bash
mkdir -p ~/.config/systemd/user
cp antigravity-orb.service ~/.config/systemd/user/
systemctl --user enable --now antigravity-orb.service
```

## Notas

- Solo **una sesión de voz por cuenta**: si tienes otra sesión hablando, el
  CLI dirá que ya hay una usando la entrada de voz.
- El daemon reinicia `agy` automáticamente si el proceso muere.
- Para SSH: `agy mic-serve` en el equipo local y `ANTIGRAVITY_MIC=...`, pero
  el daemon borra esa variable: usa `ORB_AGY`/entorno según tu caso.
- Los tokens siguen donde los pone el CLI oficial (keyring de GNOME).
