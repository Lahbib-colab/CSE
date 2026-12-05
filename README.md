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

## Export des commandes

Page **Commandes** (administrateur) : boutons **Exporter en CSV** et **Exporter en PDF**. L'export suit les filtres affichés (statut, recherche).
Contenu : référence, date, statut, nom et matricule du salarié, prestataire, article, **quantité souhaitée**, prix unitaire CSE, **total CSE**, prix public et subvention, avec le total général.
Le CSV (séparateur « ; », UTF-8) s'ouvre directement dans Excel ; le PDF (A4 paysage) détaille chaque commande ligne par ligne.

## Mots de passe oubliés

Il n'y a pas d'envoi d'e-mail : sur l'écran de connexion, « Mot de passe oublié ? » invite à contacter le CSE.
L'administrateur ouvre **Salariés → Réinitialiser le mot de passe** : un mot de passe provisoire (10 caractères) est généré et affiché une seule fois,
les sessions de la personne sont fermées, et elle doit choisir un nouveau mot de passe dès sa connexion (rien d'autre n'est accessible avant).
Même principe à la création d'un compte (case « Demander un nouveau mot de passe à la prochaine connexion », cochée par défaut).

## Pièces jointes des remboursements

Le salarié joint ses justificatifs (PDF, JPEG, PNG ; 5 Mo et 5 fichiers maximum par demande) en créant la demande, ou plus tard avec « Ajouter une pièce » tant qu'elle est en attente.
Le type réel du fichier est vérifié par le serveur (un exécutable renommé en .pdf est refusé). Seuls le salarié concerné et les administrateurs peuvent ouvrir un fichier.
Les fichiers sont stockés **dans la base SQLite** : une seule sauvegarde suffit, mais la base grossit avec les justificatifs.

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

- Pas d’envoi d’e-mails : la réinitialisation du mot de passe passe par l’administrateur (mot de passe provisoire).
- Pas d’antivirus sur les pièces jointes (seuls PDF, JPEG et PNG sont acceptés, type vérifié).
- Taux, plafonds, prix et partenaires fournis sont des exemples : à adapter dans l’interface d’administration.
- Les e-mails et noms des salariés sont des données personnelles : informez les utilisateurs (RGPD) et limitez l’accès au serveur.

## Tests

    python3 -I -m unittest discover -s tests          # API : rôles, budget, stocks, plafonds, sécurité (32 tests)
    python3 tests/serve_seeded.py 8099 &              # serveur jetable avec comptes d'exemple (tests uniquement)
    node tests/front_smoke.js http://127.0.0.1:8099   # interface contre ce serveur (Node 18+)

## Contenu

    server.py        API, base SQLite, authentification, fichiers statiques
    static/          interface (index.html, app.js, style.css)
    tests/           tests automatisés (les comptes d'exemple n'existent que là)
    Dockerfile

## Droits au CSE, justificatifs et barème

- **Mes droits** (salarié) : situation familiale (seul, marié, pacsé, concubin), enfants à charge (avec leur année de naissance) et classification de la convention collective de la métallurgie (groupe A à I + classe 1 à 18, ex. `C6`). Justificatifs demandés : livret de famille ou attestation de PACS (marié, pacsé ou enfants), justificatif de domicile (seul ou concubin), dernière fiche de paie (toujours).
- **Droits et barème** (administrateur) : ouvrir, valider ou refuser (avec motif) chaque justificatif, corriger une déclaration, modifier le barème (tranches de classes, supplément couple, supplément par enfant, plafond d’enfants) et rendre le dossier obligatoire pour commander ou demander un remboursement.
- Le budget annuel suit le barème **dès que le dossier est validé** ; avant, c’est le budget provisoire fixé sur la fiche du salarié. Modifier sa déclaration remet les justificatifs validés en vérification.
- Les montants du barème fournis par défaut sont **des exemples** à adapter. Le serveur vérifie le type réel des fichiers (PDF, JPEG, PNG, 5 Mo) mais ne lit pas leur contenu : la vérification reste humaine.
- Les PDF et images s’ouvrent dans une fenêtre du site (lien « Ouvrir dans un nouvel onglet » en secours).

