# TEC

Six ateliers accessibles depuis l’accueil pour travailler dans le navigateur avec
HTML/CSS, JavaScript, Markdown, Python, SQL et Dactylo. Le guide propose un
premier exercice pour chacun et regroupe les ressources pour la classe.

## Demarrage rapide

Prérequis : Python 3.11 ou plus récent. Le site principal n'a pas besoin de
Node.js, PHP ni d'une base de donnees serveur.

```bash
python3 ServeurHTTP_Web.py
```

Ouvrir ensuite l'URL affichee dans le terminal. Par defaut, le serveur ecoute
uniquement sur la machine locale, sur `http://127.0.0.1:8000/`.

Pour rendre le site visible sur le reseau de la classe :

```bash
python3 ServeurHTTP_Web.py --host 0.0.0.0
```

Sur le serveur central de l'école, le lanceur `ServeurHTTP_Complet.py` écoute
déjà sur le réseau par défaut. Les élèves ouvrent par exemple
`http://192.168.1.1:8000/labs/python/`. Les fichiers Python (`open`, `read`,
`write`), `input()` et Turtle fonctionnent en HTTP grâce au relais
`python_bridge.py`. Conserver ce module et `site_admin.py` à côté du lanceur. Aucun serveur ni certificat
n'est nécessaire sur les postes élèves. Voir le
[déploiement en réseau](docs/deployment.md#réseau-de-lécole-en-http).

## Administration du site

Depuis le dossier de l’instance locale, lancer le serveur avec l’administration activée.

```bash
python3 ServeurHTTP_Web.py --admin
```

Au premier lancement, choisir le mot de passe dans le terminal. Ouvrir
`http://127.0.0.1:8000/admin/` et se connecter avec l’identifiant **admin**.
L’écran **Versions et mises à jour** affiche la version installée.
Le lien **Modifier mon mot de passe** permet de renouveler le mot de passe
propre à cette instance. Après enregistrement, se reconnecter sur chaque appareil.

Pour servir l’administration derrière HTTPS, consulter le
[guide de déploiement](docs/deployment.md#administration-de-linstance).

## Publier et installer une version

Depuis le dossier de développement, ouvrir le menu de diffusion.

```bash
python3 scripts/tec.py
```

Choisir **1 — Publier et pousser une version sur GitHub**. Le script teste le
projet, numérote la version si le logiciel a changé et pousse le commit sur la
branche `main` de `antoinemelo/webeLi-prog`. Pour inclure un nouveau fichier
au prochain envoi, le préparer avec `git add -- chemin/du/fichier` avant de
lancer le menu.

Le même choix prépare `dist/TEC-<version>.zip`, le paquet signé à déposer dans
**Admin → Déposer une version signée** sur webe.li. Choisir le fichier, le
vérifier puis cliquer sur **Installer sur cette instance**. Les autres instances
récupèrent ensuite cette version avec **Vérifier sur webe.li** puis **Installer**.
Pour une instance disposant encore de l’ancien écran, utiliser une première fois
**Vérifier sur GitHub** puis **Installer** afin d’activer ce nouveau circuit.

Le choix **2** prépare un dossier autonome. Depuis ce dossier, lancer
`python3 ServeurHTTP_Web.py` pour les six ateliers ou
`python3 ServeurHTTP_Web.py --admin` pour gérer l’instance. Le compte et le mot
de passe sont propres à cette copie. Un paquet signé transféré sur clé USB peut
aussi être déposé et installé depuis l’Admin local.

### Transférer les données pédagogiques

Dans Admin, ouvrir **Lexiques** ou **Explications des erreurs**. **Exporter**
télécharge la base installée sur le poste. Les lexiques utilisent SQLite
(`aide.db`, compatible avec pw-aide) et les explications utilisent le format
JSON UTF-8 (`diagnostics.json`) avec les messages français, allemands et anglais.

Pour transférer une base vers une autre instance, choisir le fichier dans
**Importer**, **Prévisualiser** les changements puis **Publier**. Pour récupérer
la base de webe.li, choisir **Vérifier sur webe.li** puis **Télécharger la version
disponible**. L’aperçu indique les ajouts, modifications et suppressions. La
restauration de la version précédente passe par le même aperçu. Chaque base
possède son propre numéro de version. Un nouvel import peut servir à reprendre
des changements de deux instances portant le même numéro après comparaison.

Les prérequis de signature, la première installation et la reprise après interruption
sont décrits dans le [guide de diffusion](docs/deployment.md#versions-github).

## Composants

- `index.html` : accueil et orientation vers les ateliers ;
- `labs/` : editeurs et exercices executes dans le navigateur ;
- `assets/` : styles, scripts, bibliotheques embarquees, aides et supports ;
- `ServeurHTTP_Web.py` : serveur statique recommande ;
- `ServeurHTTP_Fichiers.py` : depot de fichiers authentifie pour un reseau local ;
- `ServeurFTP_Fichiers.py` : solution FTP historique, non chiffree ;
- `blockchain/` : cas pratique pedagogique, avec services distants facultatifs ;
- `exam/` : integration du service distant reserve aux enseignants.

La cartographie detaillee est disponible dans
[`docs/architecture.md`](docs/architecture.md).

## Partage de fichiers en classe

Le serveur HTTP de fichiers genere un mot de passe temporaire lorsqu'aucun
secret n'est fourni :

```bash
python3 ServeurHTTP_Fichiers.py --host 0.0.0.0
```

Les identifiants sont affiches au demarrage. Pour fixer le secret sans le
placer dans le code source :

```bash
FILEWEB_USER=atelier FILEWEB_PASSWORD='un-secret-long' \
  python3 ServeurHTTP_Fichiers.py --host 0.0.0.0
```

Les fichiers recus sont places dans `partage/`. Ce contenu et sa base de
metadonnees ne sont pas versionnes.

## FTP historique

Installer la dependance optionnelle :

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Puis lancer `python3 ServeurFTP_Fichiers.py`. FTP transmet les identifiants et
les fichiers en clair : utiliser de preference le serveur HTTP authentifie et
limiter FTP a un reseau local de confiance.

## Validation

```bash
python3 tools/check_project.py
python3 -m unittest discover -s tests -v
```

Le premier outil verifie les liens locaux, la syntaxe Python et, si Node.js est
installe, la syntaxe JavaScript de premier niveau.

## Documentation

- [Architecture](docs/architecture.md)
- [Installation et exploitation](docs/deployment.md)
- [Securite et donnees](docs/security.md)
- [Guide utilisateur](labs/index.html)

## Statut et licence

Le produit est un environnement educatif, pas un bac a sable hostile ni une
plateforme de cryptomonnaie de production. Les archives du cas blockchain
contiennent leurs propres notices.

Aucune licence logicielle formelle n'est encore declaree a la racine du depot.
Avant une redistribution externe, choisir et ajouter explicitement la licence
souhaitee.
