# Installation et exploitation

## Site principal

Le mode recommande pour un poste individuel est :

```bash
python3 ServeurHTTP_Web.py
```

Options disponibles :

```text
--host ADRESSE       adresse d'ecoute, 127.0.0.1 par defaut
--port PORT          port HTTP, 8000 par defaut
--cache-secondes N   duree du cache navigateur, 60 par defaut
```

Pour une salle de classe, `--host 0.0.0.0` rend le service accessible sur le
reseau. Verifier le pare-feu local et ne pas rediriger le port depuis Internet.

Le site suppose que son dossier est la racine HTTP. Un deploiement sous un
sous-chemin doit etre valide avec `python3 tools/check_project.py` et un test
navigateur des ateliers.

### Administration de l’instance

`python3 ServeurHTTP_Web.py --admin` sert les ateliers et l’administration sur
le même port. `ServeurHTTP_Complet.py --admin` propose le même accès sur le
serveur de classe. L’administrateur ouvre `http://127.0.0.1:8000/admin/`
depuis le serveur. Les élèves utilisent les ateliers en HTTP sur le réseau.

Le premier lancement interactif crée le compte **admin**. Une fois connecté,
choisir **Modifier mon mot de passe**, saisir le mot de passe actuel et confirmer
le nouveau (au moins 8 caractères). Le changement prend effet immédiatement pour
cette instance et ferme toutes ses sessions admin. Une session inactive expire
après 30 minutes. Cinq échecs en une minute bloquent la connexion pendant une minute
après le dernier échec. Le redémarrage du serveur conserve cette limite.

Chaque racine de site possède son dossier privé sous
`~/.config/informaticli/instances/` avec l’empreinte salée du mot de passe et
les sauvegardes des mises à jour. Pour personnaliser son emplacement, définir
`INFORMATICLI_ADMIN_DIR` hors de toute racine publiée. Sous Unix, ce dossier
doit appartenir au compte du service et avoir les droits `700`.

### Formulaire de contact

La page `contact.html` envoie le message au relais de courrier PHP de l’hébergeur.
Le destinataire est défini dans `admin/.env.contact.php`, fichier PHP privé qui
retourne une adresse e-mail. Ce fichier est exclu de Git et des copies locales.
L’amorçage FTPS l’installe s’il existe sur le poste de publication. Sur un site
déjà initialisé, déposer une seule fois ce fichier à côté de `admin/index.php`
(droits 600). Les mises à jour suivantes conservent ce réglage. Le formulaire
utilise l’origine HTTPS de l’instance et PDO SQLite pour limiter les envois.
Seuls le compteur et les empreintes d’adresse réseau nécessaires au quota sont
enregistrés. Les postes ServeurHTTP proposent un lien vers le formulaire hébergé.

### Versions GitHub

Le poste de publication utilise Python 3.11+, OpenSSL, Git et une identité autorisée à
pousser vers `antoinemelo/webeLi-prog`. Depuis `dev`, lancer
`python3 scripts/tec.py` et choisir **1 — Publier et pousser une version sur GitHub**.
La commande directe `python3 scripts/tec.py publish` convient aux automatisations.
Le script valide le projet, intègre les
modifications des fichiers suivis et les nouveaux fichiers préparés avec `git add`
ou indiqués par `publish --add chemin/fichier`, puis avance `main` depuis le commit courant. Une divergence Git
interrompt la publication. Les fichiers non suivis de la machine restent locaux.
Le transport de publication par défaut est SSH. `--remote origin` utilise
l’authentification du dépôt configuré. Chaque changement de logiciel fait avancer
le compteur trimestriel, par exemple `2026Q4.1` puis `2026Q4.2`. Le manifeste
`RELEASE.json` précise la version et les empreintes SHA-256 du contenu distribué.

Le script crée la clé privée de signature au premier envoi dans
`~/.config/informaticli/tec-signing/publisher.pem`. En conserver une copie privée
pour la migration du poste de publication. Seule la clé publique entre dans Git.
Le script signe le manifeste dans `RELEASE.sig` et inclut les deux fichiers dans
le commit de diffusion. Après le push, chaque administrateur ouvre **Vérifier sur
GitHub**, puis **Installer la version …**. Le serveur consulte la référence
`main`, lit le manifeste du commit désigné et télécharge ses fichiers à l’installation.

