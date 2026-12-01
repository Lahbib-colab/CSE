# Tester le site en intranet et sur Internet

Le même programme sert les deux cas. Seul change la façon de le lancer.
Prérequis : Python 3.9+ (sous Windows : python.org, cocher « Add to PATH » ; le lanceur `py` est installé avec).

## 1. Intranet (réseau de l'entreprise ou Wi-Fi maison)

1. Sur l'ordinateur qui fera office de serveur, lancez **`lancer-intranet.bat`** (Windows) ou `./lancer-intranet.sh` (Mac/Linux).
2. Le script affiche l'adresse IP de l'ordinateur (ex. `192.168.1.20`).
3. Premier passage : ouvrez `http://192.168.1.20:8080` et créez le compte administrateur.
4. Les autres appareils du même réseau ouvrent la même adresse (téléphone sur le même Wi-Fi, collègues, etc.).

Si les autres appareils n'y accèdent pas : autorisez Python dans le **pare-feu Windows** (réseau privé) ; l'ordinateur serveur doit rester allumé.
Sans HTTPS, les mots de passe circulent en clair sur le réseau local : acceptable pour un test ou un réseau de confiance, à compléter par HTTPS pour un usage réel.

## 2. Internet (test rapide, gratuit, avec HTTPS)

Avec un tunnel, votre ordinateur est publié sur une adresse `https://…` sans rien configurer sur votre box.

1. Lancez **`lancer-internet.bat`** / `./lancer-internet.sh` (écoute en local, cookies sécurisés activés).
2. Dans une autre fenêtre, lancez un tunnel, par exemple Cloudflare :
   `cloudflared tunnel --url http://localhost:8080`
   (téléchargement : developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads — ou `ngrok http 8080`).
3. Le tunnel affiche une adresse `https://xxxx.trycloudflare.com` : ouvrez-la depuis n'importe où, créez l'administrateur **tout de suite** (le premier arrivé le crée), puis les comptes des salariés.
4. Fermer le tunnel ou l'ordinateur coupe l'accès. L'adresse change à chaque lancement du tunnel.

## 3. Internet en continu (usage réel)

Hébergez sur un petit serveur (VPS Linux, quelques euros par mois) avec Docker (`Dockerfile` fourni) ou directement `python3 server.py`,
derrière Caddy ou Nginx qui fournit le certificat HTTPS d'un nom de domaine. Gardez `CSE_HOST=127.0.0.1` et `CSE_SECURE_COOKIES=1`.
Exemple Caddy (`Caddyfile`) :

    cse.votre-domaine.fr {
        reverse_proxy 127.0.0.1:8080
    }

## À retenir

- Les données sont dans un seul fichier (`data/cse.sqlite3`) : copiez-le pour sauvegarder ; une base de test peut être jetée en le supprimant (serveur arrêté).
- Pour passer du test à l'usage réel, supprimez `data/` pour repartir d'une base vierge.
- `CSE_SECURE_COOKIES=1` exige HTTPS (sinon la connexion échoue) ; en intranet sans HTTPS, laissez-le à 0.
