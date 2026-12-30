/*
 * Polestar Hub — KDE Plasma 6  v2.4
 * - Compatible daemon v2.4 (lecture seule, sauf les commandes activées dans les réglages)
 * - Vue principale inspirée de l'app Polestar : fond noir, voiture vue de dessus, tuiles
 * - Affiche le type de charge AC/DC et les données gRPC enrichies
 */

import QtQuick 2.15
import QtQuick.Layouts 1.15
import QtQuick.Controls 2.15 as QQC2
import org.kde.plasma.plasmoid 2.0
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents
import org.kde.plasma.extras 2.0 as PlasmaExtras
import org.kde.kirigami 2.20 as Kirigami

PlasmoidItem {
    id: root

    preferredRepresentation: compactRepresentation

    property var    carData:   null
    property bool   loading:   true
    property string lastError: ""
    property string saveError: ""
    property bool   showSettings: false

    // Des données restent affichées même si le dernier essai a échoué
    readonly property bool hasData: Boolean(carData && carData.battery)
    readonly property bool refreshing: Boolean(carData && carData.refreshing)

    // Tuile ouverte : "" (accueil), exterior, climate, charge, location, distance ou health
    property string page: ""
    onPageChanged: { confirming = ""; commandError = ""; limitDraft = 0 }

    // Commandes à distance (désactivées par défaut)
    property string confirming: ""    // commande qui attend une confirmation : "start" ou "unlock"
    property string commandError: ""
    readonly property bool climateControl: Boolean(carData && carData.climate_control)
    property int    limitDraft: 0     // limite de charge choisie, pas encore envoyée ; 0 = celle de la voiture
    readonly property int  carLimit: (hasData && carData.battery.charge_limit_pct) || 0
    readonly property bool chargeControl: Boolean(carData && carData.charge_control)
    readonly property bool lockControl: Boolean(carData && carData.lock_control)
    readonly property var  command: (carData && carData.command) || null
    readonly property bool commandPending: Boolean(command && command.state === "pending")
    // Le daemon relit l'état de la voiture pendant quelques dizaines de secondes
    readonly property bool commandUnconfirmed: Boolean(command && command.state === "sent"
                                                       && Date.now() - new Date(command.at).getTime() < 60000)

    // Couleurs de la vue principale, indépendantes du thème
    readonly property color accent: "#FF7500"
    readonly property color tileColor: "#2A2A2A"
    readonly property color dimColor: "#A6A6A6"

    readonly property string apiBase: "http://127.0.0.1:47268"

    // Formulaire settings
    property string editEmail: ""
    property string editPass:  ""
    property string editVin:   ""
    property string savedVin:  ""
    property bool   editLocation: false
    property bool   editClimate: false
    property bool   editLock: false
    property bool   editCharge: false

    // Apparence : enregistrée par le widget, sans passer par le daemon.
    // Les images images/cars/<modèle>_<couleur>.png viennent de tools/make_car_images.py.
    readonly property var carModels: [
        { key: "auto", label: "Automatique" },
        { key: "1", label: "Polestar 1" },
        { key: "2", label: "Polestar 2" },
        { key: "3", label: "Polestar 3" },
        { key: "4", label: "Polestar 4" },
        { key: "5", label: "Polestar 5" }
    ]
    // Noms et teintes officiels de Polestar ; sources dans tools/make_car_images.py
    readonly property var allColors: [
        { key: "snow",       label: "Snow (blanc)",           swatch: "#EFEFEF" },
        { key: "vapour",     label: "Vapour (gris très pâle)", swatch: "#DADCDE" },
        { key: "magnesium",  label: "Magnesium (argent)",     swatch: "#BFC2C3" },
        { key: "moon",       label: "Moon (sable foncé)",      swatch: "#7D7064" },
        { key: "dune",       label: "Dune (sable pâle)",      swatch: "#DAD4CB" },
        { key: "jupiter",    label: "Jupiter (gris rosé)",    swatch: "#D3C8C9" },
        { key: "gold",       label: "Gold (or)",              swatch: "#C8A760" },
        { key: "krypton",    label: "Krypton (gris-vert)",    swatch: "#848C7D" },
        { key: "electron",   label: "Electron (gris-bleu)",   swatch: "#B1BDC7" },
        { key: "storm",      label: "Storm (gris)",           swatch: "#6F747A" },
        { key: "storm_dark", label: "Storm (gris foncé)",     swatch: "#454D51" },
        { key: "thunder",    label: "Thunder (gris foncé)",   swatch: "#525458" },
        { key: "osmium",     label: "Osmium (gris foncé)",    swatch: "#464C51" },
        { key: "midnight",   label: "Midnight (bleu foncé)",  swatch: "#1F3548" },
        { key: "space",      label: "Space (noir métallisé)", swatch: "#000000" },
        { key: "void",       label: "Void (noir uni)",        swatch: "#050506" }
    ]
    // Couleurs offertes par modèle, toutes années confondues
    readonly property var carPalettes: ({
        "1": ["snow", "magnesium", "osmium", "midnight", "space", "gold"],
        "2": ["snow", "vapour", "magnesium", "moon", "dune", "jupiter", "storm", "thunder", "midnight", "space", "void"],
        "3": ["snow", "magnesium", "jupiter", "krypton", "storm_dark", "thunder", "midnight", "space"],
        "4": ["snow", "magnesium", "electron", "gold", "storm", "space"],
        "5": ["snow", "magnesium", "storm_dark", "space"]
    })
    readonly property var carColors: carPalettes[carModel].map(function(k) { return allColors[indexOfKey(allColors, k)] })
    readonly property string detectedModel: {
        var m = /^Polestar ([1-5])\b/i.exec((carData && carData.car && carData.car.model) || "")
        return m ? m[1] : "2"
    }
    readonly property string carModel: {
        var k = Plasmoid.configuration.carModel
        return k !== "auto" && indexOfKey(carModels, k) >= 0 ? k : detectedModel
    }
    readonly property string carColor: {
        var k = Plasmoid.configuration.carColor
        // Couleur non offerte pour ce modèle : Magnesium existe pour tous
        return indexOfKey(carColors, k) >= 0 ? k : "magnesium"
    }
    readonly property url carImage: Qt.resolvedUrl("../images/cars/" + carModel + "_" + carColor + ".png")

    function indexOfKey(list, key) {
        return list.findIndex(function(e) { return e.key === key })
    }

    Timer {
        interval: root.refreshing || root.commandPending || root.commandUnconfirmed ? 2000 : 10000; running: true; repeat: true
        triggeredOnStart: true
        onTriggered: loadData()
    }

    function loadData() {
        var xhr = new XMLHttpRequest()
        xhr.open("GET", apiBase + "/data")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                try {
                    var p = JSON.parse(xhr.responseText)
                    carData = p
                    if (p.status === "loading" || p.status === "connecting") {
                        lastError = ""; loading = true
                    } else if (p.status === "error") {
                        lastError = p.error || "Erreur inconnue"; loading = false
                    } else {
                        lastError = ""; loading = false
                    }
                } catch(e) {
                    lastError = "Réponse invalide du daemon"; loading = false
                }
            } else {
                lastError = "Daemon non démarré.\nLancez: systemctl --user start polestar-plasmoid"
                loading = false
            }
        }
        xhr.send()
    }

    function saveConfig() {
        var xhr = new XMLHttpRequest()
        xhr.open("POST", apiBase + "/config")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.setRequestHeader("X-Polestar-Plasmoid", "1")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                editPass = ""
                saveError = ""
                showSettings = false
                loadData()
            } else {
                saveError = "La sauvegarde a échoué. Le daemon est-il démarré ?"
            }
        }
        var payload = {}
        if (editEmail) payload.username = editEmail
        if (editPass)  payload.password = editPass
        // Un VIN vidé est envoyé aussi : il redemande l'auto-détection
        if (editVin.trim() !== savedVin) payload.vin = editVin.trim()
        if (editLocation !== Boolean(carData && carData.show_location)) payload.show_location = editLocation
        if (editClimate !== climateControl) payload.climate_control = editClimate
        if (editLock !== lockControl) payload.lock_control = editLock
        if (editCharge !== chargeControl) payload.charge_control = editCharge
        if (Object.keys(payload).length === 0) { showSettings = false; return }
        xhr.send(JSON.stringify(payload))
    }

    // Demande au daemon d'interroger Polestar maintenant
    function refreshNow() {
        var xhr = new XMLHttpRequest()
        xhr.open("POST", apiBase + "/refresh")
        xhr.setRequestHeader("X-Polestar-Plasmoid", "1")
        xhr.onreadystatechange = function() {
            if (xhr.readyState === XMLHttpRequest.DONE) loadData()
        }
        xhr.send()
    }

    function sendCommand(action, level) {
        confirming = ""
        commandError = ""
        var path = { start: "/climate", stop: "/climate", lock: "/lock", unlock: "/lock", limit: "/charge" }[action]
        var body = { action: action }
        if (action === "start") body.temperature = Plasmoid.configuration.climateTemp
        if (action === "limit") body.level = level
        var xhr = new XMLHttpRequest()
        xhr.open("POST", apiBase + path)
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.setRequestHeader("X-Polestar-Plasmoid", "1")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 202) limitDraft = 0
            else
                commandError = xhr.status === 429 ? "Non envoyée : attendez quelques secondes entre deux commandes."
                             : xhr.status === 409 ? "Non envoyée : pas encore connecté à la voiture. Réessayez après un rafraîchissement."
                             : xhr.status === 403 ? "Non envoyée : cette commande est désactivée dans les réglages."
                             : "Non envoyée : le daemon ne répond pas correctement."
            loadData()
        }
        xhr.send(JSON.stringify(body))
    }

    function toggleSettings() {
        if (!showSettings) {
            savedVin = (carData && carData.car && carData.car.vin) || ""
            editEmail = ""; editPass = ""; editVin = savedVin
            editLocation = Boolean(carData && carData.show_location)
            editClimate = climateControl
            editLock = lockControl
            editCharge = chargeControl
            saveError = ""
        }
        showSettings = !showSettings
    }

    // ── Icône compacte ────────────────────────────────────────────────────────
    compactRepresentation: Item {
        implicitWidth:  Kirigami.Units.iconSizes.medium
        implicitHeight: Kirigami.Units.iconSizes.medium

        Kirigami.Icon {
            anchors.fill: parent; anchors.margins: 2
            source: Qt.resolvedUrl("../icons/polestar.svg"); fallback: "car"
            opacity: !hasData ? 0.4 : lastError !== "" ? 0.6 : 1.0
            Behavior on opacity { NumberAnimation { duration: 300 } }
        }

        Rectangle {
            visible: Boolean(hasData && carData.battery.level_pct !== null)
            anchors { bottom: parent.bottom; right: parent.right; bottomMargin: -1; rightMargin: -2 }
            width: lbl.implicitWidth + 5
            height: Kirigami.Units.gridUnit * 0.72
            radius: 3
            color: batteryColor(carData && carData.battery ? carData.battery.level_pct : 0)
            PlasmaComponents.Label {
                id: lbl; anchors.centerIn: parent
                text: (carData && carData.battery) ? (carData.battery.level_pct + "%") : "?"
                font.pixelSize: parent.height * 0.72; font.bold: true; color: "white"
            }
        }

        PlasmaComponents.BusyIndicator {
            anchors.centerIn: parent; visible: loading && !hasData; running: visible
            width: parent.width * 0.7; height: width
        }

        MouseArea { anchors.fill: parent; onClicked: root.expanded = !root.expanded }
    }

    // ── Fenêtre ───────────────────────────────────────────────────────────────
    fullRepresentation: Item {
        implicitWidth:  Kirigami.Units.gridUnit * 22
        implicitHeight: Kirigami.Units.gridUnit * 34
        Layout.minimumWidth:  Kirigami.Units.gridUnit * 20
        Layout.minimumHeight: Kirigami.Units.gridUnit * 33
        Layout.preferredWidth:  implicitWidth
        Layout.preferredHeight: implicitHeight

        // Fond noir de la vue principale ; les réglages gardent le thème de Plasma
        Rectangle { anchors.fill: parent; color: "black"; visible: !showSettings }

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            // ── Barre du haut ──────────────────────────────────────────────────
            RowLayout {
                Layout.fillWidth: true
                Layout.margins: Kirigami.Units.smallSpacing
                Layout.leftMargin: Kirigami.Units.largeSpacing
                spacing: 0
                PlasmaExtras.Heading {
                    level: 3; text: "Réglages"; visible: showSettings
                }
                Item { Layout.fillWidth: true }
                PlasmaComponents.Label {
                    visible: !showSettings && text !== ""
                    text: root.refreshing ? "Mise à jour…"
                          : carData && carData.last_update ? Qt.formatTime(new Date(carData.last_update), "hh:mm") : ""
                    color: dimColor; font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                    rightPadding: Kirigami.Units.smallSpacing
                }
                BarButton {
                    visible: !showSettings
                    enabled: !root.refreshing
                    iconName: "view-refresh"; label: "Rafraîchir"
                    onClicked: refreshNow()
                }
                BarButton {
                    iconName: showSettings ? "go-previous" : "configure"; label: showSettings ? "Retour" : "Réglages"
                    onClicked: toggleSettings()
                }
            }

            // ── Mode Configuration ─────────────────────────────────────────────
            Flickable {
                visible: showSettings
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentHeight: settingsCol.implicitHeight
                clip: true

                ColumnLayout {
                    id: settingsCol
                    width: parent.width - Kirigami.Units.largeSpacing * 2
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: Kirigami.Units.largeSpacing

                    Item { height: Kirigami.Units.mediumSpacing }

                    // ── Apparence (appliquée tout de suite) ────────────────────
                    PlasmaExtras.Heading { text: "Apparence de la voiture"; level: 4 }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Kirigami.Units.gridUnit * 8
                        color: "black"
                        Image {
                            anchors.centerIn: parent
                            height: Math.min(parent.width - Kirigami.Units.gridUnit * 2, parent.height * 2)
                            rotation: -90
                            source: carImage
                            fillMode: Image.PreserveAspectFit
                            smooth: true; mipmap: true
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        PlasmaComponents.Label { text: "Modèle"; opacity: 0.6 }
                        PlasmaComponents.ComboBox {
                            Layout.fillWidth: true
                            textRole: "label"
                            model: carModels
                            currentIndex: Math.max(0, indexOfKey(carModels, Plasmoid.configuration.carModel))
                            onActivated: function(index) { Plasmoid.configuration.carModel = carModels[index].key }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: Kirigami.Units.smallSpacing
                        PlasmaComponents.Label {
                            text: "Couleur : " + carColors[indexOfKey(carColors, carColor)].label; opacity: 0.6
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: Kirigami.Units.smallSpacing
                            Repeater {
                                model: carColors
                                delegate: QQC2.AbstractButton {
                                    id: swatch
                                    required property var modelData
                                    width: Kirigami.Units.gridUnit * 1.7; height: width
                                    checked: carColor === modelData.key
                                    hoverEnabled: true
                                    Accessible.name: modelData.label
                                    PlasmaComponents.ToolTip.text: modelData.label
                                    PlasmaComponents.ToolTip.visible: hovered
                                    onClicked: Plasmoid.configuration.carColor = modelData.key
                                    contentItem: null
                                    background: Rectangle {
                                        radius: width / 2
                                        color: "transparent"
                                        border.width: swatch.checked || swatch.visualFocus ? 2 : 0
                                        border.color: Kirigami.Theme.highlightColor
                                        Rectangle {
                                            anchors.fill: parent; anchors.margins: 4
                                            radius: width / 2
                                            color: swatch.modelData.swatch
                                            border.width: 1
                                            border.color: Qt.alpha(Kirigami.Theme.textColor, swatch.hovered ? 0.8 : 0.35)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    PlasmaExtras.Heading { text: "Paramètres API"; level: 4 }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        PlasmaComponents.Label { text: "Email Polestar ID"; opacity: 0.6 }
                        PlasmaComponents.TextField {
                            Layout.fillWidth: true
                            placeholderText: (carData && carData.car && carData.car.username) || "email@exemple.com"
                            text: editEmail
                            onTextEdited: editEmail = text
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        PlasmaComponents.Label { text: "Mot de passe"; opacity: 0.6 }
                        PlasmaComponents.TextField {
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "••••••••"
                            text: editPass
                            onTextEdited: editPass = text
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        PlasmaComponents.Label { text: "VIN du véhicule"; opacity: 0.6 }
                        PlasmaComponents.TextField {
                            Layout.fillWidth: true
                            placeholderText: "Auto-détection si vide"
                            text: editVin
                            onTextEdited: editVin = text
                        }
                    }

                    PlasmaComponents.CheckBox {
                        Layout.fillWidth: true
                        text: "Afficher la position de la voiture"
                        checked: editLocation
                        onToggled: editLocation = checked
                    }

                    PlasmaComponents.CheckBox {
                        Layout.fillWidth: true
                        text: "Permettre de commander la climatisation"
                        checked: editClimate
                        onToggled: editClimate = checked
                    }

                    PlasmaComponents.CheckBox {
                        Layout.fillWidth: true
                        text: "Permettre de changer la limite de charge"
                        checked: editCharge
                        onToggled: editCharge = checked
                    }

                    PlasmaComponents.CheckBox {
                        Layout.fillWidth: true
                        text: "Permettre de verrouiller et déverrouiller"
                        checked: editLock
                        onToggled: editLock = checked
                    }
                    PlasmaComponents.Label {
                        Layout.fillWidth: true; wrapMode: Text.WordWrap; opacity: 0.6
                        visible: editLock
                        text: "Toute personne ou tout programme qui a accès à votre session ouverte pourra déverrouiller la voiture."
                        font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                    }

                    PlasmaComponents.Button {
                        Layout.fillWidth: true
                        text: "Sauvegarder la configuration"
                        highlighted: true
                        onClicked: saveConfig()
                    }

                    Kirigami.InlineMessage {
                        Layout.fillWidth: true
                        type: saveError !== "" ? Kirigami.MessageType.Error : Kirigami.MessageType.Information
                        text: saveError !== "" ? saveError : "La connexion sera refaite dès la sauvegarde."
                        visible: true
                    }

                    Item { Layout.fillHeight: true }
                }
            }

            // ── Vue principale ─────────────────────────────────────────────────
            ColumnLayout {
                visible: !showSettings
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: Kirigami.Units.largeSpacing
                Layout.topMargin: 0
                spacing: Kirigami.Units.largeSpacing

                // Résumé et voiture
                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Kirigami.Units.gridUnit * 12.5

                    ColumnLayout {
                        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; right: carImg.left }
                        anchors.leftMargin: Kirigami.Units.largeSpacing
                        spacing: 0
                        BigText { text: hasData && carData.battery.level_pct !== null ? Math.round(carData.battery.level_pct) + "%" : "--" }
                        BigText { text: fmtKm(hasData ? carData.battery.range_km : null) }
                        Rectangle {
                            id: gauge
                            readonly property real pct: hasData ? Math.max(0, Math.min(100, carData.battery.level_pct || 0)) : 0
                            Layout.topMargin: Kirigami.Units.largeSpacing
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 7.5
                            Layout.preferredHeight: Kirigami.Units.gridUnit * 2.4
                            color: tileColor
                            Rectangle {
                                height: parent.height; width: parent.width * gauge.pct / 100
                                color: gauge.pct <= 10 ? "#E5342B" : accent
                                Behavior on width { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
                            }
                            // Limite de charge
                            Rectangle {
                                visible: Boolean(hasData && carData.battery.charge_limit_pct && carData.battery.charge_limit_pct < 100)
                                x: visible ? parent.width * carData.battery.charge_limit_pct / 100 : 0
                                width: 1; height: parent.height; color: dimColor
                            }
                        }
                        Item { Layout.fillHeight: true }
                        PlasmaComponents.Label {
                            Layout.fillWidth: true; elide: Text.ElideRight
                            text: (carData && carData.car && carData.car.model) || "Polestar"; color: dimColor
                        }
                        PlasmaComponents.Label {
                            Layout.fillWidth: true; elide: Text.ElideRight
                            text: hasData ? chargingStatusText() : loading ? "Connexion à Polestar…" : "Aucune donnée"
                            color: "white"
                        }
                    }

                    Image {
                        id: carImg
                        anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
                        anchors.rightMargin: Kirigami.Units.gridUnit
                        width: height * 340 / 760
                        source: carImage
                        fillMode: Image.PreserveAspectFit
                        smooth: true; mipmap: true; asynchronous: true
                        opacity: hasData ? 1 : 0.5
                    }
                }

                PlasmaComponents.Label {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    Layout.leftMargin: Kirigami.Units.largeSpacing
                    visible: lastError !== ""
                    text: hasData && carData.last_update
                          ? lastError + "\nDonnées du " + Qt.formatDateTime(new Date(carData.last_update), "d MMM, hh:mm") + "."
                          : lastError
                    color: accent
                }

                // ── Accueil : tuiles ───────────────────────────────────────────
                GridLayout {
                    visible: page === ""
                    enabled: hasData
                    opacity: hasData ? 1 : 0.4
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    columns: 2; uniformCellWidths: true; uniformCellHeights: true
                    columnSpacing: 5; rowSpacing: 5

                    Tile {
                        key: "exterior"; title: "Extérieur"
                        readonly property int openCount: hasData && carData.exterior ? carData.exterior.open.length : 0
                        value: isPending(["lock", "unlock"]) ? "Envoi…" : lockText()
                        note: openCount ? openCount + (openCount > 1 ? " ouverts" : " ouvert") : ""
                        active: isUnlocked() || openCount > 0
                        iconName: isUnlocked() ? "unlocked" : "locked"
                    }
                    Tile {
                        key: "climate"; title: "Climat"
                        value: isPending(["start", "stop"]) ? "Envoi…" : climateText()
                        note: hasData && carData.climate && carData.climate.active && carData.climate.time_remaining_min
                              ? carData.climate.time_remaining_min + " min" : ""
                        active: Boolean(hasData && carData.climate && carData.climate.active)
                        iconName: "fan"
                    }
                    Tile {
                        key: "charge"; title: "Charge"
                        value: isPending(["limit"]) ? "Envoi…" : carLimit ? "Limite de " + carData.battery.charge_limit_pct + "%" : pluggedText()
                        note: isCharging() ? chargePowerText() : ""
                        active: isCharging()
                        iconName: "charge"
                    }
                    Tile {
                        key: "location"; title: "Emplacement"
                        value: !hasData ? "--" : !carData.show_location ? "Désactivé"
                               : carData.location ? locationAge() : "Inconnu"
                        note: outsideTempText()
                        iconName: "pin"
                    }
                    Tile {
                        key: "distance"; title: "Kilométrage"
                        value: odometerText()
                        iconName: "road"
                    }
                    Tile {
                        key: "health"; title: "Santé"
                        value: healthSummaryText()
                        note: hasData && carData.software && carData.software.available ? "Mise à jour" : ""
                        iconName: "service"
                    }
                }

                // ── Détails d'une tuile ────────────────────────────────────────
                Rectangle {
                    visible: page !== ""
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: tileColor

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: Kirigami.Units.largeSpacing
                        spacing: Kirigami.Units.largeSpacing

                        RowLayout {
                            Layout.fillWidth: true
                            BarButton { iconName: "go-previous"; label: "Retour"; onClicked: page = "" }
                            PlasmaComponents.Label {
                                Layout.fillWidth: true; color: "white"; font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.2
                                text: ({ exterior: "Extérieur", climate: "Climat", charge: "Charge", location: "Emplacement",
                                         distance: "Kilométrage", health: "Santé" })[page] || ""
                            }
                        }

                        Flickable {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            contentHeight: details.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            QQC2.ScrollBar.vertical: QQC2.ScrollBar {}

                            ColumnLayout {
                                id: details
                                width: parent.width - Kirigami.Units.smallSpacing * 2  // place de la barre de défilement
                                spacing: Kirigami.Units.smallSpacing * 1.5

                                // Résultat de la dernière commande
                                PlasmaComponents.Label {
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                                    Layout.bottomMargin: Kirigami.Units.smallSpacing
                                    visible: text !== ""
                                    text: ["exterior", "climate", "charge"].indexOf(page) < 0 ? ""
                                          : commandError !== "" ? commandError : commandText(page)
                                    color: commandError !== "" || (command && command.state === "error") ? accent : "white"
                                }

                                // Limite de charge
                                ColumnLayout {
                                    id: limitBox
                                    readonly property int level: limitDraft || carLimit || 80
                                    visible: page === "charge" && chargeControl
                                    enabled: !commandPending
                                    Layout.fillWidth: true; Layout.bottomMargin: Kirigami.Units.largeSpacing
                                    RowLayout {
                                        Layout.fillWidth: true; spacing: 5
                                        ActionButton {
                                            text: "−"; Accessible.name: "Baisser la limite de charge"; enabled: limitBox.level > 50
                                            onClicked: limitDraft = Math.max(50, Math.ceil(limitBox.level / 5) * 5 - 5)
                                        }
                                        PlasmaComponents.Label {
                                            Layout.fillWidth: true; Layout.preferredWidth: 1
                                            horizontalAlignment: Text.AlignHCenter; color: "white"
                                            font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6
                                            text: limitBox.level + "%"
                                        }
                                        ActionButton {
                                            text: "+"; Accessible.name: "Monter la limite de charge"; enabled: limitBox.level < 100
                                            onClicked: limitDraft = Math.min(100, Math.floor(limitBox.level / 5) * 5 + 5)
                                        }
                                    }
                                    ActionButton {
                                        text: limitDraft && limitDraft !== carLimit ? "Limiter la charge à " + limitDraft + "%" : "Limite actuelle"
                                        primary: true
                                        enabled: limitDraft !== 0 && limitDraft !== carLimit
                                        onClicked: sendCommand("limit", limitDraft)
                                    }
                                    PlasmaComponents.Label {
                                        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: dimColor
                                        visible: Boolean(isCharging() && limitDraft && limitDraft <= carData.battery.level_pct)
                                        text: "La batterie a déjà atteint ce niveau : la charge en cours devrait s'arrêter."
                                        font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                    }
                                }

                                Repeater {
                                    model: detailRows(page)
                                    delegate: RowLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: Kirigami.Units.largeSpacing
                                        PlasmaComponents.Label {
                                            text: modelData.label; color: dimColor; Layout.alignment: Qt.AlignTop
                                        }
                                        PlasmaComponents.Label {
                                            Layout.fillWidth: true
                                            horizontalAlignment: Text.AlignRight; wrapMode: Text.WordWrap
                                            text: modelData.value; color: modelData.alert ? accent : "white"
                                        }
                                    }
                                }

                                // Verrouillage. Deux boutons : l'état affiché peut dater de plusieurs minutes.
                                RowLayout {
                                    visible: page === "exterior" && lockControl && confirming === ""
                                    enabled: !commandPending
                                    Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.largeSpacing
                                    spacing: 5
                                    ActionButton { text: "Verrouiller"; primary: true; onClicked: sendCommand("lock") }
                                    ActionButton { text: "Déverrouiller…"; onClicked: { commandError = ""; confirming = "unlock" } }
                                }
                                ColumnLayout {
                                    visible: page === "exterior" && confirming === "unlock"
                                    Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.largeSpacing
                                    PlasmaComponents.Label {
                                        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "white"
                                        text: "Déverrouiller la voiture maintenant ?"
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true; spacing: 5
                                        ActionButton { text: "Déverrouiller"; primary: true; enabled: !commandPending; onClicked: sendCommand("unlock") }
                                        ActionButton { text: "Annuler"; onClicked: confirming = "" }
                                    }
                                }

                                // Climatisation
                                RowLayout {
                                    visible: page === "climate" && climateControl && confirming === ""
                                    enabled: !commandPending
                                    Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.largeSpacing
                                    spacing: 5
                                    ActionButton { text: "Démarrer…"; primary: true; onClicked: { commandError = ""; confirming = "start" } }
                                    ActionButton { text: "Arrêter"; onClicked: sendCommand("stop") }
                                }
                                ColumnLayout {
                                    visible: page === "climate" && confirming === "start"
                                    Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.largeSpacing
                                    RowLayout {
                                        id: tempRow
                                        readonly property int temp: Plasmoid.configuration.climateTemp
                                        Layout.fillWidth: true; spacing: 5
                                        ActionButton {
                                            text: "−"; Accessible.name: "Baisser la température"; enabled: tempRow.temp > 16
                                            onClicked: Plasmoid.configuration.climateTemp = tempRow.temp - 1
                                        }
                                        PlasmaComponents.Label {
                                            Layout.fillWidth: true; Layout.preferredWidth: 1
                                            horizontalAlignment: Text.AlignHCenter; color: "white"
                                            font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.6
                                            text: tempRow.temp + " °C"
                                        }
                                        ActionButton {
                                            text: "+"; Accessible.name: "Monter la température"; enabled: tempRow.temp < 28
                                            onClicked: Plasmoid.configuration.climateTemp = tempRow.temp + 1
                                        }
                                    }
                                    PlasmaComponents.Label {
                                        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: dimColor
                                        visible: Boolean(hasData && carData.battery.charger_connected !== "CONNECTED")
                                        text: "La voiture n'est pas branchée : la batterie sera utilisée."
                                        font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true; spacing: 5
                                        ActionButton { text: "Démarrer"; primary: true; enabled: !commandPending; onClicked: sendCommand("start") }
                                        ActionButton { text: "Annuler"; onClicked: confirming = "" }
                                    }
                                }

                                PlasmaComponents.Label {
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap; color: dimColor
                                    visible: (page === "exterior" && !lockControl) || (page === "climate" && !climateControl)
                                             || (page === "charge" && !chargeControl)
                                             || Boolean(page === "location" && hasData && !carData.show_location)
                                    text: page === "exterior" ? "Pour verrouiller d'ici, activez la commande dans les réglages."
                                        : page === "climate"  ? "Pour climatiser d'ici, activez la commande dans les réglages."
                                        : page === "charge"   ? "Pour changer la limite d'ici, activez la commande dans les réglages."
                                                              : "Pour voir la position de la voiture, activez-la dans les réglages."
                                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                }

                                ActionButton {
                                    visible: Boolean(page === "location" && hasData && carData.show_location && carData.location)
                                    Layout.topMargin: Kirigami.Units.largeSpacing
                                    text: "Voir sur OpenStreetMap"; primary: true
                                    onClicked: {
                                        var p = carData.location
                                        Qt.openUrlExternally("https://www.openstreetmap.org/?mlat=" + p.lat + "&mlon=" + p.lon
                                                             + "#map=17/" + p.lat + "/" + p.lon)
                                    }
                                }
                                RowLayout {
                                    visible: page === "health"
                                    Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.largeSpacing
                                    spacing: 5
                                    ActionButton { text: "Mon compte"; onClicked: Qt.openUrlExternally("https://www.polestar.com/fr-ca/login/profile/") }
                                    ActionButton { text: "Polestar.com"; onClicked: Qt.openUrlExternally("https://www.polestar.com/fr-ca/") }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    component BigText: PlasmaComponents.Label {
        color: "white"
        font.pointSize: Kirigami.Theme.defaultFont.pointSize * 2.3
        font.letterSpacing: -0.5
        lineHeight: 0.95
    }

    component BarButton: QQC2.AbstractButton {
        id: bar
        property string iconName: ""
        property string label: ""
        implicitWidth: Kirigami.Units.gridUnit * 1.8; implicitHeight: implicitWidth
        hoverEnabled: true
        opacity: enabled ? 1 : 0.4
        Accessible.name: label
        PlasmaComponents.ToolTip.text: label
        PlasmaComponents.ToolTip.visible: hovered
        contentItem: Item {
            Kirigami.Icon {
                anchors.centerIn: parent
                width: Kirigami.Units.iconSizes.small; height: width
                source: bar.iconName; isMask: true
                color: showSettings ? Kirigami.Theme.textColor : "white"
            }
        }
        background: Rectangle {
            color: Qt.alpha(showSettings ? Kirigami.Theme.textColor : "#ffffff", bar.down ? 0.25 : bar.hovered || bar.visualFocus ? 0.15 : 0)
        }
    }

    component ActionButton: QQC2.AbstractButton {
        id: act
        property bool primary: false
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        implicitHeight: Kirigami.Units.gridUnit * 2.2
        hoverEnabled: true
        opacity: enabled ? 1 : 0.4
        contentItem: PlasmaComponents.Label {
            text: act.text; color: act.primary ? "black" : "white"
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
        }
        background: Rectangle {
            color: act.primary ? (act.down || act.hovered ? Qt.lighter(accent, 1.2) : accent)
                               : (act.down || act.hovered ? "#5A5A5A" : "#454545")
            border.width: act.visualFocus ? 2 : 0; border.color: "white"
        }
    }

    component Tile: QQC2.AbstractButton {
        id: tile
        property string key: ""
        property string title: ""
        property string value: ""
        property string note: ""       // en bas à droite
        property string iconName: ""
        property bool   active: false  // fond orange
        Layout.fillWidth: true
        Layout.fillHeight: true
        hoverEnabled: true
        padding: Kirigami.Units.smallSpacing
        Accessible.name: title + " : " + value + (note ? ", " + note : "")
        onClicked: page = key
        background: Rectangle {
            color: tile.active ? (tile.hovered ? Qt.lighter(accent, 1.12) : accent)
                               : (tile.hovered ? Qt.lighter(tileColor, 1.25) : tileColor)
            border.width: tile.visualFocus ? 2 : 0; border.color: "white"
        }
        contentItem: Item {
            Column {
                id: tileText
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: Kirigami.Units.smallSpacing }
                PlasmaComponents.Label {
                    width: parent.width; elide: Text.ElideRight
                    text: tile.title; color: tile.active ? "black" : dimColor
                }
                PlasmaComponents.Label {
                    width: parent.width; elide: Text.ElideRight
                    text: tile.value; color: tile.active ? "black" : accent
                }
            }
            Image {
                anchors { left: parent.left; bottom: parent.bottom; margins: Kirigami.Units.smallSpacing }
                width: Math.max(0, Math.min(Kirigami.Units.gridUnit * 1.7, parent.height - tileText.height - Kirigami.Units.smallSpacing * 2.5))
                height: width
                sourceSize: Qt.size(width * 2, height * 2)
                source: iconSource(tile.iconName, tile.active ? "black" : "white")
                smooth: true; mipmap: true
            }
            PlasmaComponents.Label {
                anchors { right: parent.right; bottom: parent.bottom; margins: Kirigami.Units.smallSpacing }
                text: tile.note; color: tile.active ? "black" : "white"
            }
        }
    }

    // Icônes au trait, dans un carré de 48 ; dessinées ici pour suivre la couleur de la tuile
    readonly property var iconShapes: ({
        locked: "<path d='M8 22h32v22H8zM14 22v-8a10 10 0 0 1 20 0v8'/>",
        unlocked: "<path d='M8 22h32v22H8zM14 22v-9a10 10 0 0 1 20 0v3'/>",
        fan: "<circle cx='24' cy='24' r='3'/><path d='M24 21c-6-5-6-16 2-16s9 9 0 16M27 24c5-6 16-6 16 2s-9 9-16 0M24 27c6 5 6 16-2 16s-9-9 0-16M21 24c-5 6-16 6-16-2s9-9 16 0'/>",
        charge: "<circle cx='24' cy='24' r='20'/><path d='M27 11 15 27h8l-2 10 12-16h-8z'/>",
        pin: "<path d='M24 45C14 33 9 26 9 19a15 15 0 0 1 30 0c0 7-5 14-15 26z'/><circle cx='24' cy='19' r='5.5'/>",
        road: "<path d='M16 5 6 43M32 5l10 38M24 6v6M24 20v7M24 35v8'/>",
        service: "<path d='M41 13a11 11 0 0 1-14 13L13 41a4.5 4.5 0 0 1-6-6l15-14A11 11 0 0 1 35 7l-6 6 1 5 5 1z'/>"
    })
    function iconSource(name, color) {
        return "data:image/svg+xml;utf8," + encodeURIComponent(
            "<svg xmlns='http://www.w3.org/2000/svg' width='48' height='48' viewBox='0 0 48 48'><g fill='none' stroke='" + color
            + "' stroke-width='2.2' stroke-linejoin='round' stroke-linecap='round'>" + (iconShapes[name] || "") + "</g></svg>")
    }

    // ── Textes ────────────────────────────────────────────────────────────────
    function detailRows(which) {
        if (!hasData) return []
        var rows = []
        function add(label, value, alert) { rows.push({ label: label, value: value, alert: Boolean(alert) }) }
        function given(v) { return v !== null && v !== undefined }
        var b = carData.battery
        if (which === "exterior") {
            add("Verrouillage", lockText(), isUnlocked())
            var parts = [["Portières", "door_"], ["Fenêtres", "window_"], ["Coffre, capot, port", ""]]
            parts.forEach(function(p) { var t = openText(p[1]); add(p[0], t, t.indexOf("Ouvert") === 0) })
            if (carData.availability) add("Connexion", availabilityText())
        } else if (which === "climate") {
            add("Climatisation", climateText() + (carData.climate && carData.climate.active && carData.climate.time_remaining_min
                                                  ? " (" + carData.climate.time_remaining_min + " min)" : ""))
            if (outsideTempText()) add("Température extérieure", outsideTempText())
        } else if (which === "charge") {
            add("État", chargingStatusText() || "--", b.charging_status === "ERROR")
            add("Borne", pluggedText(), b.charger_connected === "FAULT")
            if (b.charging_power_w) add("Puissance", chargePowerText())
            add("Charge complète", timeToFullText())
            if (b.charge_limit_pct) add("Limite de charge", b.charge_limit_pct + "%" + (b.amp_limit_a ? " / " + b.amp_limit_a + " A" : ""))
            add("Autonomie", fmtKm(b.range_km))
            add("Autonomie à 100%", fmtKm(b.estimated_full_range_km))
            if (given(b.avg_consumption_kwh100)) add("Consommation moyenne", b.avg_consumption_kwh100 + " kWh/100 km")
            if (b.updated) add("Transmis par la voiture", fmtAge(b.updated))
        } else if (which === "location") {
            if (carData.show_location) add("Position", carData.location ? locationAge() : "Inconnue")
            if (outsideTempText()) add("Température extérieure", outsideTempText())
        } else if (which === "distance") {
            var o = carData.odometer || {}
            add("Odomètre", odometerText())
            if (given(o.trip_auto_km))   add("Trajet automatique", fmtDist(o.trip_auto_km))
            if (given(o.trip_manual_km)) add("Trajet manuel", fmtDist(o.trip_manual_km))
        } else if (which === "health") {
            var h = carData.health || {}
            var next = []
            if (given(h.days_to_service)) next.push(h.days_to_service + " j")
            if (given(h.distance_to_service_km)) next.push(fmtKm(h.distance_to_service_km))
            add("Prochain entretien", next.length ? next.join(" / ") : "--")
            var levels = [["Liquide de frein", h.brake_fluid], ["Refroidissement", h.coolant],
                          ["Lave-glace", h.washer_fluid], ["Batterie 12 V", h.battery_12v]]
            levels.forEach(function(w) { add(w[0], fmtWarning(w[1]), w[1] && w[1] !== "NO_WARNING") })
            var n = (h.failed_lights || []).length
            add("Feux", !carData.health ? "--" : n ? n + " en panne" : "Normal", n > 0)
            var sw = carData.software
            if (sw) add("Logiciel", (sw.installed || "?") + (sw.available ? " → " + sw.available : ""), sw.available)
            var car = carData.car || {}
            if (car.model_year) add("Année", car.model_year)
            if (car.vin) add("VIN", "…" + car.vin.slice(-6))
        }
        return rows
    }
    function locationAge() { return carData.location.updated ? fmtAge(carData.location.updated) : "Connu" }
    function isPending(actions) { return commandPending && actions.indexOf(command.action) >= 0 }
    function isUnlocked() { return Boolean(hasData && carData.exterior && carData.exterior.lock === "UNLOCKED") }
    function isCharging() {
        return Boolean(hasData && ["CHARGING", "SMART_CHARGING"].indexOf(carData.battery.charging_status) >= 0)
    }
    function pluggedText() {
        var c = hasData ? carData.battery.charger_connected : null
        return c === "CONNECTED" ? "Branchée" : c === "DISCONNECTED" ? "Débranchée" : c === "FAULT" ? "Défaut" : "--"
    }
    function chargePowerText() {
        if (!hasData || !carData.battery.charging_power_w) return ""
        var t = carData.battery.charging_type
        return Number(carData.battery.charging_power_w / 1000).toLocaleString(Qt.locale("fr-CA"), "f", 1) + " kW"
               + (t && t !== "NONE" ? " " + t : "")
    }
    function timeToFullText() {
        var b = carData.battery, m = b.time_to_full_min
        if (m === null || m === undefined) return "--"
        // 0 veut aussi dire « pas en charge »
        if (m === 0) return b.level_pct >= 100 || b.charging_status === "DONE" ? "Terminée" : "--"
        return m >= 60 ? Math.floor(m / 60) + " h " + (m % 60) + " min" : m + " min"
    }
    function outsideTempText() {
        if (!hasData || carData.outside_temp_c === null || carData.outside_temp_c === undefined) return ""
        return Math.round(carData.outside_temp_c) + " °C"
    }
    function odometerText() {
        return hasData && carData.odometer && carData.odometer.km !== null
               ? Number(carData.odometer.km).toLocaleString(Qt.locale("fr-CA"), "f", 0) + " km" : "--"
    }
    function fmtKm(v) { return (v === null || v === undefined) ? "--" : Math.round(v) + " km" }
    function batteryColor(pct) {
        var n = Number(pct) || 0
        return n > 50 ? "#27ae60" : n > 20 ? "#f39c12" : "#e74c3c"
    }
    function fmtDist(v) { return Number(v).toLocaleString(Qt.locale("fr-CA"), "f", 1) + " km" }
    // carData est relu toutes les 10 s : l'âge affiché suit
    function fmtAge(iso) {
        if (!iso) return "--"
        var min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000))
        if (min < 2)    return "à l'instant"
        if (min < 60)   return "il y a " + min + " min"
        if (min < 1440) return "il y a " + Math.floor(min / 60) + " h"
        return "il y a " + Math.floor(min / 1440) + " j"
    }
    function chargingStatusText() {
        if (!hasData) return ""
        var s = carData.battery.charging_status
        var t = { CHARGING: "En charge", SMART_CHARGING: "Charge intelligente", SMART_CHARGING_PAUSED: "Charge en pause",
                  DONE: "Charge terminée", SCHEDULED: "Charge programmée", IDLE: "Charge inactive",
                  DISCHARGING: "Décharge", ERROR: "Erreur de charge" }
        return s ? (t[s] || s) : ""
    }
    function lockText() {
        var l = hasData && carData.exterior ? carData.exterior.lock : null
        return l === "LOCKED" ? "Verrouillée" : l === "UNLOCKED" ? "Déverrouillée" : "--"
    }
    // prefix : "door_", "window_" ou "" pour le coffre, le capot, le port de charge et le toit
    function openText(prefix) {
        if (!hasData || !carData.exterior || !carData.exterior.known) return "--"
        var names = { front_left: "av. gauche", front_right: "av. droite", rear_left: "arr. gauche", rear_right: "arr. droite",
                      hood: "capot", tailgate: "coffre", charge_port: "port de charge", sunroof: "toit" }
        var found = []
        carData.exterior.open.forEach(function(k) {
            var corner = k.indexOf("door_") === 0 || k.indexOf("window_") === 0
            if (prefix ? k.indexOf(prefix) === 0 : !corner)
                found.push(names[prefix ? k.slice(prefix.length) : k] || k)
        })
        return found.length ? "Ouvert : " + found.join(", ") : prefix ? "Fermées" : "Fermés"
    }
    // Résultat de la dernière commande, pendant 10 minutes
    function commandText(which) {
        if (!command || Date.now() - new Date(command.at).getTime() > 600000) return ""
        var labels = which === "climate" ? { start: "Démarrage", stop: "Arrêt" }
                   : which === "charge" ? { limit: "Limite de " + command.value + "%" } : { lock: "Verrouillage", unlock: "Déverrouillage" }
        return labels[command.action] ? labels[command.action] + " : " + command.message : ""
    }
    function climateText() {
        if (!hasData || !carData.climate || !carData.climate.status) return "--"
        var c = carData.climate
        if (!c.active) return c.status === "START_ATTEMPT" || c.status === "START_AFTER_DELAY" ? "Démarrage…" : "Désactivé"
        return c.action === "HEATING" ? "Chauffage" : c.action === "COOLING" || c.action === "COOLING_FAST" ? "Refroidissement" : "En marche"
    }
    function availabilityText() {
        if (!hasData || !carData.availability) return "--"
        var a = carData.availability
        if (a.usage === "DRIVING") return "En route"
        if (a.status === "AVAILABLE") return "En ligne"
        if (a.status !== "UNAVAILABLE") return "--"
        var why = { NO_INTERNET: "sans réseau", POWER_SAVING_MODE: "économie d'énergie", CAR_IN_USE: "en utilisation",
                    OTA_INSTALLATION_IN_PROGRESS: "mise à jour", SERVICE_MODE_ACTIVE: "en entretien" }
        return "Hors ligne" + (why[a.reason] ? " (" + why[a.reason] + ")" : "")
    }
    function healthProblems() {
        var h = carData.health
        return [h.brake_fluid, h.coolant, h.washer_fluid, h.battery_12v].some(function(w) { return w && w !== "NO_WARNING" })
               || (h.failed_lights || []).length > 0
    }
    function healthSummaryText() {
        if (!hasData || !carData.health) return "--"
        var sw = carData.health.service_warning || ""
        if (sw.indexOf("OVERDUE") >= 0) return "Entretien en retard"
        if (sw.indexOf("ALMOST")  >= 0) return "Entretien bientôt"
        if (/_TIME$/.test(sw))          return "Entretien requis"
        if (healthProblems())           return "À vérifier"
        return sw === "NO_WARNING" ? "OK" : "--"
    }
    function fmtWarning(val) {
        if (!val) return "--"
        return { NO_WARNING: "Normal", TOO_LOW: "Trop bas", CRITICALLY_LOW: "Critique" }[val] || "" + val
    }
}