#### Transition depuis 2026Q4.5

L’Admin 2026Q4.5 de webe.li interroge encore son ancien catalogue PHP de logiciels.
Lorsque ce catalogue manque, le bouton **Vérifier sur webe.li** renvoie une erreur,
même après la publication Git. Pour permettre à ce bouton d’installer la version publiée :

1. Depuis `dev`, lancer `python3 scripts/tec.py` et choisir **4 — Vérifier la version de webe.li/tec et réparer l’ancien catalogue si nécessaire**.
   Le script compare les manifestes de l’instance et de GitHub. Sur une instance déjà passée
   au canal Git, il indique si elle est à jour ou quelle version installer depuis Admin.
2. Pour préparer le catalogue en 2026Q4.5, le script utilise la connexion Hostpoint ouverte
   dans le gestionnaire de fichiers Linux (GVfs). À défaut, saisir les identifiants **FTPS Hostpoint**
   dans le terminal. Le script lit la branche GitHub `main`,
   vérifie la signature du manifeste et les empreintes des fichiers, puis prépare les deux fichiers
   que l’ancien Admin attend dans le dossier privé `/.informaticli/tec-webe-li/distribution/`.
   Le transfert de l’archive est vérifié avant la publication du catalogue. Le script vérifie ensuite
   que le catalogue est lisible depuis webe.li. Une interruption permet de relancer le même choix.
3. Ouvrir **Admin → Vérifier sur webe.li → Installer la version …**. Cette action dans l’Admin
   applique la mise à jour du logiciel. L’écran suivant propose **Vérifier sur GitHub** pour les
   prochaines versions.

Le choix 4 utilise la version déjà publiée sur Git. Il fonctionne dès que la nouvelle version
est sur `main`, y compris si le script de réparation a été ajouté ensuite au poste de publication.
Le compte FTPS peut aussi être fourni via `TEC_FTPS_USER` et `TEC_FTPS_PASSWORD`.
Le mot de passe du compte Admin du site sert à l’étape 3.

Sur une copie **ServeurHTTP** restée en 2026Q4.5, l’amorçage local reste possible :
reprendre `tec_release.py` et `site_admin.py` du même commit de diffusion signé
dans la racine de la copie, relancer ServeurHTTP et installer la version depuis son Admin.

**Première mise en ligne.** `python3 scripts/tec.py bootstrap` regroupe la
publication GitHub et l’initialisation du serveur Hostpoint. Fournir le compte
FTPS dans le terminal ou via `TEC_FTPS_USER` et `TEC_FTPS_PASSWORD`.
L’hébergement utilise PHP 8 avec PDO SQLite, `proc_open` et Python 3. La vérification
des signatures nécessite la commande OpenSSL ou le module Python `cryptography`. Le dossier public par défaut est `/www/webe.li/tec`.
Un fichier de configuration propre à l’installation indique à la passerelle PHP
la racine privée FTPS `/.informaticli/tec-webe-li`. Pour un autre hébergement,
préciser `--url`, `--web-dir`, `--private-dir`, `--ftps-host`, `--python` et
`--access-file` (voir `bootstrap --help`). Le compte **admin** reçoit un secret
aléatoire. Le fichier suivant conserve le mot de passe initial remis sur le poste de publication, sous
`~/.config/informaticli/access/webe-li-tec.json`, avec des droits privés. Après un changement depuis l’administration, utiliser le nouveau mot de passe.

L’amorçage prépare le compte, la passerelle et l’autorisation d’installer le premier commit. Ouvrir
la rubrique Admin pour installer la version. Sur un site déjà initialisé,
les installations passent par cette rubrique.

**Instances locales.** `python3 scripts/tec.py instance ../tec-classe` extrait
les fichiers du commit local dans un nouveau dossier que l’on peut copier sur un
autre poste. Python suffit pour les ateliers et le relais. La vérification des paquets dans Admin utilise OpenSSL ou le module Python `cryptography`.
Chaque installation crée son compte lors du premier `--admin`. Sur une instance
créée avant la séparation des comptes par racine, définir explicitement
`INFORMATICLI_ADMIN_DIR=~/.config/informaticli/admin` pour retrouver son ancien
compte et ses sauvegardes. Conserver ce chemin pour cette seule instance.

