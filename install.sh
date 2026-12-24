#!/usr/bin/env bash
# ============================================================
# install.sh — Installation du plasmoid Polestar pour KDE/Plasma 6
# ============================================================
set -e

BOLD="\033[1m"
GREEN="\033[32m"
YELLOW="\033[33m"
RED="\033[31m"
CYAN="\033[36m"
RESET="\033[0m"

echo -e "${BOLD}${CYAN}"
echo "  ╔════════════════════════════════════════╗"
echo "  ║     Polestar Plasmoid — Installation   ║"
echo "  ╚════════════════════════════════════════╝"
echo -e "${RESET}"

# ── Répertoires ──────────────────────────────────────────────────────────────
PLASMOID_SRC="$(dirname "$0")/plasmoid"
DAEMON_SRC="$(dirname "$0")/daemon"
SERVICE_SRC="$(dirname "$0")/scripts/polestar-plasmoid.service"

PLASMOID_DEST="$HOME/.local/share/plasma/plasmoids/com.polestar.plasmoid"
DAEMON_DEST="$HOME/.local/share/polestar-plasmoid"
VENV_DIR="$DAEMON_DEST/venv"
VENV_PYTHON="$VENV_DIR/bin/python3"
CONFIG_DIR="$HOME/.config/polestar-plasmoid"
SERVICE_DEST="$HOME/.config/systemd/user/polestar-plasmoid.service"

# ── 1. Vérifier les dépendances ───────────────────────────────────────────────
echo -e "\n${BOLD}[1/5] Création du venv Python et installation des dépendances…${RESET}"
echo -e "  ${CYAN}(méthode venv — compatible Arch/CachyOS/Fedora)${RESET}"

if ! command -v python3 &>/dev/null; then
    echo -e "${RED}❌ python3 requis mais introuvable.${RESET}"
    exit 1
fi
echo -e "${GREEN}  ✓ python3 $(python3 --version) trouvé${RESET}"

# Créer le dossier destination avant le venv
mkdir -p "$DAEMON_DEST"

# Créer le venv si absent ou recréer si demandé
if [ ! -f "$VENV_PYTHON" ]; then
    echo -e "  Création du venv dans ${CYAN}$VENV_DIR${RESET}…"
    python3 -m venv "$VENV_DIR"
    echo -e "${GREEN}  ✓ Venv créé${RESET}"
else
    echo -e "${GREEN}  ✓ Venv déjà existant${RESET}"
fi

# Installer/mettre à jour les dépendances dans le venv
echo -e "  Installation de unofficial-polestar-api dans le venv…"
"$VENV_PYTHON" -m pip install --quiet --upgrade pip
"$VENV_PYTHON" -m pip install --quiet httpx "unofficial-polestar-api==0.4.0"

# Vérification
if "$VENV_PYTHON" -c "import polestar_api, httpx" 2>/dev/null; then
    echo -e "${GREEN}  ✓ unofficial-polestar-api installé avec succès${RESET}"
else
    echo -e "${RED}❌ Échec de l'installation des dépendances Python.${RESET}"
    exit 1
fi

# ── 2. Configuration ──────────────────────────────────────────────────────────
echo -e "\n${BOLD}[2/5] Configuration des identifiants Polestar…${RESET}"

mkdir -p "$CONFIG_DIR"
OVERWRITE=""
CONFIG_FILE="$CONFIG_DIR/config.json"

if [ -f "$CONFIG_FILE" ]; then
    echo -e "${YELLOW}  ℹ  Fichier config existant détecté.${RESET}"
    read -r -p "  Écraser la configuration ? [o/N] " OVERWRITE
    [[ "$OVERWRITE" =~ ^[Oo]$ ]] || echo "  → Config conservée."
fi

if [[ "$OVERWRITE" =~ ^[Oo]$ ]] || [ ! -f "$CONFIG_FILE" ]; then
    echo ""
    read -r -p "  Email Polestar ID: " POLESTAR_EMAIL
    read -r -s -p "  Mot de passe Polestar: " POLESTAR_PASS
    echo ""
    read -r -p "  VIN de votre Polestar (laisser vide pour auto-détection): " POLESTAR_VIN

    # json.dumps échappe les guillemets et barres obliques ; les valeurs passent par
    # l'entrée standard pour ne pas apparaître dans la liste des processus.
    printf '%s\0' "$POLESTAR_EMAIL" "$POLESTAR_PASS" "$POLESTAR_VIN" | (umask 077; "$VENV_PYTHON" -c '
import json, os, sys
user, password, vin = sys.stdin.buffer.read().decode().split("\0")[:3]
tmp = sys.argv[1] + ".new"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"username": user, "password": password, "vin": vin.strip() or None}, f, indent=2, ensure_ascii=False)
os.replace(tmp, sys.argv[1])
' "$CONFIG_FILE")
    unset POLESTAR_PASS
    echo -e "${GREEN}  ✓ Configuration sauvegardée (permissions: 600)${RESET}"
fi

