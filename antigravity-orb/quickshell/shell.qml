// antigravity-orb — bolita flotante para el Antigravity CLI (Voice Mode)
// Uso: qs -p ~/antigravity-orb/quickshell
import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
    id: shell

    // ------------------------------------------------------------------
    // Conexión con el daemon
    // ------------------------------------------------------------------
    QtObject {
        id: orb

        readonly property string sockPath:
            (Quickshell.env("XDG_RUNTIME_DIR") || "/tmp") + "/antigravity-orb.sock"

        // estado
        property string state: "idle"
        property bool session: false
        property bool speaking: false
        property bool userSpeaking: false
        property string note: ""
        property real level: 0
        property var transcript: []
        property var media: null
        property var timers: []
        property bool daemonUp: false
        property int eventCount: 0

        // posición persistida
        property real px: 1500
        property real py: 900
        property bool posLoaded: false

        signal moved(real x, real y)

        function send(obj) {
            if (sock.connected)
                sock.write(JSON.stringify(obj) + "\n");
        }

        function apply(msg) {
            eventCount++;
            if (msg.t === "state") {
                state = msg.state || "idle";
                session = !!msg.session;
                speaking = !!msg.speaking;
                userSpeaking = !!msg.user;
                note = msg.note || "";
                if (typeof msg.level === "number") level = msg.level;
                if (msg.transcript) transcript = msg.transcript;
                if (msg.media !== undefined) media = msg.media;
                if (msg.timers !== undefined) timers = msg.timers || [];
                if (msg.pos && !posLoaded) {
                    px = msg.pos.x; py = msg.pos.y; posLoaded = true;
                }
                daemonUp = true;
            } else if (msg.t === "level") {
                level = msg.v;
            } else if (msg.t === "pos") {
                px = msg.x; py = msg.y;
            } else if (msg.t === "transcript") {
                transcript = msg.lines || [];
            } else if (msg.t === "media") {
                media = msg.media || null;
            } else if (msg.t === "timers") {
                timers = msg.timers || [];
            }
        }

        function toggle() {
            if (!daemonUp) return;
            send({ cmd: "toggle" });
        }
        function stop() {
            if (!daemonUp) return;
            send({ cmd: "stop" });
        }
        function hideMedia() {
            media = null;
            if (daemonUp) send({ cmd: "hide_image" });
        }
        function openMedia() {
            if (daemonUp) send({ cmd: "open_media" });
        }
        function openItem(path, asFloat) {
            if (daemonUp) send({ cmd: "open_item", path: path, float: !!asFloat });
        }
    }

    Socket {
        id: sock
        path: orb.sockPath
        connected: true
        parser: SplitParser {
            onRead: data => {
                try { orb.apply(JSON.parse(data)); } catch (e) {}
            }
        }
        onConnectionStateChanged: {
            if (!connected) {
                orb.daemonUp = false;
                retry.restart();
            }
        }
    }

    Timer {
        id: retry
        interval: 1500
        repeat: true
        running: !sock.connected
        onTriggered: { sock.connected = true; }
    }

    IpcHandler {
        target: "orb"
        function state(): string {
            return JSON.stringify({ state: orb.state, daemon: orb.daemonUp,
                                    connected: sock.connected, session: orb.session,
                                    events: orb.eventCount, level: orb.level });
        }
        function toggle(): void { orb.toggle(); }
        function stop(): void { orb.stop(); }
    }

    // ------------------------------------------------------------------
    // Paleta por estado
    // ------------------------------------------------------------------
    QtObject {
        id: theme
        readonly property color accent: {
            switch (orb.state) {
            case "connecting": return "#f5b942";
            case "listening":  return orb.userSpeaking ? "#22d3ee" : "#4c9aff";
            case "thinking":   return "#a78bfa";
            case "speaking":   return "#34d399";
            case "error":      return "#f87171";
            default:           return "#5b6472";
            }
        }
        readonly property string label: {
            switch (orb.state) {
            case "connecting": return orb.note !== "" ? orb.note : "conectando";
            case "listening":  return orb.userSpeaking ? "te escucho" : "escuchando";
            case "thinking":   return "pensando";
            case "speaking":   return "hablando";
            case "error":      return orb.note !== "" ? orb.note : "error";
            default:           return "en espera";
            }
        }
        readonly property string lastLine: {
            if (!orb.transcript || orb.transcript.length === 0) return "";
            return orb.transcript[orb.transcript.length - 1].text || "";
        }
    }

    // ------------------------------------------------------------------
    // Ventana: overlay a pantalla completa, input sólo en la bolita
    // ------------------------------------------------------------------
    PanelWindow {
        id: win
        anchors { top: true; left: true; right: true; bottom: true }
        color: "transparent"
        exclusiveZone: 0
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "antigravity-orb"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        mask: Region { item: hit }

        readonly property real sw: screen ? screen.width : 1920
        readonly property real sh: screen ? screen.height : 1080
        readonly property real orbW: 164
        readonly property real orbH: 56
        readonly property real margin: 14

        // posición inicial centrada abajo-derecha la primera vez
        Component.onCompleted: {
            if (!orb.posLoaded) {
                orb.px = sw - orbW - 48;
                orb.py = sh - orbH - 96;
            }
        }

        Item {
            id: hit
            x: Math.max(0, Math.min(win.sw - 220, ballRoot.x + ballRoot.width / 2 - 110))
            y: Math.max(0, Math.min(win.sh - 130, ballRoot.y - 34))
            width: 220
            height: 130
        }

        // --------------------------- ondas liquid-glass (estilo nueva Siri) ---
        Item {
            id: ballRoot
            x: Math.max(0, Math.min(win.sw - win.orbW, orb.px))
            y: Math.max(0, Math.min(win.sh - win.orbH - 30, orb.py))
            width: win.orbW
            height: win.orbH

            // Nivel suavizado para animación fluida de ondas
            property real smoothLevel: 0.0
            property real phase: 0.0

            Timer {
                id: waveAnim
                interval: 25  // 40 fps fluido y ligero
                repeat: true
                running: true
                onTriggered: {
                    var target = 0.08;
                    if (orb.state === "speaking") {
                        target = 0.55 + 0.35 * Math.abs(Math.sin(ballRoot.phase * 1.7));
                    } else if (orb.state === "listening") {
                        target = Math.max(0.18, Math.min(1.0, orb.level * 1.45 + 0.14));
                    } else if (orb.state === "thinking") {
                        target = 0.30 + 0.14 * Math.sin(ballRoot.phase * 2.2);
                    } else if (orb.state === "connecting") {
                        target = 0.28;
                    } else if (orb.state === "error") {
                        target = 0.16;
                    }
                    ballRoot.smoothLevel += (target - ballRoot.smoothLevel) * 0.24;
                    var speed = orb.state === "speaking" ? 0.22
                              : (orb.state === "listening" ? (0.12 + ballRoot.smoothLevel * 0.18)
                              : (orb.state === "thinking" || orb.state === "connecting" ? 0.14 : 0.045));
                    ballRoot.phase += speed;
                    waveCanvas.requestPaint();
                }
            }

            // Halo exterior suave reactivo
            Rectangle {
                anchors.centerIn: parent
                width: parent.width + 12 + ballRoot.smoothLevel * 14
                height: parent.height + 10 + ballRoot.smoothLevel * 10
                radius: height / 2
                color: "transparent"
                border.width: 1.5
                border.color: theme.accent
                opacity: orb.state === "idle" ? 0.12 : (0.18 + ballRoot.smoothLevel * 0.38)
                Behavior on border.color { ColorAnimation { duration: 240 } }
            }

            // Cápsula Liquid Glass oscura translúcida
            Rectangle {
                id: disc
                anchors.fill: parent
                radius: height / 2
                color: Qt.rgba(0.04, 0.045, 0.065, 0.82)
                border.width: 1.5
                border.color: orb.state === "idle" ? Qt.rgba(1, 1, 1, 0.18) : theme.accent
                clip: true
                Behavior on border.color { ColorAnimation { duration: 240 } }

                // Reflejo especular superior (efecto Liquid Glass)
                Rectangle {
                    anchors { top: parent.top; left: parent.left; right: parent.right; margins: 1 }
                    height: parent.height * 0.46
                    radius: parent.radius
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.14) }
                        GradientStop { position: 1.0; color: "transparent" }
                    }
                }

                // Ondas fluidas multicapa reactivas a la voz
                Canvas {
                    id: waveCanvas
                    anchors { fill: parent; leftMargin: 12; rightMargin: 12; topMargin: 4; bottomMargin: 4 }
                    onPaint: {
                        var ctx = getContext("2d");
                        var w = width;
                        var h = height;
                        ctx.clearRect(0, 0, w, h);

                        var cy = h / 2;
                        var amp = ballRoot.smoothLevel * (h * 0.42);
                        var ph = ballRoot.phase;

                        // Paleta multicapa estilo Apple Intelligence según estado
                        var waves;
                        if (orb.state === "speaking") {
                            waves = [
                                { color: "rgba(52, 211, 153, 0.88)", freq: 2.3, spd: 1.15, scale: 1.00, lw: 2.4 },
                                { color: "rgba(34, 211, 238, 0.70)", freq: 3.1, spd: -0.90, scale: 0.78, lw: 2.0 },
                                { color: "rgba(167, 139, 250, 0.55)", freq: 1.8, spd: 0.70, scale: 0.62, lw: 1.6 }
                            ];
                        } else if (orb.state === "listening") {
                            waves = [
                                { color: "rgba(34, 211, 238, 0.92)", freq: 2.4, spd: 1.05, scale: 1.00, lw: 2.4 },
                                { color: "rgba(96, 165, 250, 0.78)", freq: 3.2, spd: -0.85, scale: 0.80, lw: 2.0 },
                                { color: "rgba(244, 114, 182, 0.55)", freq: 1.9, spd: 0.65, scale: 0.65, lw: 1.6 }
                            ];
                        } else if (orb.state === "thinking") {
                            waves = [
                                { color: "rgba(167, 139, 250, 0.90)", freq: 2.6, spd: 1.10, scale: 0.90, lw: 2.3 },
                                { color: "rgba(244, 114, 182, 0.70)", freq: 2.0, spd: -0.80, scale: 0.70, lw: 1.8 },
                                { color: "rgba(56, 189, 248, 0.55)", freq: 3.4, spd: 0.60, scale: 0.55, lw: 1.5 }
                            ];
                        } else if (orb.state === "connecting") {
                            waves = [
                                { color: "rgba(245, 185, 66, 0.90)", freq: 2.2, spd: 1.20, scale: 0.85, lw: 2.2 },
                                { color: "rgba(251, 146, 60, 0.65)", freq: 3.0, spd: -0.90, scale: 0.60, lw: 1.7 }
                            ];
                        } else if (orb.state === "error") {
                            waves = [
                                { color: "rgba(248, 113, 113, 0.92)", freq: 2.0, spd: 0.60, scale: 0.75, lw: 2.2 },
                                { color: "rgba(251, 113, 133, 0.55)", freq: 3.0, spd: -0.50, scale: 0.45, lw: 1.6 }
                            ];
                        } else {
                            // idle: ondas suaves y elegantes respirando
                            waves = [
                                { color: "rgba(148, 163, 184, 0.55)", freq: 2.0, spd: 0.85, scale: 0.85, lw: 1.9 },
                                { color: "rgba(56, 189, 248, 0.35)", freq: 2.8, spd: -0.65, scale: 0.65, lw: 1.5 },
                                { color: "rgba(167, 139, 250, 0.30)", freq: 1.6, spd: 0.50, scale: 0.55, lw: 1.3 }
                            ];
                        }

                        for (var k = 0; k < waves.length; k++) {
                            var wv = waves[k];
                            ctx.beginPath();
                            ctx.strokeStyle = wv.color;
                            ctx.lineWidth = wv.lw;
                            ctx.lineCap = "round";
                            var steps = 48;
                            for (var i = 0; i <= steps; i++) {
                                var t = i / steps;
                                var x = t * w;
                                // Envolvente suave (0 en los bordes, 1 en el centro)
                                var env = Math.sin(t * Math.PI);
                                env = env * env;
                                var y = cy + Math.sin(t * Math.PI * 2 * wv.freq + ph * wv.spd + k * 1.1) * amp * wv.scale * env;
                                if (i === 0) ctx.moveTo(x, y);
                                else ctx.lineTo(x, y);
                            }
                            ctx.stroke();
                        }
                    }
                }
            }
        }

        // --------------------------- chip temporizador/alarma ----------
        Timer {
            id: clockTick
            interval: 1000
            repeat: true
            running: orb.timers && orb.timers.length > 0
            property real nowSec: Date.now() / 1000
            onTriggered: {
                nowSec = Date.now() / 1000;
                // Filtrar vencidos en UI al instante
                var active = [];
                for (var i = 0; i < orb.timers.length; i++) {
                    if (orb.timers[i].fire_at > nowSec) active.push(orb.timers[i]);
                }
                if (active.length !== orb.timers.length) orb.timers = active;
            }
        }

        Rectangle {
            id: timerChip
            readonly property var nextT: (orb.timers && orb.timers.length > 0) ? orb.timers[0] : null
            visible: !!nextT
            x: Math.max(6, Math.min(win.sw - width - 6, ballRoot.x + ballRoot.width / 2 - width / 2))
            y: Math.max(6, ballRoot.y - height - 6)
            width: chipText.implicitWidth + 18
            height: 22
            radius: 11
            color: Qt.rgba(0.04, 0.05, 0.07, 0.86)
            border.width: 1
            border.color: Qt.rgba(0.96, 0.73, 0.26, 0.45)

            Text {
                id: chipText
                anchors.centerIn: parent
                color: "#fbbf24"
                font.pixelSize: 11
                font.weight: Font.Medium
                font.family: "Inter"
                text: {
                    if (!timerChip.nextT) return "";
                    var t = timerChip.nextT;
                    var rem = Math.max(0, Math.round(t.fire_at - clockTick.nowSec));
                    if (t.kind === "alarm") {
                        var d = new Date(t.fire_at * 1000);
                        var hh = ("0" + d.getHours()).slice(-2);
                        var mm = ("0" + d.getMinutes()).slice(-2);
                        return "⏰ " + hh + ":" + mm;
                    }
                    var h = Math.floor(rem / 3600);
                    var m = Math.floor((rem % 3600) / 60);
                    var s = rem % 60;
                    var ico = t.kind === "reminder" ? "🔔 " : "⏱ ";
                    if (h > 0) return ico + h + ":" + ("0" + m).slice(-2) + ":" + ("0" + s).slice(-2);
                    return ico + ("0" + m).slice(-2) + ":" + ("0" + s).slice(-2);
                }
            }
        }

        // --------------------------- etiqueta -------------------------
        Item {
            id: caption
            x: Math.max(6, Math.min(win.sw - width - 6,
                    ballRoot.x + ballRoot.width / 2 - width / 2))
            y: ballRoot.y + ballRoot.height + 4
            width: 208
            height: 26
            opacity: mouse.containsMouse || orb.state !== "idle" ? 1 : 0.0
            Behavior on opacity { NumberAnimation { duration: 220 } }

            Rectangle {
                anchors.fill: parent
                radius: 13
                color: Qt.rgba(0.03, 0.04, 0.06, 0.72)
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.06)
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 18
                text: (mouse.containsMouse && theme.lastLine !== "")
                      ? theme.lastLine : theme.label
                color: theme.accent
                font.pixelSize: 11
                font.family: "Inter"
                font.letterSpacing: 0.3
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                maximumLineCount: 1
                Behavior on color { ColorAnimation { duration: 260 } }
            }
        }

        // --------------------------- ratón ----------------------------
        MouseArea {
            id: mouse
            x: ballRoot.x - 8; y: ballRoot.y - 8
            width: ballRoot.width + 16; height: ballRoot.height + 40
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            acceptedButtons: Qt.LeftButton | Qt.RightButton

            property real grabX: 0
            property real grabY: 0
            property bool dragging: false
            property bool moved: false

            onPressed: (m) => {
                if (m.button === Qt.RightButton) { orb.stop(); return; }
                grabX = m.x; grabY = m.y;
                dragging = true; moved = false;
            }
            onPositionChanged: (m) => {
                if (!dragging) return;
                var dx = m.x - grabX, dy = m.y - grabY;
                if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
                if (!moved) return;
                orb.px = Math.max(0, Math.min(win.sw - win.orbW, orb.px + dx));
                orb.py = Math.max(0, Math.min(win.sh - win.orbH - 30, orb.py + dy));
                grabX = m.x; grabY = m.y;
            }
            onReleased: {
                dragging = false;
                if (moved) orb.send({ cmd: "pos", x: Math.round(orb.px), y: Math.round(orb.py) });
                else orb.toggle();
            }
        }
    }

    // ------------------------------------------------------------------
    // Tarjeta flotante estilo glass (resúmenes, personas, webs, búsquedas e imágenes)
    // ------------------------------------------------------------------
    PanelWindow {
        id: mediaWin
        visible: !!(orb.media && (orb.media.title || orb.media.body || orb.media.image || (orb.media.items && orb.media.items.length > 0)))
        anchors { top: true; left: true; right: true; bottom: true }
        color: "transparent"
        exclusiveZone: 0
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "antigravity-orb-media"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        mask: Region { item: mediaCard }

        readonly property real sw: screen ? screen.width : 1920
        readonly property real sh: screen ? screen.height : 1080
        property real mx: -1
        property real my: -1
        property bool expanded: false

        readonly property bool hasImage: !!(orb.media && orb.media.image && orb.media.image !== "")
        readonly property bool hasBody: !!(orb.media && orb.media.body && orb.media.body !== "")
        readonly property bool hasTitle: !!(orb.media && orb.media.title && orb.media.title !== "")
        readonly property bool hasQuery: !!(orb.media && orb.media.query && orb.media.query !== "")
        readonly property bool hasSource: !!(orb.media && orb.media.source && orb.media.source !== "")
        readonly property var cardItems: (orb.media && orb.media.items) ? orb.media.items : []
        readonly property bool hasItems: cardItems.length > 0

        readonly property real cardWidth: expanded ? 520 : 400
        readonly property real cardHeight: Math.min(sh - 56, Math.max(160, cardCol.implicitHeight + 30))
        readonly property real defaultX: Math.max(16, Math.min(sw - cardWidth - 16, orb.px + win.orbW / 2 - cardWidth / 2))
        readonly property real defaultY: (orb.py > cardHeight + 44)
                                         ? (orb.py - cardHeight - 34)
                                         : Math.max(24, Math.min(sh - cardHeight - 24, orb.py + win.orbH + 38))

        Rectangle {
            id: mediaCard
            x: mediaWin.mx >= 0 ? Math.max(8, Math.min(mediaWin.sw - width - 8, mediaWin.mx)) : mediaWin.defaultX
            y: mediaWin.my >= 0 ? Math.max(8, Math.min(mediaWin.sh - height - 8, mediaWin.my)) : mediaWin.defaultY
            width: mediaWin.cardWidth
            height: mediaWin.cardHeight
            radius: 26
            color: Qt.rgba(0.055, 0.06, 0.075, 0.92)
            border.width: 1
            border.color: Qt.rgba(1, 1, 1, 0.15)
            clip: true

            Behavior on width { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
            Behavior on height { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }

            // Brillo sutil superior tipo glass
            Rectangle {
                anchors { top: parent.top; left: parent.left; right: parent.right }
                height: 110
                radius: 26
                gradient: Gradient {
                    GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.065) }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }

            Column {
                id: cardCol
                anchors { top: parent.top; left: parent.left; right: parent.right; margins: 15 }
                spacing: 10

                // Barra superior: X (cerrar), arrastrar al centro, expandir/abrir a la derecha
                Item {
                    width: parent.width
                    height: 30

                    Rectangle {
                        id: closeBtn
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        width: 28; height: 28; radius: 14
                        color: closeMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.22) : Qt.rgba(1, 1, 1, 0.10)
                        border.width: 1
                        border.color: Qt.rgba(1, 1, 1, 0.09)
                        Text {
                            anchors.centerIn: parent
                            text: "✕"
                            color: "#f8fafc"
                            font.pixelSize: 11
                            font.weight: Font.Medium
                        }
                        MouseArea {
                            id: closeMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                mediaWin.mx = -1; mediaWin.my = -1; mediaWin.expanded = false;
                                orb.hideMedia();
                            }
                        }
                    }

                    // Área central arrastrable
                    MouseArea {
                        anchors { top: parent.top; bottom: parent.bottom; left: closeBtn.right; right: expandBtn.left; leftMargin: 6; rightMargin: 6 }
                        cursorShape: Qt.SizeAllCursor
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        property real gx: 0
                        property real gy: 0
                        onPressed: (m) => {
                            if (m.button === Qt.RightButton) {
                                mediaWin.mx = -1; mediaWin.my = -1; mediaWin.expanded = false;
                                orb.hideMedia();
                                return;
                            }
                            if (mediaWin.mx < 0) { mediaWin.mx = mediaCard.x; mediaWin.my = mediaCard.y; }
                            gx = m.x; gy = m.y;
                        }
                        onPositionChanged: (m) => {
                            if (m.buttons & Qt.LeftButton) {
                                mediaWin.mx = Math.max(8, Math.min(mediaWin.sw - mediaCard.width - 8, mediaWin.mx + (m.x - gx)));
                                mediaWin.my = Math.max(8, Math.min(mediaWin.sh - mediaCard.height - 8, mediaWin.my + (m.y - gy)));
                            }
                        }
                    }

                    // Expandir / contraer tarjeta
                    Rectangle {
                        id: expandBtn
                        anchors { right: openBtn.left; verticalCenter: parent.verticalCenter; rightMargin: 6 }
                        width: 28; height: 28; radius: 14
                        color: expMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.22) : Qt.rgba(1, 1, 1, 0.10)
                        border.width: 1
                        border.color: Qt.rgba(1, 1, 1, 0.09)
                        Text {
                            anchors.centerIn: parent
                            text: mediaWin.expanded ? "⤡" : "⤢"
                            color: "#f8fafc"
                            font.pixelSize: 12
                        }
                        MouseArea {
                            id: expMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: mediaWin.expanded = !mediaWin.expanded
                        }
                    }

                    // Abrir en navegador / app externa
                    Rectangle {
                        id: openBtn
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        width: 28; height: 28; radius: 14
                        color: openMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.22) : Qt.rgba(1, 1, 1, 0.10)
                        border.width: 1
                        border.color: Qt.rgba(1, 1, 1, 0.09)
                        Text {
                            anchors.centerIn: parent
                            text: "↗"
                            color: "#f8fafc"
                            font.pixelSize: 13
                        }
                        MouseArea {
                            id: openMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: orb.openMedia()
                        }
                    }
                }

                // Burbuja de pregunta del usuario (alineada a la derecha)
                Item {
                    visible: mediaWin.hasQuery
                    width: parent.width
                    height: visible ? queryBubble.height : 0
                    Rectangle {
                        id: queryBubble
                        anchors.right: parent.right
                        width: Math.min(parent.width * 0.86, queryText.implicitWidth + 22)
                        height: queryText.implicitHeight + 14
                        radius: 14
                        color: Qt.rgba(1, 1, 1, 0.09)
                        Text {
                            id: queryText
                            anchors { fill: parent; leftMargin: 11; rightMargin: 11; topMargin: 7; bottomMargin: 7 }
                            text: (orb.media && orb.media.query) ? orb.media.query : ""
                            color: "#e2e8f0"
                            font.pixelSize: 12
                            font.family: "Inter"
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                // Título
                Text {
                    visible: mediaWin.hasTitle
                    width: parent.width
                    text: (orb.media && orb.media.title) ? orb.media.title : ""
                    color: "#ffffff"
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    font.family: "Inter"
                    wrapMode: Text.WordWrap
                }

                // Cuerpo / resumen (scroll completo si es largo)
                Flickable {
                    visible: mediaWin.hasBody
                    width: parent.width
                    readonly property real maxBodyH: mediaWin.hasImage
                                                     ? (mediaWin.expanded ? 240 : 180)
                                                     : (mediaWin.expanded ? 420 : 300)
                    height: visible ? Math.min(maxBodyH, bodyText.implicitHeight + 4) : 0
                    contentHeight: bodyText.implicitHeight + 4
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    Text {
                        id: bodyText
                        width: parent.width
                        text: (orb.media && orb.media.body) ? orb.media.body : ""
                        color: "#e2e8f0"
                        font.pixelSize: 13
                        font.family: "Inter"
                        lineHeight: 1.35
                        wrapMode: Text.WordWrap
                    }
                }

                // Badge de fuente
                Rectangle {
                    visible: mediaWin.hasSource
                    width: sourceLabel.implicitWidth + 16
                    height: visible ? 22 : 0
                    radius: 11
                    color: Qt.rgba(1, 1, 1, 0.11)
                    Text {
                        id: sourceLabel
                        anchors.centerIn: parent
                        text: (orb.media && orb.media.source) ? orb.media.source : ""
                        color: "#cbd5e1"
                        font.pixelSize: 10
                        font.weight: Font.Medium
                        font.family: "Inter"
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: orb.openMedia()
                    }
                }

                // Imagen / miniatura con esquinas verdaderamente redondeadas (MultiEffect)
                Item {
                    id: imgBox
                    visible: mediaWin.hasImage
                    width: parent.width
                    readonly property real naturalRatio: (cardImg.implicitWidth > 0 && cardImg.implicitHeight > 0)
                                                         ? (cardImg.implicitHeight / cardImg.implicitWidth) : 0.65
                    readonly property bool isPortrait: naturalRatio > 1.05
                    readonly property real maxImgH: mediaWin.hasItems
                                                    ? (mediaWin.expanded ? 220 : 175)
                                                    : (mediaWin.hasBody
                                                       ? (mediaWin.expanded ? 320 : 250)
                                                       : (mediaWin.expanded ? 420 : 310))
                    height: visible ? Math.max(120, Math.min(maxImgH, width * naturalRatio)) : 0

                    Rectangle {
                        id: imgMask
                        anchors.fill: parent
                        radius: 18
                        visible: false
                        layer.enabled: true
                    }

                    Item {
                        id: imgContent
                        anchors.fill: parent
                        visible: false
                        layer.enabled: true

                        Rectangle {
                            anchors.fill: parent
                            color: Qt.rgba(1, 1, 1, 0.04)
                        }
                        Image {
                            id: cardImg
                            anchors.fill: parent
                            source: (orb.media && orb.media.image) ? ("file://" + orb.media.image) : ""
                            fillMode: (mediaWin.hasBody && imgBox.isPortrait)
                                      ? Image.PreserveAspectCrop : Image.PreserveAspectFit
                            verticalAlignment: imgBox.isPortrait ? Image.AlignTop : Image.AlignVCenter
                            horizontalAlignment: Image.AlignHCenter
                            asynchronous: true
                            cache: false
                            smooth: true
                        }
                    }

                    MultiEffect {
                        anchors.fill: parent
                        source: imgContent
                        maskEnabled: true
                        maskSource: imgMask
                    }

                    MouseArea {
                        anchors.fill: parent
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: Qt.PointingHandCursor
                        onClicked: (m) => {
                            if (m.button === Qt.RightButton) {
                                mediaWin.mx = -1; mediaWin.my = -1; mediaWin.expanded = false;
                                orb.hideMedia();
                            } else {
                                orb.openMedia();
                            }
                        }
                    }
                }

                // Lista clicable de resultados (find / latest)
                Flickable {
                    visible: mediaWin.hasItems
                    width: parent.width
                    readonly property real maxListH: mediaWin.expanded ? 320 : 220
                    height: visible ? Math.min(maxListH, itemsCol.implicitHeight) : 0
                    contentHeight: itemsCol.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    Column {
                        id: itemsCol
                        width: parent.width
                        spacing: 6

                        Repeater {
                            model: mediaWin.cardItems
                            Rectangle {
                                width: itemsCol.width
                                height: rowCol.implicitHeight + 12
                                radius: 12
                                color: rowMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.06)
                                border.width: 1
                                border.color: Qt.rgba(1, 1, 1, rowMouse.containsMouse ? 0.18 : 0.05)

                                Column {
                                    id: rowCol
                                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                                    spacing: 2

                                    Text {
                                        width: parent.width
                                        text: modelData.idx + ". " + (modelData.name || "")
                                        color: "#f8fafc"
                                        font.pixelSize: 12
                                        font.weight: Font.Medium
                                        font.family: "Inter"
                                        elide: Text.ElideMiddle
                                    }
                                    Text {
                                        width: parent.width
                                        text: modelData.meta || ""
                                        color: "#94a3b8"
                                        font.pixelSize: 10
                                        font.family: "Inter"
                                        elide: Text.ElideMiddle
                                    }
                                }

                                MouseArea {
                                    id: rowMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: (m) => {
                                        // Clic izquierdo: abrir normal; clic derecho: abrir flotante (videos)
                                        orb.openItem(modelData.path, m.button === Qt.RightButton);
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