**Application d’une version.** L’écran des versions lit le manifeste local hors
ligne. Une vérification explicite compare le manifeste installé à celui du commit Git.
L’installation vérifie sa signature avec la clé publique de l’instance, puis les
empreintes des fichiers. Les lexiques, le PDF du cours, `partage/`, les comptes et
les configurations d’hébergement sont conservés. Le catalogue des erreurs livré
avec le logiciel avance automatiquement si sa copie installée est intacte. Si elle
a été personnalisée, utiliser **Explications des erreurs → Versions → Compléter
avec le catalogue TEC installé** et valider l’aperçu pour ajouter les fiches et
exemples manquants en conservant les textes déjà présents.
Une modification locale incompatible est signalée par son chemin. Les versions
précédentes des fichiers modifiés sont conservées sous `before-*` dans le dossier
privé. Un journal permet la restauration après une erreur ou au redémarrage de
l’administration après une interruption. Sous ServeurHTTP une modification du
serveur Python le relance et demande une nouvelle connexion. Sous PHP, chaque
requête administrative démarre avec le code actuellement installé.

#### Hébergement sous HTTPS

Un hébergeur statique peut distribuer l’accueil et les ateliers par simple copie.
L’installation de versions depuis l’administration nécessite la passerelle
PHP/Python décrite ci-dessus, ou un serveur Python derrière un proxy HTTPS.
Le processus Python doit pouvoir écrire dans les répertoires du logiciel.

Pour un site Apache sous `/tec/`, lancer une instance locale du serveur Python
sur l’hôte web, depuis la racine effectivement publiée. Définir par exemple
`INFORMATICLI_ADMIN_ORIGIN=https://cours.exemple.ch` et utiliser
`python3 ServeurHTTP_Web.py --admin --host 127.0.0.1 --port 8100`.
Dans le VirtualHost **HTTPS**, avec les modules proxy, proxy_http et headers,
acheminer la rubrique administrative vers cette instance.

```apache
ProxyPreserveHost On
<Location "/tec/admin/">
    RequestHeader set X-Forwarded-Proto "https"
</Location>
ProxyPass        "/tec/admin/" "http://127.0.0.1:8100/admin/"
ProxyPassReverse "/tec/admin/" "http://127.0.0.1:8100/admin/"
```

Le VirtualHost HTTP doit rediriger vers HTTPS. Le proxy remplace l’en-tête de
protocole, conserve l’hôte public et communique avec Python sur la boucle locale.
Conserver les fichiers de configuration privés hors du répertoire publié. Servir
les ressources publiques (`.html`, `.js`, `.css`, `.py`, `.json`, `.txt`) comme
des fichiers statiques. L’option historique `--php` sert les pages publiques
dans un processus distinct.

### Exécution Python interruptible

Les serveurs fournis ajoutent `Cross-Origin-Opener-Policy: same-origin` et
`Cross-Origin-Embedder-Policy: require-corp` pour `/labs/python/` et
`/assets/aide/` (le lexique intégré). Ces en-têtes permettent le partage de
mémoire entre le Worker Python et l'interface **seulement en contexte sécurisé** :
HTTPS, ou l'exception accordée à `localhost` / `127.0.0.1`. Une adresse privée
comme `http://192.168.1.1:8000` n'a pas cette exception. Les autres ateliers
gardent leur politique.

#### Réseau de l'école en HTTP

Lancer sur le serveur central, dans le dossier du site :

```bash
python ServeurHTTP_Complet.py
```

Ce lanceur écoute sur `0.0.0.0:8000` par défaut. Les élèves utilisent par exemple
`http://192.168.1.1:8000/`. Les modules **`python_bridge.py` et `site_admin.py` doivent accompagner le
lanceur**. `ServeurHTTP_Web.py --host 0.0.0.0` prend également en charge le relais.
Il ne faut lancer aucun serveur sur les postes élèves et aucun certificat
n'est requis pour ce mode HTTP.

