import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Wayland

// Tarjeta flotante estilo Liquid Glass que cuelga directamente desde la Isla Dinámica
PanelWindow {
    id: mediaWin
    required property var ctrl
    property real anchorY: 50

    visible: !!(ctrl && ctrl.aiMedia && (
        ctrl.aiMedia.title || ctrl.aiMedia.body || ctrl.aiMedia.image
        || (ctrl.aiMedia.items && ctrl.aiMedia.items.length > 0)
    ))
    anchors { top: true; left: true; right: true; bottom: true }
    color: "transparent"
    exclusiveZone: 0
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "macos:island-ai-card"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    mask: Region { item: visible ? mediaCard : null }

    readonly property real sw: screen ? screen.width : 1920
    readonly property real sh: screen ? screen.height : 1080
    property real mx: -1
    property real my: -1
    property bool expanded: false

    readonly property var media: ctrl ? ctrl.aiMedia : null
    readonly property bool hasImage: !!(media && media.image && media.image !== "")
    readonly property bool hasBody: !!(media && media.body && media.body !== "")
    readonly property bool hasTitle: !!(media && media.title && media.title !== "")
    readonly property bool hasQuery: !!(media && media.query && media.query !== "")
    readonly property bool hasSource: !!(media && media.source && media.source !== "")
    readonly property var cardItems: (media && media.items) ? media.items : []
    readonly property bool hasItems: cardItems.length > 0

    readonly property real cardWidth: expanded ? 540 : 412
    readonly property real cardHeight: Math.min(sh - 96, Math.max(150, cardCol.implicitHeight + 30))
    readonly property real defaultX: Math.max(16, Math.round((sw - cardWidth) / 2))
    readonly property real defaultY: Math.max(44, Math.min(sh - cardHeight - 24, anchorY))

    Rectangle {
        id: mediaCard
        x: mediaWin.mx >= 0 ? Math.max(8, Math.min(mediaWin.sw - width - 8, mediaWin.mx)) : mediaWin.defaultX
        y: mediaWin.my >= 0 ? Math.max(8, Math.min(mediaWin.sh - height - 8, mediaWin.my)) : mediaWin.defaultY
        width: mediaWin.cardWidth
        height: mediaWin.cardHeight
        radius: 26
        color: Qt.rgba(0.05, 0.055, 0.075, 0.90)
        border.width: 1.2
        border.color: Qt.rgba(1, 1, 1, 0.16)
        clip: true

        Behavior on width { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

        // Brillo especular Liquid Glass superior
        Rectangle {
            anchors { top: parent.top; left: parent.left; right: parent.right }
            height: 110
            radius: 26
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.08) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }

        Column {
            id: cardCol
            anchors { top: parent.top; left: parent.left; right: parent.right; margins: 15 }
            spacing: 10

            // Barra superior: cerrar (izq), arrastrar (centro), expandir / abrir (der)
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
                            mediaWin.ctrl.aiHideMedia();
                        }
                    }
                }

                MouseArea {
                    anchors { top: parent.top; bottom: parent.bottom; left: closeBtn.right; right: expandBtn.left; leftMargin: 6; rightMargin: 6 }
                    cursorShape: Qt.SizeAllCursor
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    property real gx: 0
                    property real gy: 0
                    onPressed: (m) => {
                        if (m.button === Qt.RightButton) {
                            mediaWin.mx = -1; mediaWin.my = -1; mediaWin.expanded = false;
                            mediaWin.ctrl.aiHideMedia();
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
                        onClicked: mediaWin.ctrl.aiOpenMedia()
                    }
                }
            }

            // Burbuja de consulta del usuario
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
                        text: (mediaWin.media && mediaWin.media.query) ? mediaWin.media.query : ""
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
                text: (mediaWin.media && mediaWin.media.title) ? mediaWin.media.title : ""
                color: "#ffffff"
                font.pixelSize: 15
                font.weight: Font.DemiBold
                font.family: "Inter"
                wrapMode: Text.WordWrap
            }

            // Cuerpo desplazable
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
                    text: (mediaWin.media && mediaWin.media.body) ? mediaWin.media.body : ""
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
                    text: (mediaWin.media && mediaWin.media.source) ? mediaWin.media.source : ""
                    color: "#cbd5e1"
                    font.pixelSize: 10
                    font.weight: Font.Medium
                    font.family: "Inter"
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: mediaWin.ctrl.aiOpenMedia()
                }
            }

            // Imagen con esquinas verdaderamente redondeadas (MultiEffect)
            Item {
                id: imgBox
                visible: mediaWin.hasImage
                width: parent.width
                readonly property real naturalRatio: (cardImg.sourceSize.width > 0 && cardImg.sourceSize.height > 0)
                    ? (cardImg.sourceSize.height / cardImg.sourceSize.width) : 0.65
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
                        source: (mediaWin.media && mediaWin.media.image) ? ("file://" + mediaWin.media.image) : ""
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
                            mediaWin.ctrl.aiHideMedia();
                        } else {
                            mediaWin.ctrl.aiOpenMedia();
                        }
                    }
                }
            }

            // Lista clicable de archivos/resultados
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
                            required property var modelData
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
                                    mediaWin.ctrl.aiOpenItem(modelData.path, m.button === Qt.RightButton);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
