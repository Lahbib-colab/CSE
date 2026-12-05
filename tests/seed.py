"""Jeu de données utilisé UNIQUEMENT par les tests (comptes et mots de passe d'exemple)."""
from datetime import date

from server import cents, hash_pw, new_id, now_iso


def seed_demo(conn):
    users = {}
    for email, nom, mat, role, pw, plafond in [
        ("admin@cse.test", "Administrateur CSE", None, "admin", "Admin2026!", 0),
        ("camille.laurent@cse.test", "Camille Laurent", "EMP001", "salarie", "Camille2026!", 300),
        ("mehdi.benali@cse.test", "Mehdi Benali", "EMP002", "salarie", "Mehdi2026!", 300),
    ]:
        uid = new_id()
        users[email] = uid
        conn.execute("INSERT INTO users(id,email,nom,mat,role,plafond_c,actif,pw_hash,created) VALUES (?,?,?,?,?,?,?,?,?)",
                     (uid, email, nom, mat, role, cents(plafond), 1, hash_pw(pw), now_iso()))
    partners = [
        ("p_jdb", "Jeff de Bruges", "Gastronomie", "Chocolatier belge : ballotins, coffrets et truffes pour les fêtes de fin d’année.",
         "Prix CSE sur les coffrets de fin d’année", "Commande groupée. Retrait au local du CSE après validation."),
        ("p_ugc", "UGC", "Billetterie", "Places de cinéma en e-billet, utilisables dans les cinémas du réseau.",
         "Places de cinéma à tarif réduit", "E-billets envoyés par e-mail après validation de la commande."),
        ("p_parc", "Parc Astérix", "Loisirs", "Billets d’entrée à la journée pour le parc, en famille ou entre collègues.",
         "Billet journée à tarif CSE", "Billets datés à utiliser avant la fin de saison."),
        ("p_deca", "Décathlon", "Sport et bien-être", "Avantage direct en magasin : présentez votre carte salarié au moment de payer.",
         "Remise sur présentation de la carte salarié", "Sans commande. Modalités précisées par le CSE."),
    ]
    for i, (pid, nom, cat, d, av, co) in enumerate(partners, 1):
        conn.execute("INSERT INTO partners VALUES (?,?,?,?,?,?,?,?,?)", (pid, nom, cat, d, av, co, "", 1, i))
    items = [
        ("i_ballotin", "p_jdb", "Ballotin Chocolats de Noël Artisans (500g)", 34, 22),
        ("i_coffret", "p_jdb", "Coffret Truffes & Orangettes Fin d’Année (350g)", 26, 16),
        ("i_ugc1", "p_ugc", "Place de cinéma UGC (e-billet)", 13, 8),
        ("i_ugc5", "p_ugc", "Lot de 5 places UGC (e-billets)", 65, 38),
        ("i_parc", "p_parc", "Billet journée Parc Astérix (adulte)", 58, 42),
    ]
    for i, (iid, pid, nom, pup, pu) in enumerate(items, 1):
        conn.execute("INSERT INTO items VALUES (?,?,?,?,?,?,?,?)", (iid, pid, nom, cents(pup), cents(pu), "ok", 1, i))
    year = date.today().year
    orders = [
        ("CSE-%d-104" % year, "mehdi.benali@cse.test", [("i_ballotin", 2)]),
        ("CSE-%d-098" % year, "camille.laurent@cse.test", [("i_ballotin", 3), ("i_coffret", 1)]),
    ]
    names = {p[0]: p[1] for p in partners}
    for ref, email, lines in orders:
        oid = new_id()
        conn.execute("INSERT INTO orders(id,ref,user_id,statut,created,year) VALUES (?,?,?,?,?,?)", (oid, ref, users[email], "validated", None, year))
        for iid, q in lines:
            it = next(x for x in items if x[0] == iid)
            conn.execute(
                "INSERT INTO order_lines(order_id,item_id,partner_id,partner,nom,qte,pu_c,pup_c) VALUES (?,?,?,?,?,?,?,?)",
                (oid, iid, it[1], names[it[1]], it[2], q, cents(it[4]), cents(it[3])))
    news = [
        ("Commandes groupées de fin d’année ouvertes", "2026-11-18", "Commandez vos chocolats et coffrets dans la boutique. Le retrait se fait au local du CSE une fois la commande validée."),
        ("Nouveau partenaire : billetterie UGC", "2026-11-10", "Les places de cinéma UGC sont disponibles au tarif CSE dans la boutique, à l’unité ou par lot de cinq."),
        ("Des tarifs déjà préférentiels", "2026-09-01", "Les articles de la boutique sont proposés au tarif CSE, sans plafond d’achat. Vos économies sont affichées sur la page d’accueil."),
    ]
    for i, (t, d, x) in enumerate(news, 1):
        conn.execute("INSERT INTO news VALUES (?,?,?,?,?)", (new_id(), t, d, x, i))
    events = [
        ("Date limite des commandes de Noël", "2026-12-12", "Boutique en ligne", "Dernier jour pour commander les chocolats et coffrets de fin d’année."),
        ("Remise des commandes de Noël", "2026-12-16", "Local du CSE", "Retrait des commandes prêtes, de 12h à 14h."),
        ("Permanence billetterie", "2027-01-14", "Local du CSE", "Remise des e-billets et des questions sur vos subventions."),
    ]
    for i, (t, d, l, x) in enumerate(events, 1):
        conn.execute("INSERT INTO events VALUES (?,?,?,?,?,?)", (new_id(), t, d, l, x, i))
    docs = [
        ("Règlement des prestations du CSE", "Conditions d’accès, tarifs préférentiels et modalités de commande."),
        ("Compte rendu de la dernière réunion", "Décisions et budgets votés."),
        ("Formulaire de demande de subvention", "À remettre au secrétariat du CSE."),
    ]
    for i, (t, d) in enumerate(docs, 1):
        conn.execute("INSERT INTO docs VALUES (?,?,?,?,?)", (new_id(), t, d, "", i))
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('site_nom','CSE · Espace salariés')")
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('site_adresse','Local du CSE, bâtiment A, rez-de-chaussée')")
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('site_permanence','Mardi et jeudi, de 12h à 14h')")