Quand la mémoire partagée n'est pas disponible, l'atelier utilise automatiquement
le relais HTTP : `open()`, `read()`, `write()`, les modifications des fichiers
pendant l'exécution, `input()` et Turtle restent disponibles. **Arrêter** et
**Échap** continuent d'interrompre le Worker. Les fichiers du projet restent
propres au navigateur de l'élève ; ce dispositif ne donne pas accès aux fichiers
du disque du serveur. Les réponses transitent temporairement par sa mémoire,
sans écriture sur disque. Les allers-retours réseau peuvent ralentir les
programmes faisant beaucoup de lectures ou d'appels Turtle.

Pour mettre à jour le serveur central, installer la version depuis son compte Admin.
Actualiser ensuite les pages des élèves. Le mode optionnel `--php`
utilise un autre serveur et **ne fournit pas ce relais** ; pour cet atelier en
HTTP, utiliser le lancement ci-dessus sans `--php`.

#### Hébergement statique en HTTPS

Sur Apache, IIS ou un autre serveur sans le relais Python, fournir les deux
en-têtes ci-dessus et utiliser HTTPS avec un certificat reconnu par les postes.
Pour un atelier intégré dans une iframe, la page parente doit également permettre
l'isolation. Sur un hébergement statique sans isolation ni relais, les calculs
simples restent possibles ; les appels aux fichiers, à `input()` et à Turtle
affichent une erreur de configuration. Aucun code élève n'est exécuté sur le serveur.

### Publication Apache sous `/tec/`

Pour `https://webe.li/tec/`, les fichiers `labs/python/.htaccess` et
`assets/aide/.htaccess` fournissent ces en-têtes avec `mod_headers`. Les inclure
dans les transferts, même si le logiciel de synchronisation masque les fichiers
commençant par un point. Vérifier les réponses HTTP et `crossOriginIsolated`
dans l'atelier après publication.

Les mises à jour passent par la rubrique **Versions et mises à jour**. Les deux
bases pédagogiques peuvent être publiées séparément dans **Lexiques** et
**Explications des erreurs**. La passerelle PHP de webe.li sert les numéros de version et les deux bases
pédagogiques depuis l’hébergement de TEC. Les six ateliers consultent
les fichiers pédagogiques de leur propre instance.

## Serveur HTTP de fichiers

```bash
python3 ServeurHTTP_Fichiers.py --host 0.0.0.0
```

Options principales :

```text
--root DOSSIER       dossier partage, `partage/` par defaut
--lecture-seule      desactive upload, creation, renommage et suppression
--max-upload-mio N   taille maximale d'une requete, 100 Mio par defaut
--user NOM           utilisateur HTTP Basic
--password SECRET    secret HTTP Basic (variable d'environnement preferee)
```

Variables correspondantes : `FILEWEB_USER` et `FILEWEB_PASSWORD`. Sans mot de
passe, un secret aleatoire est genere a chaque demarrage.

Sauvegarder le contenu de `partage/` avant un atelier important. La suppression
reste limitee aux dossiers vides, mais elle est immediate.

## Serveur FTP

FTP est fourni uniquement pour les environnements historiques. Installer
`requirements.txt`, puis utiliser les variables `FTP_USER` et `FTP_PASSWORD`.
Sans secret, un mot de passe temporaire est genere. FTP n'apporte aucun
chiffrement ; un observateur du reseau peut lire les identifiants et les
fichiers.

## Qualification avant publication

```bash
python3 tools/check_project.py
python3 -m unittest discover -s tests -v
```

Tester ensuite manuellement au minimum : accueil, ouverture de chaque atelier,
execution d'un exemple, sauvegarde/restauration locale, import/export SQL et
affichage du lexique.

Pour la régression navigateur de Python, avec Playwright et Chromium disponibles
et le serveur local démarré :

```bash
node tools/check_python_browser.cjs
```

Pour reproduire le réseau HTTP sans l'exception de sécurité de `localhost`,
avec `ServeurHTTP_Complet.py` lancé sur le port 8000 :

```bash
PYTHON_LAB_HTTP_LAN=1 node tools/check_python_browser.cjs
```

La régression des scripts multiples utilise les mêmes variables et le même serveur :

```bash
PYTHON_LAB_HTTP_LAN=1 node tools/check_python_scripts_browser.cjs
```