## Images des articles et logos des prestataires

Dans l’administration, les formulaires « Prestataire » et « Article » acceptent une image JPEG ou PNG (2 Mo maximum, vérifiée sur son contenu). Un article sans photo affiche le logo de son prestataire, et à défaut l’initiale. Les images sont stockées dans la base SQLite.

## Chèques-vacances

Le **CSE propose** chaque année des chèques-vacances à chaque salarié, **sans obligation d’achat**, sans lien avec le budget de subvention, les remboursements ou les activités.

- Le droit est calculé automatiquement : droit de base selon la tranche de classes (convention de la métallurgie), plus un supplément couple et un supplément par enfant ; une part est prise en charge par le CSE (taux de base + points couple + points par enfant, plafonné), le reste est à payer par le salarié. Barème par défaut (classes : droit de base / taux de prise en charge) : **1-6 : 300 € / 90 %**, **7-10 : 270 € / 85 %**, **11-18 : 60 € / 60 %**. Le supplément enfant **exclut tout enfant ayant atteint (ou dépassé) 16 ans au cours de l’année de référence** : le salarié indique l’année de naissance de chaque enfant dans « Mes droits » (une année d’enfant non renseignée reste comptée). Exemple : C6, marié, 2 enfants de moins de 16 ans → 500 € de chèques-vacances, 90 % pris en charge, **50 € à payer** ; avec un 3e enfant né il y a 16 ans ou plus, rien ne change.
- **Salarié** (page « Chèques-vacances ») : voit son offre et le détail du calcul, choisit « Je souhaite en bénéficier » ou « Non merci », peut changer d’avis tant que les chèques ne sont pas remis.
- **Administrateur** : modifie le barème, voit pour chaque salarié le droit, la part du CSE, le reste à payer, l’état du dossier et le choix, puis marque les chèques comme remis (dossier de droits validé obligatoire ; montants figés à la remise).
- Les montants et taux par défaut sont **des exemples** à adapter.

## Démonstration en ligne (GitHub Pages)

Le dossier `docs/` contient une **version de démonstration autonome** (un seul fichier, sans serveur) : les données restent dans le navigateur de chaque visiteur et les fichiers sont limités à 600 Ko. Ce n’est pas le vrai site (qui nécessite `server.py`), mais la même interface pour la tester.

Activation : sur GitHub, **Settings → Pages → Build and deployment → Source : Deploy from a branch → Branch : `main`, dossier `/docs` → Save**. Le site est alors disponible sur `https://lahbib-colab.github.io/CSE/`.
Comptes d’essai (affichés sur l’écran de connexion) : `admin@cse.test` / `Admin2026!`, `camille.laurent@cse.test` / `Camille2026!`, `mehdi.benali@cse.test` / `Mehdi2026!`.

## Interface : navigation, icônes, logo et mode sombre

- Navigation sans barre de défilement : les menus passent à la ligne sur ordinateur (l’administration est rangée en quatre groupes : Gestion, Catalogue, Salariés, Site) et, sur téléphone, s’ouvrent via le bouton « Menu » sous forme de tuiles.
- Icônes sur le menu et sur les boutons d’action.
- **Logo** : Administration → Contenu du site → « Modifier les coordonnées et le logo » (JPEG ou PNG, 2 Mo maximum). Il s’affiche dans l’en-tête et sur l’écran de connexion.
- **Mode sombre** : bouton lune/soleil dans l’en-tête ; le choix est mémorisé dans le navigateur (par défaut, celui de l’appareil).

## Glisser-déposer, catalogues (CSV, Excel, PDF) et affichage mobile