# ── 3. Copier le daemon ───────────────────────────────────────────────────────
echo -e "\n${BOLD}[3/5] Installation du daemon Python…${RESET}"
cp "$DAEMON_SRC/polestar_daemon.py"  "$DAEMON_DEST/"
cp "$DAEMON_SRC/polestar_climate.py" "$DAEMON_DEST/"
chmod +x "$DAEMON_DEST/polestar_daemon.py"
chmod +x "$DAEMON_DEST/polestar_climate.py"
echo -e "${GREEN}  ✓ Daemon copié dans $DAEMON_DEST${RESET}"

# ── 4. Installer le service systemd ──────────────────────────────────────────
echo -e "\n${BOLD}[4/5] Configuration du service systemd…${RESET}"
mkdir -p "$(dirname "$SERVICE_DEST")"

# Copier le service en remplaçant le chemin python par celui du venv
sed "s|%h/.local/share/polestar-plasmoid/venv/bin/python3|$VENV_PYTHON|g; \
     s|ExecStart=/usr/bin/python3|ExecStart=$VENV_PYTHON|g" \
    "$SERVICE_SRC" > "$SERVICE_DEST"

# S'assurer que la ligne ExecStart pointe bien vers le venv
# (remplace toute invocation python3 par le venv dans le service)
sed -i "s|ExecStart=.*python3 |ExecStart=$VENV_PYTHON |g" "$SERVICE_DEST"

echo -e "${GREEN}  ✓ Service configuré avec le venv: $VENV_PYTHON${RESET}"

systemctl --user daemon-reload
systemctl --user enable polestar-plasmoid.service
systemctl --user stop polestar-plasmoid.service

# Tester la connexion API (daemon arrêté, pour ne pas se connecter deux fois)
echo -e "\n  Test de la connexion API Polestar…"
"$VENV_PYTHON" "$DAEMON_DEST/polestar_daemon.py" once && \
    echo -e "${GREEN}  ✓ Connexion réussie ! Données récupérées.${RESET}" || \
    echo -e "${YELLOW}  ⚠  Premier test échoué — vérifiez vos identifiants. Le daemon réessaiera.${RESET}"

# Démarre aussi la nouvelle version lors d'une mise à jour
systemctl --user start polestar-plasmoid.service
echo -e "${GREEN}  ✓ Service systemd activé et démarré${RESET}"

# ── 5. Installer le plasmoid ──────────────────────────────────────────────────
echo -e "\n${BOLD}[5/5] Installation du plasmoid KDE…${RESET}"

# S'assurer que les chemins sont absolus
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
PLASMOID_SRC_ABS="$ROOT_DIR/plasmoid"

echo "  Source: $PLASMOID_SRC_ABS"
echo "  Destination: $PLASMOID_DEST"

mkdir -p "$PLASMOID_DEST"
rm -rf "${PLASMOID_DEST:?}/"*
cp -rv "$PLASMOID_SRC_ABS/"* "$PLASMOID_DEST/"

if [ -f "$PLASMOID_DEST/metadata.json" ]; then
    echo -e "${GREEN}  ✓ Plasmoid copié avec succès dans $PLASMOID_DEST${RESET}"
    ls -l "$PLASMOID_DEST/metadata.json"
else
    echo -e "${RED}❌ Échec de la copie du plasmoid. Le fichier metadata.json est absent de $PLASMOID_DEST${RESET}"
    exit 1
fi

# Note: kpackagetool6 est désactivé car il peut interférer avec la copie manuelle.
# Un redémarrage de plasmashell ou de la session est recommandé pour détecter les changements.

# ── Résumé ────────────────────────────────────────────────────────────────────
echo -e "\n${BOLD}${GREEN}╔════════════════════════════════════════════╗"
echo "║  ✅  Installation terminée !               ║"
echo "╚════════════════════════════════════════════╝${RESET}"
echo ""
echo -e "${BOLD}Prochaines étapes :${RESET}"
echo -e "  1. Faites un clic droit sur votre bureau ou panneau KDE"
echo -e "  2. → \"Ajouter des widgets\" → cherchez ${CYAN}\"Polestar Hub\"${RESET}"
echo -e "  3. Faites glisser le widget sur le panneau ou bureau"
echo ""
echo -e "${BOLD}Vérification du service :${RESET}"
echo -e "  ${CYAN}systemctl --user status polestar-plasmoid${RESET}"
echo -e "  ${CYAN}journalctl --user -u polestar-plasmoid -f${RESET}"
echo ""
echo -e "${BOLD}Climatisation à distance :${RESET}"
echo -e "  ${CYAN}$VENV_PYTHON ~/.local/share/polestar-plasmoid/polestar_climate.py start${RESET}"
echo -e "  ${CYAN}$VENV_PYTHON ~/.local/share/polestar-plasmoid/polestar_climate.py stop${RESET}"
echo ""
echo -e "${YELLOW}⚠  Si le daemon ne démarre pas immédiatement, patientez 30s ou lancez :${RESET}"
echo -e "  ${CYAN}systemctl --user restart polestar-plasmoid${RESET}"