Elle vérifie la limite de trois scripts, le verrouillage pendant une exécution,
les sauvegardes séparées (y compris les annulations et erreurs), l'annulation des
modifications par script, le partage du seul code actif, les fichiers communs,
la restauration après rechargement et la présentation sur ordinateur et mobile.

Ce mode utilise `http://atelier.test:8000`, résolu vers le serveur de test par
Chromium uniquement, et vérifie que `isSecureContext` et `crossOriginIsolated`
sont faux. Il exerce aussi deux navigateurs élèves distincts. Aucun changement
du DNS de l'école ou du fichier `hosts` n'est nécessaire.

Le test vérifie notamment une boucle infinie sans arrêt automatique, le bouton
rouge différé, l'édition des fichiers pendant une boucle, la conservation des
écritures après interruption, la console bornée, `input()` et Turtle. Les
tests de `input()` couvrent une réponse vide, les accents, plusieurs saisies,
l'annulation et une nouvelle exécution après annulation. En HTTP, une saisie
attend également 26 secondes pour vérifier le renouvellement de l'attente réseau. Les
variables `PLAYWRIGHT_MODULE`, `CHROMIUM_EXECUTABLE` et `PYTHON_LAB_URL`
permettent de préciser le module, le navigateur et l'adresse de test.

Pour la régression navigateur Markdown, avec les mêmes prérequis :

```bash
node tools/check_markdown_browser.cjs
```

`MARKDOWN_LAB_URL` permet de tester le site publié. Le test vérifie la coloration
des blocs de code, les thèmes clair et sombre, les langages inconnus, la
restauration après rechargement et l'export HTML. Il vérifie aussi le rendu sans
la bibliothèque de coloration et l'absence d'erreur JavaScript.

## Vérification après publication du 11 novembre 2026

La publication sur `https://webe.li/tec/` a été contrôlée après le transfert.
Le site est statique : aucune migration applicative ni activation supplémentaire
n'est nécessaire. Les contrôles de l'atelier Python sont terminés avec succès.
Le [rapport de vérification](publication-2026-11-11.json) conserve les empreintes
des fichiers et les résultats.

- 186 fichiers accessibles en HTTP 200, dont 178 identiques au dossier `dev`.
  Les sept pages HTML différentes contiennent l'habillage WebeLi et la navigation
  du site publié ; le PDF publié correspond exactement à `../Th_Ex_2026.pdf`.
- En-têtes d'isolation actifs pour Python et son lexique, avec vérification
  de `crossOriginIsolated` et du chargement du lexique intégré.
- Validation statique, 38 tests unitaires et régression navigateur Python réussis
  sur le site publié, y compris sauvegarde, interruption, fichiers en direct,
  Turtle, restauration après rechargement et affichage mobile.
- Accueil, HTML, JavaScript, rendu et restauration Markdown, export/import SQL
  et ouverture de la dactylographie vérifiés.

Le test de conservation des fichiers attend désormais l'écriture et la sortie
du programme avant l'arrêt : en ligne, un Worker froid peut encore charger
l'interpréteur lorsque le bouton Arrêter apparaît.

Une anomalie distincte avait été détectée dans la bibliothèque de coloration Markdown :
`assets/js/dist/highlight@11.11.1/common_min.js` est une version CommonJS et produit
`require is not defined` dans le navigateur. Le rendu Markdown fonctionnait,
y compris les blocs de code, mais cette anomalie faisait échouer le contrôle
général « aucune erreur JavaScript ». Aucun fichier distant ni aucune donnée
de production n'a été modifié pendant cette vérification initiale.

### Correctif Markdown publié le 11 novembre 2026

