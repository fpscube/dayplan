# Dayplan

Dayplan est un projet d’application web de planning personnel. L’application doit permettre de préparer ses journées et de réorganiser facilement les tâches au fil des jours.

Dayplan est une application web de planning personnel, utilisable depuis un téléphone ou un ordinateur.

## Objectif

Afficher une liste de tâches organisée par date, avec deux vues : **Aujourd’hui** et **À venir**. La vue Aujourd’hui rassemble les tâches prévues aujourd’hui ou à une date antérieure. Les dates anciennes restent enregistrées telles quelles, mais ces tâches sont présentées dans la liste du jour sans étiquette « En retard ».

## Informations d’une tâche

Chaque tâche comprend :

- une **date prévue** ;
- une **description courte**, lisible dans la liste ;
- une **description détaillée**, libre, pour garder les précisions utiles ;
- une **priorité** : Urgent, Important, Normal, Projet ou Loisir ;
- une case **Move**, décochée par défaut ;

### Case « Move »

Cet indicateur sert à organiser rapidement l’ordre de la journée :

- **Cochée** : tâche qui demande de sortir, de se déplacer ou d’être actif ;
- **Décochée** : tâche qui ne demande pas de déplacement.

Il n’y a pas d’état indéterminé. La case aide à regrouper les tâches qui demandent de bouger.

## Revue et organisation des journées

Au quotidien, l’application doit présenter les tâches dont la date prévue est **aujourd’hui ou antérieure**. Cela donne une vue des tâches du jour et de celles qui n’ont pas encore été traitées.

Depuis cette vue, l’utilisateur doit pouvoir :

- modifier une tâche dans son ensemble, notamment son titre, son détail, sa date, sa priorité et son indicateur « Move ? » ;
- trier les tâches de la journée par priorité, puis par indicateur « Move ? » ;
- filtrer la liste par priorité ou par indicateur « Move ? ».

Le tri de la liste Aujourd’hui est automatique : priorité d’abord (Urgent, Important, Normal, Projet, puis Loisir), puis **Move : Oui** avant **Move : Non** à priorité égale. La date de départ ne départage pas les tâches de cette vue : celles d’hier et celles de dates plus anciennes sont au même niveau que celles d’aujourd’hui.

La vue À venir présente uniquement les tâches dont la date prévue est postérieure à aujourd’hui, regroupées par date.

## Utilisation sur ordinateur et mobile

L’interface doit s’adapter à la taille de l’écran : liste confortable à parcourir sur ordinateur, commandes accessibles au doigt sur mobile. Les actions fréquentes — consulter, modifier, trier et filtrer — doivent rester simples sur les deux formats.

La page principale doit tenir dans la hauteur de l’écran. Sur mobile, la liste des tâches occupe l’espace restant et défile indépendamment, afin de garder l’en-tête et le switch **Aujourd’hui / À venir** visibles. Une barre de recherche à côté du switch filtre les tâches par titre ou détail. Il n’y a pas de sélecteur de date en haut de page.

Toute la carte d’une tâche est cliquable et ouvre sa page de modification. La date, le titre, le détail, la priorité et Move se modifient au même endroit ; il n’y a pas d’action de report séparée. Enregistrer et supprimer sont accessibles en haut et en bas de la page ; la suppression demande confirmation.

Un bouton **+** bien visible ouvre la page de création.

Chaque tâche tient sur une ligne dans la liste : priorité, titre, aperçu du détail et, si Move est coché, une icône statique de mouvement. Si la case n’est pas cochée, aucune icône Move n’est affichée. Le titre garde la priorité d’affichage et le détail est tronqué en premier s’il manque de place ; le texte complet reste disponible sur la page de modification. Les URL présentes dans le détail sont cliquables dans la liste et dans l’édition, et s’ouvrent dans un nouvel onglet.

La modification et la création utilisent une page compacte qui peut défiler avec le clavier mobile. Le bouton d’enregistrement reste en haut, dans l’en-tête, avec une icône de validation. Aucun formulaire n’est ouvert dans une fenêtre fixe ou une modale.

Dans la liste du jour, une couleur permet de reconnaître rapidement la priorité de chaque tâche. Une icône statique apparaît quand Move est coché.

## Hébergement et développement

