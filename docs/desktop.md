# TECd en classe

TECd ouvre les six ateliers de TECw dans sa propre fenêtre. Le moteur d’affichage, Python, SQLite, les polices et les ressources des ateliers sont livrés dans la distribution. Une session graphique standard et un dossier personnel accessible en écriture suffisent sur les plateformes prises en charge.

## Télécharger et ouvrir

Sur l’accueil ou le guide de TECw, sélectionner l’icône de téléchargement à gauche du pied de page. Les liens apparaissent pour les archives effectivement publiées. GitHub héberge également la [liste publique des versions](https://github.com/antoinemelo/webeLi-prog/releases).

| Poste | Archive à décompresser | Fichier à ouvrir |
| --- | --- | --- |
| Windows 11 x64 | `TECd-Windows-x64.zip` | `TECd/TECd.exe` |
| macOS 27 sur Apple Silicon | `TECd-macOS-arm64.zip` | `TECd.app` |
| Mac Intel compatible avec macOS 26 | `TECd-macOS-x64.zip` | `TECd.app` |
| Debian 12 ou 13 avec bureau, amd64 | `TECd-Debian-amd64.tar.gz` | `TECd/TECd` |

Décompresser l’archive entière. Sous Windows, conserver le dossier `_internal` à côté de l’exécutable. Sur Mac et Debian, décompresser sur un volume prenant en charge les liens symboliques et les permissions d’exécution. Une clé exFAT peut transporter l’archive et les travaux. Si le poste interdit l’exécution depuis la clé ou le partage, utiliser le dossier d’applications utilisateur autorisé par l’établissement. Les paquets Windows et Mac sont distribués sans certificat commercial ni notarisation Apple. Tester l’ouverture avec une session élève avant la première évaluation. [Compatibilité macOS 27](https://support.apple.com/en-us/127255)

## Emporter ses travaux

1. Au premier lancement, choisir **son propre dossier**. TECd propose `Documents/TEC-Données`. On peut aussi choisir son espace individuel sur le serveur de fichiers ou un dossier sur sa clé.
2. Le dossier actif figure en bas de la fenêtre. Les ateliers restent utilisables pendant l’enregistrement. Pour changer de dossier, choisir **TECd → Dossier des travaux**, puis relancer l’application.
3. Avant de retirer la clé, fermer la fenêtre et attendre sa fermeture. Copier le dossier personnel, puis l’ouvrir sur l’autre poste. Le fichier `travaux.tec.json` réunit les scripts, les projets enregistrés par les ateliers, la base SQL, les résultats de frappe et les éventuelles modifications du lexique et des explications.
4. En cas de coupure du partage, TECd conserve les écritures dans la session locale et indique le chemin du secours. Reconnecter le support et reprendre dans la même session. Si le fichier sur le partage a été modifié entre-temps, conserver les deux copies. Pour ouvrir le secours séparément, le copier dans un autre dossier sous le nom `travaux.tec.json`.

Chaque élève choisit un dossier distinct même si toute la classe lance le même exécutable. Le premier poste mémorise le choix. Pour une clé personnelle portant un dossier `TEC-Données` à côté du dossier du programme, le choix est mémorisé relativement au programme. Sur un nouveau poste, sélectionner le dossier de la clé au premier lancement. Les préférences de la fenêtre et la copie de secours restent dans le profil du système.

Les ateliers s’exécutent sur le poste. Aucune vérification de version au démarrage ni pendant la saisie. Les partages montés restent accessibles avec les droits de la session. Une évaluation qui exige la coupure d’Internet s’appuie sur les règles réseau de l’établissement.

## Administrer un poste

Dans **Administration → Configurer ce poste**, choisir le dossier des comptes et un mot de passe distinct d’au moins huit caractères. Le compte s’appelle **admin**. Utiliser **Administration → Connexion** pour vérifier ou installer une version et **Modifier mon mot de passe** pour le renouveler.

Pour partager le compte d’un poste entre les sessions, fournir le même dossier via `TEC_POSTES` ou le dossier `TEC-Postes` à côté de la distribution. Le nom du poste identifie sa fiche. Utiliser des noms de machines distincts. Autoriser les élèves à lire ce dossier et réserver l’écriture aux responsables, y compris pour changer un mot de passe. Un dossier personnel convient à une copie individuelle. La protection d’une distribution scolaire commune repose aussi sur les permissions du dossier du programme et des versions.

**Secours hors ligne**. Depuis le menu Administration, le responsable crée une clé de secours sur son propre appareil et protège sa clé privée par une phrase de passe. Copier la valeur publique affichée dans la fiche de chaque poste à sa configuration. En cas d’oubli, le poste affiche un défi valable dix minutes. Le responsable choisit **Répondre à un défi**, puis transmet la réponse. Saisir cette réponse et le nouveau mot de passe dans une session autorisée à écrire dans le dossier des comptes. Le changement invalide le défi et les connexions existantes. La clé privée reste chez son détenteur.

**Mise à jour**. Avec Internet, ouvrir **Admin → Vérifier sur GitHub**, choisir la version puis fermer et rouvrir TECd. Le téléchargement de la plateforme est contrôlé par son empreinte SHA-256 GitHub et par la signature du manifeste TEC embarqué. L’installation écrit dans `TEC-Versions` à côté de la distribution, ou dans `TEC_VERSIONS` si configuré. Un dossier commun en lecture seule pour la session entraîne l’utilisation du dossier de versions personnel. Une installation interrompue laisse la version précédemment sélectionnée disponible. Les travaux restent dans le dossier de l’élève.

## Construire et publier

Le **choix 1** de `python3 scripts/tec.py` publie le commit et son manifeste signé sur `main`. Une modification du lanceur de bureau fait également progresser le numéro de version. GitHub Actions construit les quatre paquets sur des machines de leur plateforme, les décompresse et teste les ateliers ainsi que la reprise des travaux. Deux contrôles supplémentaires vérifient les dépendances du moteur dans Debian 12 et 13. Après la réussite de ces tâches, le workflow publie ensemble les quatre archives dans GitHub Releases. Une exécution manuelle du workflow sur un commit signé produit des artefacts de test. La mise à jour du site web de production reste une opération de l’interface Admin de TECw. [Machines de construction GitHub](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

Pour essayer des modifications locales, installer `desktop/requirements.txt` dans un environnement Python de développement. Sur Linux, la machine de construction doit fournir `libxcb-cursor0`. Lancer les commandes suivantes à la racine du projet.

```sh
python desktop/build.py --preview
python desktop/archive.py dist/desktop
```

Le mode aperçu utilise les ressources de la copie de travail et produit une version d’essai locale. La construction de diffusion vérifie le manifeste signé et l’identité des sources de bureau du commit. Les sources et les avis des bibliothèques incluses sont référencés dans le [fichier de licences](../desktop/NOTICE.md).