L'anomalie est corrigée en local et sur le site. La page charge désormais le
[fichier navigateur officiel de highlight.js 11.11.1](https://github.com/highlightjs/cdn-release/tree/11.11.1/build)
(`highlight_min.js`) et sa licence BSD-3-Clause est conservée avec la bibliothèque.
Le rendu utilise l'API `renderer.code` de Marked ; l'ancienne option `highlight`
était ignorée par la version 16.2.1 embarquée. Le thème GitHub clair est chargé
lorsque l'interface est claire ; la palette sombre reste utilisée en mode sombre.
Les langages inconnus restent du texte échappé. Le script de l'atelier porte
une nouvelle référence de cache pour charger le correctif après actualisation.

Cinq fichiers ont été publiés par FTPS, après sauvegarde des deux fichiers
remplacés dans `../.publication-backups/markdown-20261111T035900Z/`. Chaque transfert
a été relu et vérifié. Aucun fichier distant n'a été supprimé.

La validation statique, les 38 tests unitaires et la régression navigateur
Markdown passent. Cette dernière a été exécutée en local puis en ligne :
coloration de plusieurs langages, thèmes, restauration, export HTML et rendu
sans la bibliothèque de coloration. Le contrôle général des ateliers passe
également sans erreur JavaScript ni réponse HTTP en échec.
Le [rapport du correctif](markdown-correction-2026-11-11.json) conserve les résultats,
les empreintes des fichiers publiés et la référence de sauvegarde.

## Projets et scripts multiples publiés le 11 novembre 2026

Pour transférer cette évolution avec le dossier `dev`, inclure :

- `labs/html/index.html`, `labs/markdown/index.html`, `labs/python/index.html` et `labs/sql/index.html` ;
- `assets/js/workshop-project.js`, `assets/js/workshop-documents.js` et `assets/js/html-css-files.js` ;
- `assets/js/html.js`, `assets/js/markdown.js`, `assets/js/sql.js`, `assets/js/python-scripts.js` et `assets/js/python-files.js` ;
- `assets/js/app.js`, `assets/js/dico.js` et `assets/css/app.css`.

Les pages portent la référence de cache `20261111-projects`. Actualiser après le
transfert (Ctrl+F5 si nécessaire). Aucun certificat HTTPS n'est requis : l'ouverture
utilise un sélecteur de fichiers classique en HTTP réseau, et les exports utilisent
les téléchargements du navigateur. Les données restent propres au navigateur et
à l'adresse du site ; une sauvegarde locale n'écrit pas sur le serveur de l'école.

Les CSS HTML deviennent communs à tous les documents ouverts. La migration
conserve les anciens contenus, y compris les variantes portant le même nom.
SQL accepte trois scripts, avec une base commune conservée quand on change ou
réinitialise un script. Les ZIP Projet incluent tous les scripts ouverts, ainsi
que les CSS HTML, les fichiers de données Python ou la base SQLite selon l'atelier.
Markdown possède maintenant aussi le menu Projet.

Contrôles navigateur contre le serveur local sur le port 8000 :

```bash
node tools/check_workshop_documents_browser.cjs
node tools/check_projects_browser.cjs
```

Ils acceptent `PLAYWRIGHT_MODULE` et `CHROMIUM_EXECUTABLE`.
`WORKSHOP_BASE_URL=https://webe.li/tec/` permet aussi de lancer
`check_projects_browser.cjs` sur le site publié, dans des profils de test séparés. Chromium utilise
`http://atelier.test:8000` redirigé vers `127.0.0.1` pour reproduire un contexte
HTTP non sécurisé. Les contrôles couvrent trois documents, les sauvegardes séparées,
les annulations et erreurs, l'historique d'annulation, le rechargement, les CSS
communs, la migration des anciennes sessions, les imports/exports ZIP, les images,
les contenus des quatre archives et la réouverture de la base SQLite exportée.
Les sélecteurs natifs sont simulés dans un profil séparé ; les imports et
les téléchargements HTTP utilisent les véritables contrôles du navigateur.

La publication a été effectuée depuis le commit `ccf0f81` sur la branche
`agent/harden-and-document`. Les 18 fichiers ont été transférés par FTPS après
sauvegarde des anciennes versions, puis relus et comparés par empreinte SHA-256.
La vérification HTTPS confirme les 18 fichiers et les en-têtes d'isolation de
Python et de son lexique. Les tests en ligne des projets HTML, Markdown, Python
et SQL, les ZIP complets, les entrées/sorties Python et Turtle, la coloration
Markdown et le contrôle général du site passent. Les bases SQLite existantes
et les données de partage n'ont pas été remplacées.

Le [rapport de publication](projects-publication-2026-11-11.json) conserve les
empreintes, la référence de sauvegarde et les résultats de validation.
