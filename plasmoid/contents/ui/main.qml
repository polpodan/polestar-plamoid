/*
 * Polestar Hub — KDE Plasma 6  v2.3
 * - Compatible daemon v2.3 (lecture seule, sauf la climatisation si activée)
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

    // Climatisation à distance (désactivée par défaut)
    property bool   confirmClimate: false
    property string climateError: ""
    readonly property bool climateControl: Boolean(carData && carData.climate_control)
    readonly property var  command: (carData && carData.command) || null
    readonly property bool commandPending: Boolean(command && command.state === "pending")

    readonly property string apiBase: "http://127.0.0.1:47268"

    // Formulaire settings
    property string editEmail: ""
    property string editPass:  ""
    property string editVin:   ""
    property string savedVin:  ""
    property bool   editLocation: false
    property bool   editClimate: false

    // Apparence : enregistrée par le widget, sans passer par le daemon.
    // Les images images/cars/<modèle>_<couleur>.jpg viennent de tools/make_car_images.py.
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
    readonly property url carImage: Qt.resolvedUrl("../images/cars/" + carModel + "_" + carColor + ".jpg")

    function indexOfKey(list, key) {
        return list.findIndex(function(e) { return e.key === key })
    }

    Timer {
        interval: root.refreshing || root.commandPending ? 2000 : 10000; running: true; repeat: true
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

    function sendClimate(action) {
        confirmClimate = false
        climateError = ""
        var xhr = new XMLHttpRequest()
        xhr.open("POST", apiBase + "/climate")
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.setRequestHeader("X-Polestar-Plasmoid", "1")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status !== 202)
                climateError = xhr.status === 429 ? "Non envoyée : attendez quelques secondes entre deux commandes."
                             : xhr.status === 409 ? "Non envoyée : pas encore connecté à la voiture. Réessayez après un rafraîchissement."
                             : xhr.status === 403 ? "Non envoyée : la climatisation à distance est désactivée."
                             : "Non envoyée : le daemon ne répond pas correctement."
            loadData()
        }
        xhr.send(JSON.stringify(action === "start"
                 ? { action: action, temperature: Plasmoid.configuration.climateTemp } : { action: action }))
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

    // ── Popup hub ─────────────────────────────────────────────────────────────
    fullRepresentation: PlasmaExtras.Representation {
        id: fullRep
        implicitWidth:  Kirigami.Units.gridUnit * 22
        implicitHeight: Kirigami.Units.gridUnit * 34

        header: PlasmaExtras.PlasmoidHeading {
            RowLayout {
                anchors.fill: parent
                Kirigami.Icon {
                    source: Qt.resolvedUrl("../icons/polestar.svg"); fallback: "car"
                    width: Kirigami.Units.iconSizes.small; height: width
                }
                PlasmaExtras.Heading {
                    level: 3
                    text: (carData && carData.car && carData.car.model) ? carData.car.model : "Polestar"
                    Layout.fillWidth: true
                }
                PlasmaComponents.Label {
                    text: (carData && carData.last_update)
                          ? Qt.formatTime(new Date(carData.last_update), "hh:mm") : ""
                    opacity: 0.6; font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                }
                PlasmaComponents.ToolButton {
                    icon.name: showSettings ? "go-previous" : "configure"
                    display: QQC2.AbstractButton.IconOnly
                    PlasmaComponents.ToolTip.text: showSettings ? "Retour" : "Réglages"
                    PlasmaComponents.ToolTip.visible: hovered
                    onClicked: {
                        if (!showSettings && carData && carData.car) {
                            savedVin = carData.car.vin || ""
                        }
                        if (!showSettings) {
                            emailField.text = "" // Laisser vide si inchangé
                            passField.text = ""
                            vinField.text = savedVin
                            editLocation = Boolean(carData && carData.show_location)
                            editClimate = climateControl
                            saveError = ""
                        }
                        showSettings = !showSettings
                    }
                }
                PlasmaComponents.ToolButton {
                    visible: !showSettings
                    enabled: !root.refreshing
                    icon.name: "view-refresh"; display: QQC2.AbstractButton.IconOnly
                    PlasmaComponents.ToolTip.text: root.refreshing ? "Rafraîchissement…" : "Rafraîchir"
                    PlasmaComponents.ToolTip.visible: hovered
                    onClicked: refreshNow()
                }
            }
        }

        // ── Contenu : image fixe + cartes scrollables ─────────────────────────
        contentItem: ColumnLayout {
            spacing: 0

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

                    Image {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.round(width * 0.42)
                        source: carImage
                        fillMode: Image.PreserveAspectCrop
                        smooth: true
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
                            id: emailField
                            Layout.fillWidth: true
                            placeholderText: (carData && carData.car && carData.car.username) || "email@exemple.com"
                            onTextChanged: editEmail = text
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        PlasmaComponents.Label { text: "Mot de passe"; opacity: 0.6 }
                        PlasmaComponents.TextField {
                            id: passField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "••••••••"
                            onTextChanged: editPass = text
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        PlasmaComponents.Label { text: "VIN du véhicule"; opacity: 0.6 }
                        PlasmaComponents.TextField {
                            id: vinField
                            Layout.fillWidth: true
                            placeholderText: "Auto-détection si vide"
                            onTextChanged: editVin = text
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

            // ── Photo de la voiture (fixe, hors du scroll) ────────────────────
            Item {
                visible: !showSettings
                Layout.fillWidth: true
                // Hauteur dynamique selon ratio 600×386, 0 si image non chargée
                Layout.preferredHeight: carImg.status === Image.Ready
                                        ? Math.round(width * 386 / 600) : 0
                clip: true

                Image {
                    id: carImg
                    anchors.fill: parent
                    source: carImage
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    asynchronous: true
                }

                // Dégradé bas pour fondu
                Rectangle {
                    visible: carImg.status === Image.Ready
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                    height: 36
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: "transparent" }
                        GradientStop { position: 1.0; color: Kirigami.Theme.backgroundColor }
                    }
                }
            }

            // ── Cartes scrollables ─────────────────────────────────────────────
            Flickable {
                visible: !showSettings
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentHeight: col.implicitHeight
                clip: true

                ColumnLayout {
                    id: col
                    width: parent.width
                    spacing: Kirigami.Units.largeSpacing

                    // Petit espace en haut
                    Item { height: Kirigami.Units.smallSpacing }

                    // Chargement
                    ColumnLayout {
                        visible: loading && !hasData; Layout.fillWidth: true; Layout.alignment: Qt.AlignHCenter
                        PlasmaComponents.BusyIndicator { Layout.alignment: Qt.AlignHCenter; running: true }
                        PlasmaComponents.Label {
                            Layout.alignment: Qt.AlignHCenter
                            text: "Connexion à l'API Polestar\u2026"; opacity: 0.7
                        }
                    }

                    // Erreur
                    Kirigami.InlineMessage {
                        visible: lastError !== ""; Layout.fillWidth: true
                        type: hasData ? Kirigami.MessageType.Warning : Kirigami.MessageType.Error
                        text: hasData && carData.last_update
                              ? lastError + "\nDonnées du " + Qt.formatDateTime(new Date(carData.last_update), "d MMM, hh:mm") + "."
                              : lastError
                        showCloseButton: false
                    }

                    // ── Batterie ──────────────────────────────────────────────
                    Kirigami.Card {
                        visible: hasData
                        Layout.fillWidth: true
                        contentItem: ColumnLayout {
                            spacing: Kirigami.Units.smallSpacing

                            RowLayout {
                                Kirigami.Icon { source: "battery"; width: Kirigami.Units.iconSizes.small; height: width }
                                PlasmaComponents.Label { text: "Batterie"; font.bold: true; Layout.fillWidth: true }
                                PlasmaComponents.Label {
                                    text: chargingStatusText(); color: chargingStatusColor()
                                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true; height: 8; radius: 4
                                color: Kirigami.Theme.backgroundColor
                                border.color: Kirigami.Theme.textColor; border.width: 1
                                Rectangle {
                                    property int pct: (carData && carData.battery) ? (carData.battery.level_pct || 0) : 0
                                    width: Math.max(radius * 2, parent.width * pct / 100)
                                    height: parent.height; radius: parent.radius
                                    color: batteryColor(pct)
                                    Behavior on width { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
                                }
                            }

                            PlasmaExtras.Heading {
                                Layout.alignment: Qt.AlignHCenter; level: 2
                                text: (carData && carData.battery && carData.battery.level_pct !== null)
                                      ? carData.battery.level_pct + "%" : "--"
                            }

                            PlasmaComponents.Label {
                                Layout.alignment: Qt.AlignHCenter
                                visible: Boolean(hasData && carData.battery.updated)
                                text: visible ? "Transmis par la voiture " + fmtAge(carData.battery.updated) : ""
                                opacity: 0.6; font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                            }

                            GridLayout {
                                Layout.fillWidth: true; columns: 2
                                columnSpacing: Kirigami.Units.largeSpacing; rowSpacing: 4
                                InfoRow { label: "🛣️  Autonomie";    value: fmtKm(carData && carData.battery ? carData.battery.range_km : null) }
                                InfoRow { label: "📡  Plein à 100%"; value: fmtKm(carData && carData.battery ? carData.battery.estimated_full_range_km : null) }
                                InfoRow {
                                    label: "🔌  Borne"
                                    value: {
                                        var c = hasData ? carData.battery.charger_connected : null
                                        return c === "CONNECTED" ? "Branchée" : c === "DISCONNECTED" ? "Débranchée"
                                             : c === "FAULT" ? "⚠️ Défaut" : "--"
                                    }
                                }
                                InfoRow {
                                    visible: Boolean(hasData && carData.battery.charge_limit_pct)
                                    label: "🎯  Limite charge"
                                    value: hasData ? carData.battery.charge_limit_pct + "%"
                                           + (carData.battery.amp_limit_a ? " / " + carData.battery.amp_limit_a + " A" : "") : "--"
                                }
                                InfoRow {
                                    label: "⏱️  Charge complète"
                                    value: {
                                        if (!carData || !carData.battery) return "--"
                                        var m = carData.battery.time_to_full_min
                                        if (m === null || m === undefined) return "--"
                                        // 0 veut aussi dire « pas en charge »
                                        if (m === 0) return (carData.battery.level_pct >= 100 || carData.battery.charging_status === "DONE")
                                                            ? "Chargé \u2713" : "--"
                                        var h = Math.floor(m / 60)
                                        return h > 0 ? (h + "h " + (m % 60) + "min") : (m + " min")
                                    }
                                }
                                InfoRow {
                                    visible: Boolean(hasData && carData.battery.charging_power_w)
                                    label: "⚡  Puissance charge"
                                    value: {
                                        if (!carData || !carData.battery || !carData.battery.charging_power_w) return "--"
                                        var kw = (carData.battery.charging_power_w / 1000).toFixed(1) + " kW"
                                        var t = carData.battery.charging_type
                                        if (t && t !== "NONE") return kw + " (" + t + ")"
                                        return kw
                                    }
                                }
                                InfoRow {
                                    visible: Boolean(carData && carData.battery
                                             && carData.battery.avg_consumption_kwh100 !== null
                                             && carData.battery.avg_consumption_kwh100 !== undefined)
                                    label: "📊  Conso. moy."
                                    value: carData && carData.battery && carData.battery.avg_consumption_kwh100 !== null
                                           ? carData.battery.avg_consumption_kwh100 + " kWh/100" : "--"
                                }
                            }
                        }
                    }

                    // ── Extérieur & climat ────────────────────────────────────
                    Kirigami.Card {
                        visible: Boolean(hasData && (carData.exterior || carData.climate || climateControl))
                        Layout.fillWidth: true
                        contentItem: ColumnLayout {
                            spacing: Kirigami.Units.smallSpacing
                            RowLayout {
                                Kirigami.Icon { source: "security-high"; width: Kirigami.Units.iconSizes.small; height: width }
                                PlasmaComponents.Label { text: "Voiture"; font.bold: true; Layout.fillWidth: true }
                                PlasmaComponents.Label {
                                    text: lockText(); color: lockColor(); font.bold: true
                                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                }
                            }
                            GridLayout {
                                Layout.fillWidth: true; columns: 2
                                columnSpacing: Kirigami.Units.largeSpacing; rowSpacing: 4
                                InfoRow { label: "🚪  Portes";   value: openText("door_") }
                                InfoRow { label: "🪟  Fenêtres"; value: openText("window_") }
                                InfoRow { label: "🧳  Coffre, capot, port"; value: openText("") }
                                InfoRow { label: "🌡️  Climatisation"; value: climateText() }
                                InfoRow {
                                    visible: Boolean(hasData && carData.outside_temp_c !== null && carData.outside_temp_c !== undefined)
                                    label: "🌤️  Température extérieure"
                                    value: hasData ? Number(carData.outside_temp_c).toLocaleString(Qt.locale("fr-CA"), "f", 1) + " °C" : "--"
                                }
                                InfoRow {
                                    visible: Boolean(hasData && carData.availability)
                                    label: "📶  Connexion"; value: availabilityText()
                                }
                            }

                            // ── Climatisation à distance ──────────────────────
                            RowLayout {
                                Layout.fillWidth: true; spacing: Kirigami.Units.smallSpacing
                                visible: climateControl && !confirmClimate
                                enabled: !commandPending
                                // Deux boutons : l'état affiché peut dater de plusieurs minutes
                                PlasmaComponents.Button {
                                    Layout.fillWidth: true; text: "🌡️ Démarrer…"
                                    onClicked: { climateError = ""; confirmClimate = true }
                                }
                                PlasmaComponents.Button {
                                    Layout.fillWidth: true; text: "Arrêter"
                                    onClicked: sendClimate("stop")
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: Kirigami.Units.smallSpacing
                                visible: climateControl && confirmClimate
                                RowLayout {
                                    Layout.fillWidth: true
                                    PlasmaComponents.Label { text: "Démarrer la climatisation à"; Layout.fillWidth: true }
                                    PlasmaComponents.SpinBox {
                                        from: 16; to: 28
                                        value: Plasmoid.configuration.climateTemp
                                        textFromValue: function(v) { return v + " °C" }
                                        valueFromText: function(t) { return parseInt(t) || 21 }
                                        onValueModified: Plasmoid.configuration.climateTemp = value
                                    }
                                }
                                PlasmaComponents.Label {
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap; opacity: 0.6
                                    visible: Boolean(hasData && carData.battery.charger_connected !== "CONNECTED")
                                    text: "La voiture n'est pas branchée : la batterie sera utilisée."
                                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                }
                                RowLayout {
                                    Layout.fillWidth: true; spacing: Kirigami.Units.smallSpacing
                                    PlasmaComponents.Button {
                                        Layout.fillWidth: true; text: "Confirmer"; enabled: !commandPending
                                        onClicked: sendClimate("start")
                                    }
                                    PlasmaComponents.Button {
                                        Layout.fillWidth: true; text: "Annuler"
                                        onClicked: confirmClimate = false
                                    }
                                }
                            }
                            PlasmaComponents.Label {
                                Layout.fillWidth: true; wrapMode: Text.WordWrap
                                visible: climateControl && text !== ""
                                text: climateError !== "" ? "⚠️ " + climateError : commandText()
                                font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                            }

                            PlasmaComponents.Button {
                                Layout.fillWidth: true
                                visible: Boolean(hasData && carData.show_location && carData.location)
                                text: visible ? "📍 Voir sur la carte (" + fmtAge(carData.location.updated) + ")" : ""
                                PlasmaComponents.ToolTip.text: "Ouvre openstreetmap.org avec la position de la voiture"
                                PlasmaComponents.ToolTip.visible: hovered
                                onClicked: {
                                    var p = carData.location
                                    Qt.openUrlExternally("https://www.openstreetmap.org/?mlat=" + p.lat + "&mlon=" + p.lon
                                                         + "#map=17/" + p.lat + "/" + p.lon)
                                }
                            }
                        }
                    }

                    // ── Odomètre ──────────────────────────────────────────────
                    Kirigami.Card {
                        visible: hasData
                        Layout.fillWidth: true
                        contentItem: ColumnLayout {
                            spacing: Kirigami.Units.smallSpacing
                            RowLayout {
                                Kirigami.Icon { source: "map-globe"; width: Kirigami.Units.iconSizes.small; height: width }
                                PlasmaComponents.Label { text: "Kilométrage"; font.bold: true; Layout.fillWidth: true }
                            }
                            GridLayout {
                                Layout.fillWidth: true; columns: 2
                                columnSpacing: Kirigami.Units.largeSpacing; rowSpacing: 4
                                InfoRow {
                                    label: "📍  Odomètre total"
                                    value: (carData && carData.odometer && carData.odometer.km !== null)
                                           ? Number(carData.odometer.km).toLocaleString(Qt.locale("fr-CA"), "f", 0) + " km" : "--"
                                }
                                InfoRow {
                                    visible: Boolean(carData && carData.odometer
                                             && carData.odometer.trip_auto_km !== null
                                             && carData.odometer.trip_auto_km !== undefined)
                                    label: "🔄  Trajet auto"
                                    value: (carData && carData.odometer && carData.odometer.trip_auto_km !== null)
                                           ? fmtDist(carData.odometer.trip_auto_km) : "--"
                                }
                                InfoRow {
                                    visible: Boolean(hasData && carData.odometer && carData.odometer.trip_manual_km !== null
                                             && carData.odometer.trip_manual_km !== undefined)
                                    label: "📏  Trajet manuel"
                                    value: visible ? fmtDist(carData.odometer.trip_manual_km) : "--"
                                }
                            }
                        }
                    }

                    // ── Santé ─────────────────────────────────────────────────
                    Kirigami.Card {
                        visible: hasData
                        Layout.fillWidth: true
                        contentItem: ColumnLayout {
                            spacing: Kirigami.Units.smallSpacing
                            RowLayout {
                                Kirigami.Icon { source: "checkmark"; width: Kirigami.Units.iconSizes.small; height: width }
                                PlasmaComponents.Label { text: "Santé véhicule"; font.bold: true; Layout.fillWidth: true }
                                PlasmaComponents.Label {
                                    text: healthSummaryText(); color: healthSummaryColor()
                                    font.bold: true; font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                                }
                            }
                            GridLayout {
                                Layout.fillWidth: true; columns: 2
                                columnSpacing: Kirigami.Units.largeSpacing; rowSpacing: 4
                                InfoRow {
                                    label: "🔧  Prochain entretien"
                                    value: {
                                        if (!carData || !carData.health) return "--"
                                        var p = []
                                        if (carData.health.days_to_service != null)
                                            p.push(carData.health.days_to_service + " j")
                                        if (carData.health.distance_to_service_km != null)
                                            p.push(carData.health.distance_to_service_km + " km")
                                        return p.length ? p.join(" / ") : "--"
                                    }
                                }
                                InfoRow {
                                    label: "💧  Liquide frein"
                                    value: fmtWarning(carData && carData.health ? carData.health.brake_fluid : null)
                                }
                                InfoRow {
                                    label: "🧊  Refroidissement"
                                    value: fmtWarning(carData && carData.health ? carData.health.coolant : null)
                                }
                                InfoRow {
                                    label: "🧴  Lave-glace"
                                    value: fmtWarning(carData && carData.health ? carData.health.washer_fluid : null)
                                }
                                InfoRow {
                                    label: "🔋  Batterie 12 V"
                                    value: fmtWarning(carData && carData.health ? carData.health.battery_12v : null)
                                }
                                InfoRow {
                                    label: "💡  Feux"
                                    value: {
                                        if (!carData || !carData.health) return "--"
                                        var n = (carData.health.failed_lights || []).length
                                        return n === 0 ? "\u2705 Normal" : "⚠️ " + n + " en panne"
                                    }
                                }
                                InfoRow {
                                    visible: Boolean(hasData && carData.software)
                                    label: "💾  Logiciel"
                                    value: {
                                        if (!carData || !carData.software) return "--"
                                        var v = carData.software.installed || "?"
                                        return carData.software.available ? v + " → " + carData.software.available + " 🔔" : v
                                    }
                                }
                            }
                        }
                    }

                    // ── Raccourcis ────────────────────────────────────────────
                    Kirigami.Card {
                        visible: hasData
                        Layout.fillWidth: true
                        contentItem: ColumnLayout {
                            spacing: Kirigami.Units.smallSpacing
                            RowLayout {
                                Kirigami.Icon { source: "internet-web-browser"; width: Kirigami.Units.iconSizes.small; height: width }
                                PlasmaComponents.Label { text: "Raccourcis"; font.bold: true; Layout.fillWidth: true }
                            }
                            RowLayout {
                                Layout.fillWidth: true; spacing: Kirigami.Units.smallSpacing
                                PlasmaComponents.Button {
                                    Layout.fillWidth: true; text: "📱 Mon compte"
                                    PlasmaComponents.ToolTip.text: "polestar.com \u2014 Mon profil"
                                    PlasmaComponents.ToolTip.visible: hovered
                                    onClicked: Qt.openUrlExternally("https://www.polestar.com/fr-ca/login/profile/")
                                }
                                PlasmaComponents.Button {
                                    Layout.fillWidth: true; text: "🌐 Polestar CA"
                                    PlasmaComponents.ToolTip.text: "Site Polestar Canada (français)"
                                    PlasmaComponents.ToolTip.visible: hovered
                                    onClicked: Qt.openUrlExternally("https://www.polestar.com/fr-ca/")
                                }
                            }
                            PlasmaComponents.Label {
                                Layout.fillWidth: true
                                visible: !climateControl
                                text: "❄️ Climatisation : activez la commande dans les réglages, ou utilisez l'app Polestar."
                                opacity: 0.6; wrapMode: Text.WordWrap
                                font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                            }
                        }
                    }

                    // Footer
                    PlasmaComponents.Label {
                        visible: Boolean(carData && carData.car)
                        Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                        text: {
                            if (!carData || !carData.car) return ""
                            var p = []
                            if (carData.car.model_year)       p.push(carData.car.model_year)
                            if (carData.car.vin)              p.push("VIN \u2026" + carData.car.vin.slice(-6))
                            return p.join("  \u00b7  ")
                        }
                        opacity: 0.4; font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                        wrapMode: Text.WordWrap
                    }
                    Item { height: Kirigami.Units.smallSpacing }
                }
            }
        }
    }

    component InfoRow: ColumnLayout {
        property string label: ""; property string value: "--"
        spacing: 1
        PlasmaComponents.Label { text: label; opacity: 0.6; font.pixelSize: Kirigami.Theme.smallFont.pixelSize }
        PlasmaComponents.Label { text: value;                font.pixelSize: Kirigami.Theme.defaultFont.pixelSize }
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
        var t = { CHARGING: "⚡ En charge", SMART_CHARGING: "⚡ Charge intelligente", SMART_CHARGING_PAUSED: "⏸️ Charge en pause",
                  DONE: "\u2705 Chargée", SCHEDULED: "⏰ Programmée", IDLE: "💤 Inactive",
                  DISCHARGING: "🔻 Décharge", ERROR: "⚠️ Erreur de charge" }
        return s ? (t[s] || s) : ""
    }
    function chargingStatusColor() {
        var s = hasData ? carData.battery.charging_status : ""
        if (s === "CHARGING" || s === "SMART_CHARGING") return "#3daee9"
        if (s === "DONE")  return "#27ae60"
        if (s === "ERROR") return "#e74c3c"
        return Kirigami.Theme.textColor
    }
    function lockText() {
        var l = hasData && carData.exterior ? carData.exterior.lock : null
        return l === "LOCKED" ? "🔒 Verrouillée" : l === "UNLOCKED" ? "🔓 Déverrouillée" : ""
    }
    function lockColor() {
        return hasData && carData.exterior && carData.exterior.lock === "UNLOCKED" ? "#f39c12" : "#27ae60"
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
        return found.length ? "⚠️ Ouvert : " + found.join(", ") : "\u2705 Fermé"
    }
    // Résultat de la dernière commande, pendant 10 minutes
    function commandText() {
        if (!command || Date.now() - new Date(command.at).getTime() > 600000) return ""
        var icon = { pending: "⏳ ", ok: "\u2705 ", sent: "📨 ", error: "⚠️ " }[command.state] || ""
        return icon + (command.action === "start" ? "Démarrage : " : "Arrêt : ") + command.message
    }
    function climateText() {
        if (!hasData || !carData.climate || !carData.climate.status) return "--"
        var c = carData.climate
        if (!c.active) return c.status === "START_ATTEMPT" || c.status === "START_AFTER_DELAY" ? "Démarrage…" : "Arrêtée"
        var what = c.action === "HEATING" ? "🔥 Chauffage" : c.action === "COOLING" || c.action === "COOLING_FAST" ? "❄️ Refroidissement" : "En marche"
        return what + (c.time_remaining_min ? " (" + c.time_remaining_min + " min)" : "")
    }
    function availabilityText() {
        if (!hasData || !carData.availability) return "--"
        var a = carData.availability
        if (a.usage === "DRIVING") return "🚗 En route"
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
        if (sw.indexOf("OVERDUE") >= 0) return "⚠️ Entretien en retard"
        if (sw.indexOf("ALMOST")  >= 0) return "🔔 Entretien bientôt"
        if (/_TIME$/.test(sw))          return "⚠️ Entretien requis"
        if (healthProblems())           return "⚠️ À vérifier"
        return sw === "NO_WARNING" ? "\u2705 OK" : "--"
    }
    function healthSummaryColor() {
        var t = healthSummaryText()
        return t.indexOf("OK") >= 0 ? "#27ae60" : t.indexOf("retard") >= 0 || t.indexOf("requis") >= 0 ? "#e74c3c"
             : t === "--" ? Kirigami.Theme.textColor : "#f39c12"
    }
    function fmtWarning(val) {
        if (!val) return "--"
        return { NO_WARNING: "\u2705 Normal", TOO_LOW: "⚠️ Trop bas", CRITICALLY_LOW: "⚠️ Critique" }[val] || "⚠️ " + val
    }
}
