# MarkOSC

Contrôleur web pour **Ableton Live** inspiré d'AbleSet, piloté via **OSC** (*Open Sound Control*) et accompagné d'un lanceur graphique (**macOS & Windows**). Pilote ta setlist, ton mix façade, tes mix retours (in-ears), tes paroles et tes repères directement depuis un navigateur, une tablette ou un téléphone sur le même Wi-Fi.

---

## Aperçu (Captures d'écran)

| Setlist & Navigation | Mix & Mémoires |
| :---: | :---: |
| ![Vue Setlist](screenshots/setlist.png) | ![Vue Mix](screenshots/mix.png) |

| Mon mix (Retours / In-Ears) | Chant (Paroles & Défilement) |
| :---: | :---: |
| ![Vue Mon mix](screenshots/mon-mix.png) | ![Vue Chant](screenshots/chant.png) |

| Préparer (Éditeur de setlists) | Lanceur MarkOSC (GUI) |
| :---: | :---: |
| ![Vue Préparer](screenshots/preparer.png) | ![Lanceur GUI](screenshots/gui.png) |


---

## Fonctionnalités

### 1. Setlist & navigation live (`/`)
* **Lecture en temps réel des repères (Locators)** d'Ableton Live (vue Arrangement) : un repère par morceau, les sections préfixées par `>` (ex. `> Refrain`), et `STOP` pour arrêter en fin de morceau.
* **Affichage scénique** : morceau en cours, section actuelle, compte à rebours jusqu'à la prochaine section en mesures, barre de progression, temps restant, morceau suivant, durée totale de la setlist et heure de fin estimée.
* **Saut quantifié** : option pour sauter en rythme selon la quantification d'Ableton Live pendant la lecture.
* **Boucle rapide** : bouton **Boucler / Sortir de la boucle** sur la section ou le morceau en cours.
* **Décompte au lancement** : option de décompte visuel avec **bips audio locaux** générés sur l'appareil via Web Audio API.
* **Contrôle au pédalier Bluetooth** : apprentissage personnalisable des touches (précédent, suivant, lecture / pause) sauvegardé localement.
* **Verrouillage anti-fausse manip** (`🔒 Verrouillé`) partagé avec la console de mix.
* **Affichage intégré des paroles / accords** du morceau en cours.

### 2. Console de mixage (`/mix`)
* **Faders de volume** avec affichage en dB (`−∞` à dB), **vu-mètres (levels)** en temps réel et boutons **Mute / Solo** pour chaque piste.
* **Contrôle du Master et des pistes de retour (Returns)** via le script complémentaire `MarkOSCExtra`.
* **Mémoires de mix (Presets)** : sauvegarde et rappel instantané de l'état du mix (volumes, mutes des pistes, Returns et Master).

### 3. Mix personnel / Retours (`/moi`)
* **Vue dédiée aux musiciens** : chaque musicien choisit son propre bus de retour (*Return*) pour régler son mix d'écoute (envois par piste) sans toucher à la façade.
* **Création de nouveaux mix** : bouton `+ Nouveau mix` pour créer un bus de retour directement dans Ableton Live depuis l'interface.

### 4. Vue Chant / Prompteur (`/chant`)
* **Affichage plein écran grand format** des paroles ou accords du morceau actif.
* **Défilement automatique** proportionnel à l'avancement du morceau pendant la lecture.
* **Annonce de la prochaine section** (ou de la fin) en nombre de mesures.

### 5. Préparer les setlists (`/edit`)
* **Gestion multi-setlists** : création, sélection et sauvegarde de différentes setlists.
* **Réorganisation des morceaux** (`↑` / `↓`) et case à cocher **Stop à la fin** par morceau.
* **Éditeur de paroles / accords** intégré pour chaque morceau.

### 6. Lanceur graphique `gui.py` (macOS & Windows)
* **Démarrage / arrêt du serveur Flask** (`server.py`) avec journal des événements en direct (`markosc.log`).
* **QR code intégré** pour ouvrir instantanément l'interface sur téléphone ou tablette (même Wi-Fi).
* **Configuration réseau** (`config.json`) : port web (`5050`), hôte Ableton (`127.0.0.1`), port d'envoi OSC (`11000`), port d'écoute OSC (`11001`).
* **Installation en un clic d'AbletonOSC** dans le bon dossier `Remote Scripts` selon l'OS (macOS ou Windows).
* **Installation automatique de `MarkOSCExtra`** au démarrage du lanceur.

---

## Prérequis

* **Python 3** (avec `tkinter` inclus).
* **Ableton Live** (vue Arrangement pour les repères / locators).
* Dépendances Python listées dans `requirements.txt` (`flask`, `python-osc`, `qrcode`).

---

## Installation

1. **Cloner le dépôt et installer les dépendances** :
   ```bash
   git clone [https://github.com/](https://github.com/)biltiau-nathan/MarkOSC.git
   cd MarkOSC
   pip install -r requirements.txt
   ```

2. **Lancer l'application MarkOSC** :
   ```bash
   python gui.py
   ```

3. **Installer les Control Surfaces dans Ableton Live** :
   * Dans MarkOSC, clique sur **Installer / mettre à jour** pour télécharger et installer **AbletonOSC**.
   * **`MarkOSCExtra`** est installé automatiquement au lancement de `gui.py`.
   * Redémarre **Ableton Live**.
   * Va dans **Réglages / Préférences > Link, Tempo & MIDI** et active :
     1. **AbletonOSC** en première Control Surface.
     2. **MarkOSCExtra** en deuxième Control Surface *(nécessaire pour le Master, les Returns et la création de mix personnels)*.

---

## Utilisation

1. Dans `gui.py`, vérifie tes ports (`5050` / `11000` / `11001`), clique sur **Enregistrer** si tu les modifies, puis sur **▶ Démarrer**.
2. Clique sur **Ouvrir la page web** sur l'ordinateur, ou sur **QR code** pour te connecter depuis ton téléphone ou ta tablette (sur le même réseau Wi-Fi).

---

## Structure du projet

```text
MarkOSC/
├── gui.py               # Lanceur graphique, QR code, logs et installateurs AbletonOSC / MarkOSCExtra
├── server.py            # Serveur Flask + pont OSC vers Ableton Live
├── extra.py             # Routes API Master / Returns, mémoires de mix
├── MarkOSCExtra/        # Script Remote Control pour Ableton Live (Master & Returns)
├── index.html           # Vue Setlist & transport live
├── mix.html             # Vue Mix façade & mémoires
├── moi.html             # Vue Mon mix (retours musiciens)
├── chant.html           # Vue Chant (prompteur / défilement auto)
├── edit.html            # Vue Préparer (ordre des morceaux, paroles, stop)
├── config.json          # Configuration réseau et ports OSC
├── requirements.txt     # Dépendances Python (flask, python-osc, qrcode)
├── screenshots/         # Captures d'écran pour le README
└── markosc.log          # Journal du serveur (généré à l'exécution)
```

---

## Licence

Distribué sous licence **MIT**. Voir le fichier `LICENSE` pour plus d'informations.
