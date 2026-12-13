# TECd en classe

Double-cliquez sur TECd. Les six tuiles s’ouvrent dans la fenêtre de l’application, même hors ligne. Cliquez sur un atelier pour commencer. Le cadenas ouvre l’administration dans cette même fenêtre. Sous Debian, TECd utilise le navigateur défini dans les préférences du bureau. Chromium ouvre une fenêtre dédiée et Firefox utilise son mode kiosque (fermeture avec Alt+F4). Windows utilise WebView2 et macOS utilise WebKit.

## Télécharger et ouvrir

Sur l’accueil ou le guide de TECw, sélectionner l’icône de téléchargement à gauche du pied de page. Les liens apparaissent pour les archives effectivement publiées. GitHub héberge également la [liste publique des versions](https://github.com/antoinemelo/webeLi-prog/releases).

| Poste | Archive à décompresser | Fichier à ouvrir |
| --- | --- | --- |
| Windows 11 x64 | `TECd-Windows-x64.zip` | `TECd/TECd.exe` |
| macOS 27 sur Apple Silicon | `TECd-macOS-arm64.zip` | `TECd.app` |
| Mac Intel compatible avec macOS 26 | `TECd-macOS-x64.zip` | `TECd.app` |
| Debian 12 ou 13 avec bureau, amd64 | `TECd-Debian-amd64.tar.gz` | `TECd/TECd` |

Décompresser l’archive entière. Le téléchargement Debian est un seul fichier `.tar.gz`, également depuis les artefacts de GitHub Actions. Une extraction donne le dossier `TECd/`. Sous Debian, le fichier à double-cliquer est **TECd** dans le dossier extrait. Pour une entrée permanente au menu Applications, le script facultatif `Installer-TECd.sh` installe un raccourci dans le compte utilisateur. Sous Windows, conserver le dossier `_internal` à côté de l’exécutable. Sur Mac et Debian, décompresser sur un volume prenant en charge les liens symboliques et les permissions d’exécution. Une clé exFAT peut transporter l’archive et les travaux. Si le poste interdit l’exécution depuis la clé ou le partage, utiliser le dossier d’applications utilisateur autorisé par l’établissement. Les paquets Windows et Mac sont distribués sans certificat commercial ni notarisation Apple. Tester l’ouverture avec une session élève avant la première évaluation. [Compatibilité macOS 27](https://support.apple.com/en-us/127255)

## Ouvrir et enregistrer un script Python

Un double-clic sur un fichier `.py` ouvre son code dans l’atelier Python, même lorsque TECd est fermé. Si un atelier Python est déjà ouvert, le fichier le rejoint. Pour exécuter le code, cliquez sur **Exécuter**.

**Enregistrer** (`Ctrl+S` ou `⌘S`) écrit directement dans le fichier ouvert, dès la première frappe du raccourci. Pour un nouveau script, choisissez son nom et son emplacement dans la boîte de dialogue du poste. **Enregistrer sous** permet d’en créer une autre copie.

Dans TECd et TECw, rouvrir un script déjà présent avec la même date de modification ramène à son onglet et conserve la sélection et les modifications en cours. Si les dates diffèrent, l’atelier affiche les deux dates. On peut charger la version du fichier dans le même onglet ou garder le travail en cours. Cette comparaison fonctionne aussi après la restauration de la session.

Le choix de l’application par défaut se fait une fois par utilisateur.

- **Debian** — Lancez `Installer-TECd.sh`, puis choisissez TECd dans **Ouvrir avec** si une autre application ouvre les scripts.
- **Windows** — Dans le dossier extrait, lancez `Associer-Python.cmd`. Sur un fichier `.py`, choisissez **Ouvrir avec → TECd → Toujours**.
- **macOS** — Dans le Finder, sélectionnez un script puis **Lire les informations → Ouvrir avec → TECd → Tout modifier**.

## Bibliothèques dans l’atelier Python

Sur Mac, **Enregistrer sous** propose un emplacement dans le panneau macOS. **Télécharger** crée une copie du script et propose le dossier Téléchargements. Le script ouvert garde son fichier d’origine pour le prochain **⌘S**. Le même panneau permet de télécharger un fichier de l’exercice ou le ZIP du projet.

L’atelier embarque Brython 3.15.1, tabulate 0.10.0 et more-itertools 10.5.0.
Les scripts peuvent importer `tabulate` pour afficher un tableau de texte et
`more_itertools` pour regrouper des éléments avec `chunked()`.

Pour utiliser les mêmes données dans les deux ateliers, ouvrez le menu de la base
dans l’atelier SQL et choisissez **Base partagée avec Python…**. Saisissez
`clients.db`. Un nouveau nom copie les données SQL actuelles. Un nom existant
rouvre la base partagée. Dans Python, `sqlite3.connect("clients.db")` ouvre
cette base. Utilisez `execute()` avec des paramètres, `fetchone()` ou `fetchall()`
pour lire les lignes, et `commit()` pour enregistrer les écritures. Les deux
ateliers retrouvent les données validées à la prochaine requête. Une connexion
à `:memory:` conserve ses données uniquement pendant son utilisation. Le ZIP du projet Python
contient aussi les bases partagées utilisées par les scripts ouverts.

L’atelier rend les figures des pages 66 à 68 du manuel dans la zone de résultat.
Il prend en charge `matplotlib.lines.Line2D`, `gca().add_line()`, `figure()`,
`plot()`, `bar()`, `xlim()`, `ylim()`, `title()`, `xlabel()`, `ylabel()` et `show()`.
Cette sélection de fonctions utilise le moteur graphique local de TEC.

## Désinstaller

Fermez TECd. Pour une copie portable, mettez le dossier extrait ou `TECd.app` à la corbeille. Si vous avez utilisé `Installer-TECd.sh` sur Debian, lancez **Desinstaller-TECd.sh** dans le dossier extrait et confirmez. Le menu contextuel **Applications → TECd → Désinstaller TECd** propose la même opération. Les travaux personnels et le compte Admin sont conservés. Les copies additionnelles téléchargées via Admin se trouvent dans `TEC-Versions` ou dans le dossier personnel des versions.

## Emporter ses travaux

TECd enregistre automatiquement les travaux dans `Documents/TEC-Données`. Il reprend le dossier choisi avec une version précédente. Pour une copie portable personnelle, on peut aussi placer un dossier `TEC-Données` à côté du dossier de distribution avant le premier lancement. Pour un poste géré, `TEC_DONNEES` peut désigner le dossier individuel de l’élève sur le réseau.

Fermez les onglets TECd avant de copier ce dossier. Le fichier `travaux.tec.json` réunit les données des ateliers et les modifications apportées aux lexiques et aux explications. Une écriture interrompue sur le partage conserve une copie de secours dans le profil du système.

Les ateliers s’exécutent sur le poste. Au démarrage, TECd vérifie en arrière-plan si GitHub propose une version plus récente pour le poste. Le numéro de version de l’accueil passe alors en rouge. Les ateliers restent accessibles hors ligne. Les partages montés restent accessibles avec les droits de la session. Une évaluation qui exige la coupure d’Internet s’appuie sur les règles réseau de l’établissement.

## Administrer un poste

Cliquez sur le **cadenas** en bas à droite. La première fois, choisissez et confirmez un mot de passe d’au moins huit caractères. Le compte **admin** s’active à ce moment-là. Les fois suivantes, le cadenas ouvre la connexion. Le tableau de bord permet de modifier le mot de passe et de vérifier les mises à jour sur GitHub.

Pour partager le compte d’un poste entre les sessions, fournir le même dossier via `TEC_POSTES` ou le dossier `TEC-Postes` à côté de la distribution. Le nom du poste identifie sa fiche. Utiliser des noms de machines distincts. Autoriser les élèves à lire ce dossier et réserver l’écriture aux responsables, y compris pour changer un mot de passe. Un dossier personnel convient à une copie individuelle. La protection d’une distribution scolaire commune repose aussi sur les permissions du dossier du programme et des versions.

**Secours hors ligne**. Dans les réglages avancés (option `--reglages` du lanceur), le responsable crée une clé de secours sur son propre appareil et protège sa clé privée par une phrase de passe. Copier la valeur publique affichée dans la fiche de chaque poste à sa configuration. En cas d’oubli, le poste affiche un défi valable dix minutes. Le responsable choisit **Répondre à un défi**, puis transmet la réponse. Saisir cette réponse et le nouveau mot de passe dans une session autorisée à écrire dans le dossier des comptes. Le changement invalide le défi et les connexions existantes. La clé privée reste chez son détenteur.

**Mise à jour**. Avec Internet, ouvrir **Admin → Vérifier sur GitHub** et installer la version proposée. La barre affiche la quantité téléchargée et le pourcentage, puis la vérification et l’installation. Le tableau de bord indique la version en cours et celle qui est prête pour la prochaine ouverture. Fermer toutes les fenêtres ou tous les onglets de TECd, y compris Admin, puis relancer le raccourci habituel. Si l’ancienne session enregistre encore les travaux, la nouvelle attend leur enregistrement avant d’ouvrir les six ateliers. Le téléchargement de la plateforme est contrôlé par son empreinte SHA-256 GitHub et par la signature du manifeste TEC embarqué. Sur Mac, les mises à jour sont installées par défaut dans `~/Library/Application Support/TEC/TEC/versions`. TECd reconnaît aussi les versions déjà présentes dans l’ancien dossier `TEC-Versions` à côté de l’application. Sur Debian et Windows, ce dossier voisin reste l’emplacement par défaut. Sur les trois systèmes, `TEC_VERSIONS` permet de choisir un dossier de déploiement. Un dossier commun en lecture seule pour la session entraîne l’utilisation du dossier de versions personnel. Une installation interrompue laisse la version précédemment sélectionnée disponible. Les travaux restent dans le dossier de l’élève.

## Construire et publier

Le **choix 1** de `python3 scripts/tec.py` publie le commit et son manifeste signé sur `main`. Une modification du lanceur de bureau fait également progresser le numéro de version. GitHub Actions construit les quatre paquets sur des machines de leur plateforme, les décompresse et teste les ateliers ainsi que la reprise des travaux. Deux contrôles supplémentaires vérifient les dépendances du lanceur dans Debian 12 et 13. Après la réussite de ces tâches, le workflow publie ensemble les quatre archives dans GitHub Releases. Une exécution manuelle du workflow sur un commit signé produit des artefacts de test. La mise à jour du site web de production reste une opération de l’interface Admin de TECw. [Machines de construction GitHub](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

Pour essayer des modifications locales, installer `desktop/requirements.txt` dans un environnement Python de développement. Sur Linux, la machine de construction utilise Python avec le module Tk pour les réglages avancés. Lancer les commandes suivantes à la racine du projet.

```sh
python desktop/build.py --preview
python desktop/archive.py dist/desktop
```

Le mode aperçu utilise les ressources de la copie de travail et produit une version d’essai locale. La construction de diffusion vérifie le manifeste signé et l’identité des sources de bureau du commit. Les sources et les avis des bibliothèques incluses sont référencés dans le [fichier de licences](../desktop/NOTICE.md).