- **Glisser-déposer** : tous les envois de fichiers (justificatifs de droits, pièces jointes des remboursements, logos et photos, catalogues) se font en déposant le fichier sur la zone prévue, ou en touchant la zone pour parcourir. Sur la page « Mes droits », chaque justificatif a sa zone de dépôt (jusqu’à 4 fichiers PDF, JPEG ou PNG).
- **Import de catalogue** (Administration → Articles → « Importer un catalogue ») : déposez un fichier **CSV** ou **Excel (.xlsx, première feuille)** ; un aperçu indique ce qui sera ajouté ou mis à jour avant validation. Le format ancien `.xls` n’est pas lu : l’enregistrer en `.xlsx` ou CSV. Un **PDF** déposé au même endroit est rattaché au prestataire choisi.
- **Catalogue PDF d’un prestataire** : « Catalogue PDF » sur la carte du prestataire (administrateur) ; les salariés le consultent dans le site (« Consulter le catalogue PDF ») sans quitter la page. Stockage côté serveur dans la table `catalogs`, 5 Mo maximum.
- **Affichage adapté** : grilles fluides, tableaux transformés en fiches sur téléphone (aucun défilement horizontal), fenêtres en panneau plein écran en bas, champs à 16 px (pas de zoom automatique sur iPhone), zones tactiles de 44 px, marges de sécurité des écrans à encoche. Vérifié de 320 à 1440 px de large.

## Pas de budget boutique

Les tarifs de la boutique sont déjà préférentiels : **aucun budget ni plafond d’achat** n’est appliqué aux commandes. La page d’accueil affiche les économies réalisées (différence prix public / prix CSE). Les remboursements ont leurs propres plafonds, par type de dépense (Sorties, ASC), sans lien avec la boutique. La page « Droits » sert à valider la situation et les justificatifs (utilisés pour les chèques-vacances) ; l’option « dossier obligatoire » reste disponible.

## Assistant du CSE (chat)

Une bulle « Assistant » est disponible pour les salariés sur toutes les pages. Elle répond **immédiatement**, avec les données réelles du site, aux questions sur les horaires de permanence et coordonnées (page « Contenu »), les chèques-vacances (barème et offre du salarié), les remboursements (taux, plafonds, reste disponible), les droits et justificatifs demandés, la boutique, les prestataires/catalogues et l’agenda. Les réponses sont des règles par mots-clés : aucun service externe n’est appelé.

Pour toute autre question, « Contacter un membre du CSE » envoie un message (5 en attente au maximum par salarié) : les administrateurs le voient dans **Salariés › Messages** (compteur des nouveaux), répondent ou le marquent traité, et la réponse s’affiche chez le salarié dans « Mes messages » de l’assistant (pastille sur la bulle).


## Bon de commande et facture

À la validation d’une commande par le CSE, le salarié obtient dans « Mes commandes » un **bon de commande PDF** (aperçu, impression, téléchargement). L’administrateur enregistre le paiement (« Marquer payée » dans Gestion des commandes) : une **facture PDF « PAYÉE »** est alors disponible. Les PDF sont générés dans le navigateur ; l’API `PATCH /api/orders/<id>` accepte `{"paid": true|false}` (administrateur, commande validée ou au-delà) et `paid` figure dans les commandes renvoyées.

## Article en rupture dans une commande

Quand un article passe en rupture, indisponible ou est retiré de la boutique, les salariés ayant une commande en attente ou validée contenant cet article sont prévenus (bandeau sur l’accueil et dans « Mes commandes », article marqué « Indisponible »). Ils peuvent retirer l’article (`PATCH /api/orders/<id>` avec `{"dropUnavailable": true}` ; la commande est annulée s’il ne reste rien) ou annuler la commande. Une commande déjà payée ne se modifie qu’auprès du CSE. L’administrateur voit le nombre de commandes concernées au changement de stock et le repère dans la liste des commandes.

## Justificatifs et recherche (administrateur)

