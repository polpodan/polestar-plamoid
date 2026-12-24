# 🚗 Polestar Hub — KDE Plasma Widget

Un plasmoid élégant pour KDE Plasma 6 permettant de suivre l'état de votre Polestar en temps réel.

![Interface](plasmoid/contents/images/polestar_car.jpg)

## ✨ Fonctionnalités
- **Batterie** : Pourcentage, autonomie restante et estimation à 100%.
- **Recharge** : État de connexion, puissance de charge (kW) et temps restant.
- **Voiture** : Verrouillage, portes, fenêtres, coffre, climatisation, température extérieure et connexion.
- **Position** : Bouton vers OpenStreetMap. Désactivée par défaut (réglages du widget), jamais écrite sur le disque.
- **Odomètre** : Kilométrage total, trajets automatique et manuel.
- **Santé** : Entretien, liquides, batterie 12 V, feux et version logicielle.
- **Auto-détection** : Trouve automatiquement votre véhicule (VIN) à partir de vos identifiants.

## 🚀 Installation

### 1. Prérequis
Assurez-vous d'avoir Plasma 6, Python 3.12 ou plus récent et les outils de développement nécessaires :
- **Arch/CachyOS** : `sudo pacman -S python-pip python-venv`
- **Fedora** : `sudo dnf install python3-pip`
- **Ubuntu/Kubuntu** : `sudo apt install python3-pip python3-venv`

### 2. Installation automatique
Clonez le dépôt et lancez le script d'installation :
```bash
git clone https://github.com/votre-compte/polestar-plasmoid.git
cd polestar-plasmoid
chmod +x install.sh
./install.sh
```
Le script s'occupera de créer l'environnement virtuel, d'installer les dépendances (`unofficial-polestar-api`, `httpx`), de configurer le service systemd et d'installer le widget.

## 🛠️ Utilisation
- **Ajouter le widget** : Clic droit sur votre bureau ou panneau > "Ajouter des widgets" > Cherchez "Polestar Hub".
- **Logs du daemon** : `journalctl --user -u polestar-plasmoid -f`
- **Redémarrer** : `systemctl --user restart polestar-plasmoid`
- **Mettre à jour** : relancez `./install.sh`, puis reconnectez-vous à la session pour recharger le widget.
- **Tests** (hors ligne) : `~/.local/share/polestar-plasmoid/venv/bin/python3 -m unittest discover tests`

Depuis la version 2.1, les logs vont seulement dans journald. L'ancien fichier
`~/.local/share/polestar-plasmoid/daemon.log` n'est plus utilisé et peut être supprimé.

## ⏱️ Fréquence et limites
- Lecture toutes les 15 minutes, et au plus une fois par minute avec le bouton Rafraîchir. Des lectures
  trop fréquentes auraient fait bloquer des comptes environ 48 h, même dans l'application officielle.
- Le widget est en lecture seule : il n'envoie aucune commande à la voiture.
- L'API est non officielle et peut changer sans préavis. La pression des pneus n'est pas offerte sur la Polestar 2.

## 🗑️ Désinstallation
```bash
chmod +x uninstall.sh
./uninstall.sh
```

## ⚖️ Licence
GPL-2.0-only. Dépend de la bibliothèque non-officielle [unofficial-polestar-api](https://github.com/kildahldev/unofficial-polestar-api) (MIT).
