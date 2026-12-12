# webeLi-prog / InformaticLi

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

Depuis le dossier du site, lancer le serveur avec l’édition activée.

```bash
python3 ServeurHTTP_Web.py --admin
```

Au premier lancement, choisir le mot de passe dans le terminal. Ouvrir
`http://127.0.0.1:8000/admin/` et se connecter avec l’identifiant **admin**.
Choisir un fichier, modifier son code puis cliquer sur **Enregistrer sur le site**.
La version précédente est disponible dans le même écran. Le compte et les copies
sont conservés dans un dossier privé propre à cette installation.

Le lancement habituel conserve le site en lecture seule pour les visiteurs.
Pour activer l’éditeur derrière HTTPS, consulter la
[configuration de l’administration](docs/deployment.md#administration-des-sources).

## Publier et installer une version

Le poste de développement publie les versions sur la branche `main` de
`antoinemelo/webeLi-prog`. Les instances web et locales les installent depuis
**Administration → Versions et mises à jour**. Le bouton **Vérifier sur GitHub**
affiche la version disponible. **Installer** applique le commit affiché.

```bash
# Première mise en ligne de webe.li/tec avec création du compte de cette instance
python3 scripts/tec.py bootstrap

# Nouvelles versions du logiciel (ajouter --add chemin/fichier pour un nouveau fichier)
python3 scripts/tec.py publish

# Préparer une distribution locale du dernier commit de cette copie de développement
python3 scripts/tec.py instance ../tec-classe
```

Dans le dossier distribué, lancer `python3 ServeurHTTP_Web.py --admin` et choisir
le mot de passe propre à l’instance. Les six ateliers fonctionnent sur le poste ou
le réseau de classe sans Git et sans connexion Internet. La rubrique des versions
contacte GitHub à la demande de l’administrateur.

Les prérequis, les chemins privés et la reprise après interruption sont détaillés
dans le [guide de diffusion](docs/deployment.md#versions-github).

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