- **Serveur principal :** un ordinateur Linux accessible sur le réseau local.
- **Développement :** lancement possible sur un ordinateur depuis un navigateur.

### Pile technique

- **Python avec Flask** pour le serveur web ;
- **Waitress** pour exécuter le serveur comme service ;
- **SQLite** pour stocker les tâches dans un fichier de base de données ;
- **HTML, CSS et JavaScript léger** pour l’interface.

Cette pile permet de développer et tester l’application sur le PC, puis de faire tourner le serveur sur le Rock Pi. Les téléphones et ordinateurs accèdent au serveur du Rock Pi depuis leur navigateur.

### Lancer sur le PC

Avec Python 3 installé :

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Ouvrir ensuite `http://127.0.0.1:5000` sur le PC. Pour ouvrir la page depuis un téléphone connecté au même réseau, utiliser l’adresse IP locale du PC avec le port `5000`.

### Installer et démarrer le service utilisateur

Sur la machine qui doit héberger Dayplan, sous Linux avec systemd, lancer le script depuis le dépôt :

```bash
bash scripts/install-user-service.sh
```

Le script prépare l’environnement Python, installe les dépendances, crée le service `dayplan` dans systemd utilisateur et le démarre. Il écoute sur le port `5000`, ce qui permet aussi l’accès depuis un autre appareil du réseau local. Pour le démarrer au boot même sans connexion interactive, activer le lingering une fois avec `sudo loginctl enable-linger "$USER"`.

```bash
systemctl --user status dayplan.service
systemctl --user restart dayplan.service
journalctl --user -u dayplan.service -f
```

### Cible : serveur sur le Rock Pi, sauvegarde sur le PC

Le serveur Dayplan héberge la base SQLite active.

Un autre ordinateur peut servir de poste de développement et de destination de sauvegarde.

Le service écoute sur le port **5000** sur toutes ses interfaces. Un tunnel peut utiliser `http://localhost:5000` comme cible locale.

Au premier lancement, l’application crée `instance/dayplan.sqlite3`. Si un fichier local `seed_tasks.csv` est présent, ses tâches sont importées lorsque la base est vide. Ce fichier est ignoré par Git afin que les données personnelles ne soient pas publiées.

## Sauvegarde automatique

### Sauvegarde PC et alerte

Un timer systemd utilisateur peut tenter une sauvegarde cinq minutes après le démarrage, puis toutes les heures. Le service contacte le serveur via le réseau local à l’adresse configurée par `DAYPLAN_BACKUP_API` (par défaut `http://dayplan.local:5000`). Il demande un instantané cohérent via `POST /api/backups/snapshot` ; vérifie son empreinte SHA-256 et l’intégrité SQLite ; l’enregistre dans `~/dayplan-backups` ; puis confirme la réussite via `POST /api/backups/confirm`. La conservation garde toutes les copies des dernières 48 heures, puis une copie quotidienne jusqu’à 30 jours. Le répertoire et les copies sont privés à l’utilisateur. L’API de sauvegarde en ligne de SQLite permet de créer une copie cohérente pendant que la base est utilisée ([documentation SQLite](https://www.sqlite.org/backup.html)).

Le timer utilisateur est installé ou mis à jour par `bash scripts/install-pc-backup-timer.sh`. Il peut être lancé manuellement avec `bash scripts/backup-from-rockpi.sh`. Activez le lingering systemd pour démarrer le service et le timer au boot sans attendre une connexion interactive.

Après une copie réussie, le PC confirme l’heure de réussite au Rock Pi. La page affiche cet état et signale une alerte quand la dernière réussite date de plus de **24 heures** ou qu’aucune sauvegarde n’a encore abouti. Si le PC est éteint ou injoignable, la base active du Rock Pi continue de fonctionner et le timer retente à l’heure suivante quand le PC est disponible.

Le serveur continue d’utiliser uniquement la base locale du Rock Pi ; les fichiers de sauvegarde restent séparés. L’archivage local sur le Rock Pi avec exploration et restauration dans l’interface reste à implémenter.

## Périmètre initial envisagé

Une première version utile pourrait se concentrer sur la création et la modification des tâches, l’affichage par date, la vue quotidienne, ainsi que le tri et les filtres par priorité et Move. La synchronisation entre appareils passera par le serveur hébergé.
