# 🚗 Polestar Hub — KDE Plasma Widget

Un plasmoid élégant pour KDE Plasma 6 permettant de suivre l'état de votre Polestar en temps réel.

![Polestar 2 vue de dessus](plasmoid/contents/images/cars/2_midnight.png)

## ✨ Fonctionnalités
- **Batterie** : Pourcentage, autonomie restante et estimation à 100%.
- **Recharge** : État de connexion, puissance de charge (kW) et temps restant.
- **Voiture** : Verrouillage, portes, fenêtres, coffre, climatisation, température extérieure et connexion.
- **Climatisation à distance** : Démarrage (température au choix) et arrêt. Désactivée par défaut (réglages du widget).
- **Verrouillage à distance** : Verrouiller et déverrouiller (avec confirmation). Désactivé par défaut (réglages du widget).
- **Limite de charge** : De 50 à 100%, par pas de 5%. Désactivée par défaut (réglages du widget).
- **Position** : Bouton vers OpenStreetMap. Désactivée par défaut (réglages du widget), jamais écrite sur le disque.
- **Odomètre** : Kilométrage total, trajets automatique et manuel.
- **Santé** : Entretien, liquides, batterie 12 V, feux et version logicielle.
- **Apparence** : Vue inspirée de l'app Polestar (fond noir, tuiles, voiture vue de dessus). Modèle (Polestar 1 à 5, ou automatique) et couleur officielle de la voiture affichée, au choix dans les réglages du widget.
- **Auto-détection** : Trouve automatiquement votre véhicule (VIN) à partir de vos identifiants.

## 🚀 Installation

### 1. Prérequis
Assurez-vous d'avoir Plasma 6, Python 3.12 ou plus récent et les outils de développement nécessaires :
- **Arch/CachyOS** : `sudo pacman -S python python-pip`
- **Fedora** : `sudo dnf install python3-pip`
- **Ubuntu/Kubuntu** : `sudo apt install python3-pip python3-venv`

### 2. Installation automatique
Clonez le dépôt et lancez le script d'installation :
```bash
git clone https://github.com/polpodan/polestar-plamoid.git
cd polestar-plamoid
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
- **Images** : `python3 tools/make_car_images.py` les régénère (rsvg-convert). Ce sont des illustrations originales. Les noms et teintes
  viennent de Polestar (sources dans le script) ; le rendu d'une peinture métallisée reste approximatif.

Depuis la version 2.1, les logs vont seulement dans journald. L'ancien fichier
`~/.local/share/polestar-plasmoid/daemon.log` n'est plus utilisé et peut être supprimé.

## ⏱️ Fréquence et limites
- Lecture toutes les 15 minutes, et au plus une fois par minute avec le bouton Rafraîchir. Des lectures
  trop fréquentes auraient fait bloquer des comptes environ 48 h, même dans l'application officielle.
- Le widget est en lecture seule, sauf la climatisation, le verrouillage et la limite de charge si vous les activez. Aucune autre commande n'est possible.
  Une fois une commande activée, toute personne ou tout programme qui a accès à votre session ouverte peut s'en servir,
  y compris pour déverrouiller la voiture.
- La climatisation utilise la batterie si la voiture n'est pas branchée.
- L'API est non officielle et peut changer sans préavis. La pression des pneus n'est pas offerte sur la Polestar 2.

## 🗑️ Désinstallation
```bash
chmod +x uninstall.sh
./uninstall.sh
```

## ⚖️ Licence
GPL-2.0-only. Dépend de la bibliothèque non-officielle [unofficial-polestar-api](https://github.com/kildahldev/unofficial-polestar-api) (MIT).