La boutique n’exige **aucun justificatif** : seuls les remboursements (sorties, ASC) et les chèques-vacances s’appuient sur le dossier de droits. Dans l’espace administrateur, des champs de recherche par **n° de commande/demande ou nom** sont disponibles sur Commandes, Remboursements, Droits, Salariés et Chèques-vacances.

## Calcul des ASC (par personne du foyer)

Les ASC (activités sportives et culturelles) se calculent **par personne du foyer** : **50 %** du montant payé, dans la limite de **200 € par personne et par an**, pour **4 personnes du même foyer au maximum** (soit 800 € par an pour le foyer). Le salarié indique le nombre de personnes concernées dans sa demande ; le montant payé est réparti à parts égales. L’administrateur règle le taux, le plafond par personne et le nombre de personnes maximum dans « Gestion des remboursements ». Les sorties gardent leur règle (par demande et par an). Les bases existantes sont migrées une seule fois (`asc_foyer_v1`), ensuite les réglages de l’administrateur sont conservés.

## Connexions simultanées

Le serveur gère un grand nombre de connexions en parallèle (threads, SQLite en mode WAL, verrou d’écriture unique, file d’attente de 256 connexions). Essai de charge : 120 salariés connectés en même temps passent 360 commandes et 360 messages pendant que l’administrateur valide et enregistre des paiements, sans erreur et sans numéro de commande en double.

## Mettre à jour le site sans perdre les utilisateurs

Tous les comptes, commandes, remboursements et justificatifs sont dans **un seul fichier** : `data/cse.sqlite3` (dossier `data/`). Le zip de mise à jour **ne contient jamais ce dossier**.

1. Arrêtez le serveur et **copiez `data/cse.sqlite3`** par précaution.
2. Décompressez le zip **par-dessus** le dossier existant (fusionner / remplacer les fichiers) : ne supprimez pas l’ancien dossier et ne remplacez pas `data/`.
3. Relancez : les nouvelles colonnes sont ajoutées automatiquement à la base, sans perte de données.

Pour être à l’abri de toute erreur de manipulation, placez la base **hors du dossier du site** : définissez `CSE_DB=/chemin/stable/cse.sqlite3` (ou, avec Docker, montez un volume `-v cse-data:/data`). Les identifiants administrateur initiaux (`CSE_ADMIN_EMAIL` / `CSE_ADMIN_PASSWORD`) ne servent qu’à la première création.

## Montant d'un remboursement

Le salarié ne saisit **aucun montant** : il indique la référence de son justificatif et/ou le joint. L’administrateur relève le **montant payé** sur le justificatif dans « Traiter » ; si le « montant accordé » est laissé vide, le taux et les plafonds de la règle (ASC par personne du foyer comprises) sont appliqués automatiquement.

## Annulation d'un remboursement

Le salarié peut annuler une demande **en attente** ou **acceptée mais pas encore remboursée** (le montant accordé est retiré et son plafond annuel rétabli). L’administrateur peut annuler à tout moment une demande acceptée ou remboursée (bouton « Annuler » dans la liste, avec un message facultatif au salarié). Une demande déjà remboursée ne s’annule que par l’administrateur.

## Commande payée = remise au salarié

Quand l’administrateur marque une commande « Payée », elle passe automatiquement à « Remise » et devient **définitive** : ni changement de statut, ni annulation, ni retrait du paiement (serveur : réponse 409 ; liste des commandes : statut verrouillé).

## Messagerie (conversations salarié ↔ CSE)

Chaque message envoyé depuis l'assistant ou depuis « Messagerie » ouvre une conversation. Salarié et administrateur échangent autant de messages que nécessaire (bulles, heure, mention « Lu »). Une réponse de l'admin passe la conversation à « Traité », une relance du salarié la remet « À répondre ». Badges de messages non lus dans le menu, rafraîchissement automatique toutes les 5 s sur la page, réponses rapides côté admin, recherche par nom/sujet. Les anciens messages sont migrés automatiquement.
API : `GET /api/messages`, `POST /api/messages/<id>/reply`, `POST /api/messages/<id>/read`.
