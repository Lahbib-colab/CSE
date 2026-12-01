# Site CSE – version à héberger

Site de CSE (commandes groupées, partenaires, remboursements) avec **base SQLite**,
**authentification côté serveur** et API. Python 3.9+ uniquement, **aucune dépendance à installer**.

## Démarrer

    python3 server.py
    # puis ouvrir http://127.0.0.1:8080

À la **première visite** (base vide), le site propose de créer le compte administrateur : nom, e-mail, mot de passe.
Ce formulaire disparaît dès qu'un compte existe. Ensuite, l'administrateur crée les comptes des salariés
(page **Salariés** : e-mail, matricule, budget annuel, mot de passe initial) et chacun peut changer son mot de passe
(bouton **Mot de passe**). Il n'y a ni compte ni donnée d'exemple.

Astuce : créez le compte administrateur vous-même juste après le démarrage, avant d'exposer le site sur Internet.
Vous pouvez aussi le créer sans passer par le navigateur :

    CSE_ADMIN_EMAIL=admin@votre-cse.fr CSE_ADMIN_PASSWORD='un-mot-de-passe-solide' python3 server.py

Production : `CSE_SECURE_COOKIES=1 CSE_HOST=127.0.0.1 python3 server.py` derrière un reverse proxy HTTPS.

Avec Docker :

    docker build -t cse-site .
    docker run -d -p 8080:8080 -v cse-data:/data -e CSE_SECURE_COOKIES=1 cse-site

## Variables d’environnement

| Variable | Rôle | Défaut |
|---|---|---|
| `CSE_DB` | chemin du fichier SQLite | `data/cse.sqlite3` |
| `CSE_HOST` / `CSE_PORT` | adresse et port d’écoute | `127.0.0.1` / `8080` |
| `CSE_SECURE_COOKIES` | `1` : cookie `Secure` + HSTS (à activer derrière HTTPS) | désactivé |
| `CSE_SESSION_HOURS` | durée d’une session | `12` |
| `CSE_ADMIN_EMAIL`, `CSE_ADMIN_PASSWORD` | crée le premier administrateur si la base est vide (optionnel) | — |

Lanceurs prêts à l’emploi (Windows et Mac/Linux) et mode d’emploi intranet / Internet : voir **GUIDE-INSTALLATION.md**.

## Mise en ligne (à ne pas oublier)

- **HTTPS obligatoire** : placez le serveur derrière un reverse proxy (Caddy, Nginx, Traefik…) qui gère le certificat, gardez `CSE_HOST=127.0.0.1` et activez `CSE_SECURE_COOKIES=1`.
- **Sauvegarde** : copiez le fichier SQLite (`sqlite3 cse.sqlite3 ".backup sauvegarde.sqlite3"`, serveur arrêté ou non), par exemple chaque nuit.
- Derrière un proxy, tous les clients ont la même adresse IP côté serveur : la limitation de tentatives se fait alors surtout par adresse e-mail (5 échecs / 10 min).
- Une seule instance du serveur par fichier de base.

## Ce qui est protégé côté serveur

- Mots de passe : PBKDF2-HMAC-SHA256 (240 000 itérations) salé ; session par cookie `HttpOnly`, `SameSite=Strict`, jeton stocké haché.
- Chaque route vérifie le rôle : un salarié ne voit et ne modifie que ses commandes et demandes ; les routes d’administration lui sont fermées.
- Prix, budget annuel, stocks, plafonds de remboursement : **recalculés par le serveur** (le navigateur n’est qu’un affichage).
- Protection CSRF (en-tête `X-CSE`, contrôle de l’origine), CSP stricte, requêtes SQL paramétrées, limitation des tentatives de connexion, journal des connexions.
- Montants stockés en centimes ; le budget de subvention se renouvelle chaque année civile.

## Limites connues

- Les justificatifs de remboursement sont saisis par référence (pas de dépôt de fichier).
- Pas d’envoi d’e-mails ni de réinitialisation automatique du mot de passe : l’administrateur en définit un nouveau.
- Taux, plafonds, prix et partenaires fournis sont des exemples : à adapter dans l’interface d’administration.
- Les e-mails et noms des salariés sont des données personnelles : informez les utilisateurs (RGPD) et limitez l’accès au serveur.

## Tests

    python3 -I -m unittest discover -s tests          # API : rôles, budget, stocks, plafonds, sécurité (30 tests)
    python3 tests/serve_seeded.py 8099 &              # serveur jetable avec comptes d'exemple (tests uniquement)
    node tests/front_smoke.js http://127.0.0.1:8099   # interface contre ce serveur (Node 18+)

## Contenu

    server.py        API, base SQLite, authentification, fichiers statiques
    static/          interface (index.html, app.js, style.css)
    tests/           tests automatisés (les comptes d'exemple n'existent que là)
    Dockerfile
