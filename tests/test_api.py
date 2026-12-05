"""Tests de l'API : lancent un vrai serveur sur un port libre avec une base temporaire.
    python3 -m unittest discover -s tests -v
"""
import datetime
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
_tmp = tempfile.TemporaryDirectory()
os.environ["CSE_DB"] = str(Path(_tmp.name) / "test.sqlite3")
import server  # noqa: E402

server.DB_PATH = Path(os.environ["CSE_DB"])


class Client:
    def __init__(self, port):
        self.port, self.cookie = port, None

    def call(self, method, path, body=None, headers=None, raw=False):
        h = {"X-CSE": "1", "Content-Type": "application/json"}
        h.update(headers or {})
        h = {k: v for k, v in h.items() if v is not None}
        if self.cookie:
            h["Cookie"] = self.cookie
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, body=None if body is None else json.dumps(body), headers=h)
        r = c.getresponse()
        data = r.read()
        sc = r.getheader("Set-Cookie")
        if sc and sc.startswith("cse_session="):
            val = sc.split(";")[0]
            self.cookie = None if val == "cse_session=" else val
        c.close()
        if raw:
            return r.status, data, r
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data

    def login(self, email, pw):
        return self.call("POST", "/api/login", {"email": email, "password": pw})


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()
        from seed import seed_demo
        with server.tx(server.connect()) as conn:
            seed_demo(conn)
        cls.srv = server.make_server("127.0.0.1", 0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def admin(self):
        c = Client(self.port)
        self.assertEqual(c.login("admin@cse.test", "Admin2026!")[0], 200)
        return c

    def sal(self, who="camille.laurent@cse.test", pw="Camille2026!"):
        c = Client(self.port)
        self.assertEqual(c.login(who, pw)[0], 200)
        return c

    # --- installation ---
    def test_setup_only_when_empty(self):
        self.assertFalse(Client(self.port).call("GET", "/api/config")[1]["setup"])
        st, r = Client(self.port).call("POST", "/api/setup", {"email": "x@y.fr", "nom": "X", "mustChange": False, "pw": "Motdepasse1"})
        self.assertEqual(st, 409)

    def test_setup_flow_on_empty_db(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        old = server.DB_PATH
        server.DB_PATH = Path(d.name) / "vide.sqlite3"
        try:
            server.init_db()
            srv = server.make_server("127.0.0.1", 0)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            c = Client(srv.server_address[1])
            self.assertTrue(c.call("GET", "/api/config")[1]["setup"])
            self.assertEqual(c.call("POST", "/api/setup", {"email": "x@y.fr", "nom": "X", "mustChange": False, "pw": "court"})[0], 400)
            self.assertEqual(c.call("POST", "/api/setup", {"email": "pasmail", "nom": "X", "mustChange": False, "pw": "Motdepasse1"})[0], 400)
            self.assertEqual(c.call("POST", "/api/setup", {"email": "Chef@Cse.fr", "nom": "Chef", "mustChange": False, "pw": "Motdepasse1"})[0], 200)
            self.assertFalse(c.call("GET", "/api/config")[1]["setup"])
            self.assertEqual(c.call("POST", "/api/setup", {"email": "a@b.fr", "nom": "A", "mustChange": False, "pw": "Motdepasse1"})[0], 409)
            self.assertEqual(c.login("chef@cse.fr", "Motdepasse1")[0], 200)
            db = c.call("GET", "/api/bootstrap")[1]["db"]
            self.assertEqual((len(db["users"]), len(db["partners"]), len(db["orders"])), (1, 0, 0))
            srv.shutdown()
        finally:
            server.DB_PATH = old
            d.cleanup()

    # --- authentification ---
    def test_static_and_headers(self):
        c = Client(self.port)
        st, body, r = c.call("GET", "/", raw=True)
        self.assertEqual(st, 200)
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        self.assertEqual(c.call("GET", "/server.py", raw=True)[0], 404)
        self.assertEqual(c.call("GET", "/data/cse.sqlite3", raw=True)[0], 404)

    def test_requires_session(self):
        c = Client(self.port)
        self.assertEqual(c.call("GET", "/api/bootstrap")[0], 401)
        self.assertEqual(c.call("POST", "/api/orders", {"lines": []})[0], 401)

    def test_csrf_header_required(self):
        c = Client(self.port)
        st, _ = c.call("POST", "/api/login", {"email": "a@b.c", "password": "x"}, headers={"X-CSE": None})
        self.assertEqual(st, 403)
        st, _ = c.call("POST", "/api/login", {"email": "a@b.c", "password": "x"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403)

    def test_wrong_password_generic(self):
        c = Client(self.port)
        a = c.login("camille.laurent@cse.test", "mauvais")
        b = c.login("inconnu@cse.test", "mauvais")
        self.assertEqual(a[0], 401)
        self.assertEqual(a[1], b[1])

    def test_lockout(self):
        c = Client(self.port)
        for _ in range(5):
            self.assertEqual(c.login("verrou@cse.test", "x")[0], 401)
        self.assertEqual(c.login("verrou@cse.test", "x")[0], 429)

    def test_logout_invalidates_session(self):
        c = self.sal("mehdi.benali@cse.test", "Mehdi2026!")
        old = c.cookie
        self.assertEqual(c.call("POST", "/api/logout", {})[0], 200)
        c.cookie = old
        self.assertEqual(c.call("GET", "/api/bootstrap")[0], 401)

    def test_password_change(self):
        a = self.admin()
        st, r = a.call("POST", "/api/users", {"email": "pw@cse.test", "nom": "Test Pw", "mat": "EMP900", "role": "salarie", "plafond": 100, "mustChange": False, "pw": "Initial123"})
        self.assertEqual(st, 200, r)
        c = Client(self.port)
        self.assertEqual(c.login("pw@cse.test", "Initial123")[0], 200)
        self.assertEqual(c.call("POST", "/api/me/password", {"current": "faux", "new": "Nouveau1234"})[0], 403)
        self.assertEqual(c.call("POST", "/api/me/password", {"current": "Initial123", "new": "court"})[0], 400)
        self.assertEqual(c.call("POST", "/api/me/password", {"current": "Initial123", "new": "Nouveau1234"})[0], 200)
        self.assertEqual(Client(self.port).login("pw@cse.test", "Initial123")[0], 401)
        self.assertEqual(Client(self.port).login("pw@cse.test", "Nouveau1234")[0], 200)

    # --- isolation des rôles ---
    def test_employee_sees_only_own_data(self):
        c = self.sal()
        st, d = c.call("GET", "/api/bootstrap")
        self.assertEqual(st, 200)
        db = d["db"]
        self.assertEqual(len(db["users"]), 1)
        self.assertTrue(all(o["userId"] == d["me"] for o in db["orders"]))
        self.assertEqual(db["logins"], [])
        self.assertNotIn("hash", json.dumps(db))

    def test_employee_cannot_use_admin_endpoints(self):
        c = self.sal()
        for m, p, b in [("POST", "/api/partners", {}), ("PUT", "/api/site", {}), ("POST", "/api/users", {}),
                        ("POST", "/api/import", {"rows": []}), ("PUT", "/api/rules/sport", {}),
                        ("POST", "/api/content/news", {})]:
            self.assertEqual(c.call(m, p, b)[0], 403, p)

    def test_employee_cannot_touch_others_orders(self):
        a = self.admin()
        orders = a.call("GET", "/api/bootstrap")[1]["db"]["orders"]
        mehdi = [u for u in a.call("GET", "/api/bootstrap")[1]["db"]["users"] if u["email"].startswith("mehdi")][0]
        theirs = [o for o in orders if o["userId"] == mehdi["id"]][0]
        c = self.sal()
        self.assertEqual(c.call("PATCH", "/api/orders/" + theirs["id"], {"statut": "cancelled"})[0], 404)

    def test_order_payment_flow(self):
        a = self.admin()
        c = self.sal()
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})
        self.assertEqual(st, 200, r)
        oid = r["id"]
        # le salarié ne peut pas déclarer un paiement
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"paid": True})[0], 403)
        # pas de paiement avant validation
        self.assertEqual(a.call("PATCH", "/api/orders/" + oid, {"paid": True})[0], 409)
        self.assertEqual(a.call("PATCH", "/api/orders/" + oid, {"statut": "validated"})[0], 200)
        self.assertEqual(a.call("PATCH", "/api/orders/" + oid, {"paid": True})[0], 200)
        mine = [o for o in c.call("GET", "/api/bootstrap")[1]["db"]["orders"] if o["id"] == oid][0]
        # payée = remise au salarié
        self.assertEqual(mine["statut"], "delivered")
        self.assertTrue(mine["paid"])
        # commande payée : définitive, ni changement de statut, ni annulation, ni retrait du paiement
        for body in ({"statut": "ready"}, {"statut": "cancelled"}, {"paid": False}):
            self.assertEqual(a.call("PATCH", "/api/orders/" + oid, body)[0], 409, body)
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "cancelled"})[0], 409)
        self.assertEqual(a.call("PATCH", "/api/orders/" + oid, {})[0], 400)

    def test_order_unavailable_item(self):
        a = self.admin()
        c = self.sal()
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}, {"itemId": "i_ugc5", "qte": 1}]})
        self.assertEqual(st, 200, r)
        oid = r["id"]
        # rien à retirer tant que tout est disponible
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"dropUnavailable": True})[0], 409)
        a.call("PATCH", "/api/orders/" + oid, {"statut": "validated"})
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc5", "qte": 1}]})
        oid2 = r["id"]
        a.call("PATCH", "/api/orders/" + oid2, {"statut": "validated"})
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "cancelled"})[0], 403)
        self.assertEqual(a.call("PUT", "/api/items/i_ugc1", {"stock": "rupture"})[0], 200)
        # le salarié peut retirer l'article en rupture d'une commande validée
        st, r = c.call("PATCH", "/api/orders/" + oid, {"dropUnavailable": True})
        self.assertEqual((st, r.get("cancelled")), (200, False), r)
        mine = [o for o in c.call("GET", "/api/bootstrap")[1]["db"]["orders"] if o["id"] == oid][0]
        self.assertEqual(len(mine["lines"]), 1)
        # commande payée : modification refusée
        a.call("PATCH", "/api/orders/" + oid, {"paid": True})
        a.call("PUT", "/api/items/i_ugc5", {"stock": "indispo"})
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"dropUnavailable": True})[0], 409)
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "cancelled"})[0], 409)
        # une commande validée (non payée) dont l'unique article devient indisponible : elle est annulée
        st, r = c.call("PATCH", "/api/orders/" + oid2, {"dropUnavailable": True})
        self.assertEqual((st, r.get("cancelled")), (200, True), r)
        a.call("PUT", "/api/items/i_ugc1", {"stock": "ok"})
        a.call("PUT", "/api/items/i_ugc5", {"stock": "ok"})

    def test_concurrent_orders(self):
        import threading
        a = self.admin()
        for i in range(10):
            a.call("POST", "/api/users", {"email": "cc%d@cse.test" % i, "nom": "Cc %d" % i, "mat": "EMP%d" % (3000 + i), "role": "salarie", "plafond": 0, "mustChange": False, "pw": "Concur12345"})
        out, errs = [], []

        def work(i):
            try:
                c = self.sal("cc%d@cse.test" % i, "Concur12345")
                for _ in range(3):
                    st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})
                    (out if st == 200 else errs).append(r.get("ref") if st == 200 else (st, r))
            except Exception as e:  # pragma: no cover
                errs.append(repr(e))
        ts = [threading.Thread(target=work, args=(i,)) for i in range(10)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertEqual(len(out), 30)
        self.assertEqual(len(set(out)), 30)  # aucun numéro de commande en double

    def test_admin_cannot_order(self):
        a = self.admin()
        self.assertEqual(a.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})[0], 403)

    # --- commandes ---
    def test_order_budget_and_stock(self):
        a = self.admin()
        st, r = a.call("POST", "/api/users", {"email": "budget@cse.test", "nom": "Budget Test", "mat": "EMP901", "role": "salarie", "plafond": 20, "mustChange": False, "pw": "Budget1234"})
        self.assertEqual(st, 200, r)
        c = self.sal("budget@cse.test", "Budget1234")
        # tarifs déjà préférentiels : aucun plafond d'achat (ancien budget 20 € ignoré)
        for q in (2, 1, 5):
            st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ballotin", "qte": q}]})
            self.assertEqual(st, 200, r)
        oid = c.call("GET", "/api/bootstrap")[1]["db"]["orders"][0]["id"]
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "cancelled"})[0], 200)
        # le salarié ne peut pas valider lui-même
        oid = c.call("GET", "/api/bootstrap")[1]["db"]["orders"][-1]["id"]
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "validated"})[0], 403)

    def test_prices_come_from_server(self):
        a = self.admin()
        a.call("POST", "/api/users", {"email": "prix@cse.test", "nom": "Prix Test", "mat": "EMP902", "role": "salarie", "plafond": 300, "mustChange": False, "pw": "Prix123456"})
        c = self.sal("prix@cse.test", "Prix123456")
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1, "pu": 0.01, "pup": 0.01}]})
        self.assertEqual(st, 200)
        o = c.call("GET", "/api/bootstrap")[1]["db"]["orders"][0]
        self.assertEqual(o["lines"][0]["pu"], 8.0)

    def test_quantity_validation(self):
        c = self.sal()
        for q in (0, -1, 21, 1.5, "2", True):
            self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": q}]})[0], 400, q)
        self.assertEqual(c.call("POST", "/api/orders", {"lines": []})[0], 400)
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": "inconnu", "qte": 1}]})[0], 409)

    def test_stock_blocks_order(self):
        a = self.admin()
        st, r = a.call("POST", "/api/partners", {"nom": "Stock Test", "cat": "Services", "desc": "x"})
        pid = r["id"]
        st, r = a.call("POST", "/api/items", {"partnerId": pid, "nom": "Rupture", "pup": 10, "pu": 5, "stock": "rupture"})
        iid = r["id"]
        c = self.sal("mehdi.benali@cse.test", "Mehdi2026!")
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": iid, "qte": 1}]})
        self.assertEqual(st, 409)
        self.assertIn("rupture", r["error"].lower())
        a.call("PUT", "/api/items/" + iid, {"stock": "ok"})
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": iid, "qte": 1}]})[0], 200)
        a.call("PUT", "/api/items/" + iid, {"actif": False})
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": iid, "qte": 1}]})[0], 409)
        # prestataire masqué : articles invisibles pour les salariés
        a.call("PUT", "/api/items/" + iid, {"actif": True})
        a.call("PUT", "/api/partners/" + pid, {"actif": False})
        db = c.call("GET", "/api/bootstrap")[1]["db"]
        self.assertFalse(any(i["id"] == iid for i in db["items"]))
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": iid, "qte": 1}]})[0], 409)

    def test_item_price_rule(self):
        a = self.admin()
        self.assertEqual(a.call("POST", "/api/items", {"partnerId": "p_ugc", "nom": "X", "pup": 5, "pu": 6})[0], 400)
        self.assertEqual(a.call("POST", "/api/items", {"partnerId": "p_ugc", "nom": "X", "pup": -5, "pu": 1})[0], 400)
        self.assertEqual(a.call("POST", "/api/items", {"partnerId": "nope", "nom": "X", "pup": 5, "pu": 1})[0], 400)

    # --- remboursements ---
    def test_refund_cap_enforced(self):
        a = self.admin()
        a.call("POST", "/api/users", {"email": "rmb@cse.test", "nom": "Rmb Test", "mat": "EMP903", "role": "salarie", "plafond": 300, "mustChange": False, "pw": "Rmb1234567"})
        c = self.sal("rmb@cse.test", "Rmb1234567")
        base = {"type": "sport", "date": "2026-01-10", "justif": "F-1"}
        # ASC : 50 % par personne du foyer (4 au plus), plafond 200 € par personne et par an
        for bad in (0, 5, "2", True):
            self.assertEqual(c.call("POST", "/api/refunds", {**base, "titre": "X", "montant": 100, "personnes": bad})[0], 400, bad)
        st, r = c.call("POST", "/api/refunds", {**base, "titre": "Natation", "montant": 500, "personnes": 1})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["estimation"], 200.0)  # 50 % de 500 = 250, plafonné à 200 pour 1 personne
        rid = r["id"]
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid, {"statut": "approved", "accorde": 200.01})[0], 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid, {"statut": "approved", "accorde": 200})[0], 200)
        # 2 personnes : 50 % de 1000 = 500, plafonné à 2 x 200 = 400
        st, r = c.call("POST", "/api/refunds", {**base, "titre": "Tennis", "montant": 1000, "personnes": 2})
        self.assertEqual(r["estimation"], 400.0)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "approved", "accorde": 400.01})[0], 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "paid", "accorde": 400})[0], 200)
        # foyer de 4 : plafond annuel 800 €, 600 déjà accordés -> reste 200
        st, r = c.call("POST", "/api/refunds", {**base, "titre": "Judo", "montant": 1000, "personnes": 4})
        self.assertEqual(r["estimation"], 200.0)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "approved", "accorde": 200})[0], 200)
        # plafond annuel du foyer atteint
        st, r = c.call("POST", "/api/refunds", {**base, "titre": "Danse", "montant": 100, "personnes": 4})
        self.assertEqual(r["estimation"], 0)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "approved", "accorde": 1})[0], 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "refused", "reponse": "Plafond atteint"})[0], 200)
        # les sorties restent par demande (40 €) et par an (150 €), sans notion de personnes
        st, r = c.call("POST", "/api/refunds", {"type": "sortie", "titre": "Cinéma", "date": "2026-01-10", "montant": 400, "justif": "F-9", "personnes": 3})
        self.assertEqual(r["estimation"], 40.0)
        rules = a.call("GET", "/api/bootstrap")[1]["db"]["refundRules"]
        self.assertEqual((rules["sport"]["parPersonne"], rules["sport"]["maxPers"], rules["sport"]["annuel"]), (True, 4, 200.0))
        self.assertFalse(rules["sortie"]["parPersonne"])

    def test_refund_amount_set_by_admin(self):
        a = self.admin()
        c = self.sal()
        # le salarié n'indique pas le montant : il sera établi par le CSE d'après le justificatif
        st, r = c.call("POST", "/api/refunds", {"type": "sortie", "titre": "Musée", "date": "2026-01-10", "justif": "J-1"})
        self.assertEqual(st, 200, r)
        self.assertIsNone(r["estimation"])
        rid = r["id"]
        # impossible d'accorder sans montant payé
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid, {"statut": "approved"})[0], 400)
        # l'administrateur saisit le montant : l'accordé est calculé (50 % de 60 = 30, plafond 40)
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid, {"statut": "approved", "montant": 60})[0], 200)
        mine = [x for x in c.call("GET", "/api/bootstrap")[1]["db"]["refunds"] if x["id"] == rid][0]
        self.assertEqual((mine["montant"], mine["accorde"]), (60.0, 30.0))
        # montant élevé : plafonné automatiquement
        st, r = c.call("POST", "/api/refunds", {"type": "sortie", "titre": "Parc", "date": "2026-01-11", "justif": "J-2"})
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "approved", "montant": 400})[0], 200)
        mine = [x for x in c.call("GET", "/api/bootstrap")[1]["db"]["refunds"] if x["id"] == r["id"]][0]
        self.assertEqual(mine["accorde"], 40.0)

    def test_refund_cancellation(self):
        a = self.admin()
        c = self.sal()
        mk = lambda t, j: c.call("POST", "/api/refunds", {"type": "sortie", "titre": t, "date": "2026-01-10", "justif": j})[1]["id"]
        # annulation d'une demande en attente
        r1 = mk("A", "J-A")
        self.assertEqual(c.call("POST", "/api/refunds/%s/cancel" % r1, {})[0], 200)
        # annulation par le salarié d'une demande acceptée : le plafond est rétabli
        r2 = mk("B", "J-B")
        a.call("PUT", "/api/refunds/" + r2, {"statut": "approved", "montant": 60})
        self.assertEqual(c.call("POST", "/api/refunds/%s/cancel" % r2, {})[0], 200)
        mine = {x["id"]: x for x in c.call("GET", "/api/bootstrap")[1]["db"]["refunds"]}
        self.assertEqual((mine[r2]["statut"], mine[r2]["accorde"]), ("cancelled", 0))
        # une demande remboursée ne s'annule plus côté salarié, mais l'administrateur le peut
        r3 = mk("C", "J-C")
        a.call("PUT", "/api/refunds/" + r3, {"statut": "paid", "montant": 60})
        self.assertEqual(c.call("POST", "/api/refunds/%s/cancel" % r3, {})[0], 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r3, {"statut": "cancelled", "reponse": "Erreur de saisie"})[0], 200)
        mine = {x["id"]: x for x in c.call("GET", "/api/bootstrap")[1]["db"]["refunds"]}
        self.assertEqual((mine[r3]["statut"], mine[r3]["accorde"], mine[r3]["reponse"]), ("cancelled", 0, "Erreur de saisie"))
        # déjà annulée : plus d'annulation
        self.assertEqual(c.call("POST", "/api/refunds/%s/cancel" % r3, {})[0], 409)

    def test_refund_validation(self):
        c = self.sal()
        base = {"type": "sortie", "titre": "Cinéma", "date": "2026-01-10", "montant": 20, "justif": "T-1"}
        for k, v in [("date", "2999-01-01"), ("montant", 0), ("montant", -5), ("type", "autre"), ("date", "hier")]:
            b = dict(base)
            b[k] = v
            self.assertEqual(c.call("POST", "/api/refunds", b)[0], 400 if k != "type" else 400, k)
        self.assertEqual(c.call("PUT", "/api/refunds/abc", {"statut": "approved", "accorde": 1})[0], 403)

    def test_must_change_flow_and_reset(self):
        a = self.admin()
        st, r = a.call("POST", "/api/users", {"email": "mc@cse.test", "nom": "Mc", "mat": "EMP950", "role": "salarie", "plafond": 50, "pw": "Provisoire1"})
        self.assertEqual(st, 200, r)
        uid = r["id"]
        c = self.sal("mc@cse.test", "Provisoire1")
        st, d = c.call("GET", "/api/bootstrap")
        self.assertEqual(st, 200)
        self.assertTrue(d["db"]["users"][0]["mustChange"])
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})[0], 403)
        self.assertEqual(c.call("POST", "/api/refunds", {})[0], 403)
        self.assertEqual(c.call("POST", "/api/me/password", {"current": "Provisoire1", "new": "Definitif123"})[0], 200)
        self.assertFalse(c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]["mustChange"])
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})[0], 200)
        # réinitialisation par l'administrateur
        st, r = a.call("POST", "/api/users/" + uid + "/reset", {})
        self.assertEqual(st, 200)
        temp = r["temp"]
        self.assertEqual(len(temp), 10)
        self.assertEqual(c.call("GET", "/api/bootstrap")[0], 401)  # anciennes sessions fermées
        self.assertEqual(Client(self.port).login("mc@cse.test", "Definitif123")[0], 401)
        c2 = self.sal("mc@cse.test", temp)
        self.assertTrue(c2.call("GET", "/api/bootstrap")[1]["db"]["users"][0]["mustChange"])
        # un salarié ne peut pas réinitialiser, l'admin non plus son propre compte
        self.assertEqual(self.sal().call("POST", "/api/users/" + uid + "/reset", {})[0], 403)
        me = [u for u in a.call("GET", "/api/bootstrap")[1]["db"]["users"] if u["email"] == "admin@cse.test"][0]
        self.assertEqual(a.call("POST", "/api/users/" + me["id"] + "/reset", {})[0], 409)

    def test_attachments(self):
        a = self.admin()
        a.call("POST", "/api/users", {"email": "pj@cse.test", "nom": "Pj", "mat": "EMP951", "role": "salarie", "plafond": 50, "mustChange": False, "pw": "Piece12345"})
        c = self.sal("pj@cse.test", "Piece12345")
        st, r = c.call("POST", "/api/refunds", {"type": "sortie", "titre": "Cinéma", "date": "2026-01-10", "montant": 20})
        self.assertEqual(st, 200, r)
        rid = r["id"]
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"
        st, r = self._up(c, rid, pdf, "ma%20facture.pdf")
        self.assertEqual(st, 200, r)
        fid = r["id"]
        # contenu vérifié : un exécutable renommé en .pdf est refusé
        self.assertEqual(self._up(c, rid, b"MZ\x90\x00evil", "x.pdf")[0], 400)
        self.assertEqual(self._up(c, rid, b"<script>alert(1)</script>", "x.png")[0], 400)
        self.assertEqual(self._up(c, rid, b"", "x.pdf")[0], 400)
        # trop gros
        st, _ = self._up(c, rid, b"%PDF-" + b"0" * (5 * 1024 * 1024), "gros.pdf")
        self.assertEqual(st, 413)
        # visible dans le bootstrap, lisible par le propriétaire et l'admin, pas par un autre salarié
        f = c.call("GET", "/api/bootstrap")[1]["db"]["refunds"][0]["files"][0]
        self.assertEqual((f["name"], f["mime"]), ("ma facture.pdf", "application/pdf"))
        st, body, resp = c.call("GET", "/api/files/" + fid, raw=True)
        self.assertEqual((st, body), (200, pdf))
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(a.call("GET", "/api/files/" + fid, raw=True)[0], 200)
        self.assertEqual(self.sal().call("GET", "/api/files/" + fid, raw=True)[0], 404)
        self.assertEqual(Client(self.port).call("GET", "/api/files/" + fid, raw=True)[0], 401)
        self.assertEqual(a.call("GET", "/api/bootstrap")[1]["db"]["refunds"][-1]["files"][0]["id"], fid)
        # limite du nombre de pièces
        for i in range(4):
            self.assertEqual(self._up(c, rid, pdf, "p%d.pdf" % i)[0], 200)
        self.assertEqual(self._up(c, rid, pdf, "de-trop.pdf")[0], 409)
        # suppression par le propriétaire tant que la demande est en attente
        self.assertEqual(self.sal().call("DELETE", "/api/files/" + fid)[0], 404)
        self.assertEqual(c.call("DELETE", "/api/files/" + fid)[0], 200)
        # traitée : plus de modification
        a.call("PUT", "/api/refunds/" + rid, {"statut": "refused", "reponse": "non"})
        self.assertEqual(self._up(c, rid, pdf, "tard.pdf")[0], 409)

    def _up(self, cl, rid, data, name):
        h = {"X-CSE": "1", "Content-Type": "application/octet-stream", "X-Filename": name, "Cookie": cl.cookie}
        conn = http.client.HTTPConnection("127.0.0.1", cl.port, timeout=15)
        try:
            conn.request("POST", "/api/refunds/%s/files" % rid, body=data, headers=h)
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_refund_cancel_only_own_pending(self):
        a = self.admin()
        c = self.sal("mehdi.benali@cse.test", "Mehdi2026!")
        st, r = c.call("POST", "/api/refunds", {"type": "sortie", "titre": "Parc", "date": "2026-01-10", "montant": 30, "justif": "C-1"})
        rid = r["id"]
        other = self.sal()
        self.assertEqual(other.call("POST", "/api/refunds/" + rid + "/cancel", {})[0], 404)
        self.assertEqual(c.call("POST", "/api/refunds/" + rid + "/cancel", {})[0], 200)
        self.assertEqual(c.call("POST", "/api/refunds/" + rid + "/cancel", {})[0], 409)

    def test_rule_update(self):
        a = self.admin()
        self.assertEqual(a.call("PUT", "/api/rules/sortie", {"taux": 120, "plafond": 0, "annuel": 0, "actif": True})[0], 400)
        self.assertEqual(a.call("PUT", "/api/rules/sortie", {"taux": 60, "plafond": 0, "annuel": 0, "actif": True})[0], 200)
        self.assertEqual(a.call("PUT", "/api/rules/inconnue", {"taux": 10, "plafond": 0, "annuel": 0})[0], 404)
        a.call("PUT", "/api/rules/sortie", {"taux": 50, "plafond": 40, "annuel": 150, "actif": True})

    # --- comptes ---
    def test_last_admin_protected(self):
        a = self.admin()
        users = a.call("GET", "/api/bootstrap")[1]["db"]["users"]
        me = [u for u in users if u["email"] == "admin@cse.test"][0]
        self.assertEqual(a.call("DELETE", "/api/users/" + me["id"])[0], 409)
        st, r = a.call("PUT", "/api/users/" + me["id"], {"email": me["email"], "nom": me["nom"], "mat": "EMP1", "role": "salarie", "plafond": 0, "actif": True})
        self.assertEqual(st, 409)
        st, r = a.call("PUT", "/api/users/" + me["id"], {"email": me["email"], "nom": me["nom"], "mat": "", "role": "admin", "plafond": 0, "actif": False})
        self.assertEqual(st, 409)

    def test_user_validation_and_unique_email(self):
        a = self.admin()
        ok = {"email": "uniq@cse.test", "nom": "Uniq", "mat": "EMP904", "role": "salarie", "plafond": 50, "mustChange": False, "pw": "Uniq123456"}
        self.assertEqual(a.call("POST", "/api/users", ok)[0], 200)
        self.assertEqual(a.call("POST", "/api/users", ok)[0], 409)
        for k, v in [("pw", "court"), ("email", "pasunemail"), ("mat", ""), ("plafond", -1), ("role", "root")]:
            b = dict(ok, email="n%s@cse.test" % k)
            b[k] = v
            self.assertEqual(a.call("POST", "/api/users", b)[0], 400, k)

    def test_delete_user_with_orders_refused_and_disable_kills_session(self):
        a = self.admin()
        users = a.call("GET", "/api/bootstrap")[1]["db"]["users"]
        cam = [u for u in users if u["email"].startswith("camille")][0]
        self.assertEqual(a.call("DELETE", "/api/users/" + cam["id"])[0], 409)
        a.call("POST", "/api/users", {"email": "off@cse.test", "nom": "Off", "mat": "EMP905", "role": "salarie", "plafond": 10, "mustChange": False, "pw": "Off1234567"})
        c = self.sal("off@cse.test", "Off1234567")
        uid = [u for u in a.call("GET", "/api/bootstrap")[1]["db"]["users"] if u["email"] == "off@cse.test"][0]["id"]
        self.assertEqual(a.call("PUT", "/api/users/" + uid, {"email": "off@cse.test", "nom": "Off", "mat": "EMP905", "role": "salarie", "plafond": 10, "actif": False})[0], 200)
        self.assertEqual(c.call("GET", "/api/bootstrap")[0], 401)
        self.assertEqual(Client(self.port).login("off@cse.test", "Off1234567")[0], 401)

    # --- contenu, import, export ---
    def test_content_crud_and_link_rule(self):
        a = self.admin()
        self.assertEqual(a.call("POST", "/api/content/docs", {"titre": "D", "url": "http://x.fr"})[0], 400)
        self.assertEqual(a.call("POST", "/api/content/docs", {"titre": "D", "url": "javascript:alert(1)"})[0], 400)
        st, r = a.call("POST", "/api/content/docs", {"titre": "Règlement", "desc": "d", "url": "https://exemple.fr/r.pdf"})
        self.assertEqual(st, 200)
        self.assertEqual(a.call("PUT", "/api/content/docs/" + r["id"], {"titre": "Règlement 2", "desc": "", "url": ""})[0], 200)
        self.assertEqual(a.call("DELETE", "/api/content/docs/" + r["id"])[0], 200)
        self.assertEqual(a.call("POST", "/api/content/news", {"titre": "T", "date": "pas-une-date", "texte": "x"})[0], 400)
        self.assertEqual(a.call("POST", "/api/content/inconnu", {"titre": "T"})[0], 404)

    def test_import(self):
        a = self.admin()
        rows = [
            {"partner": "Nouveau Resto", "cat": "Gastronomie", "nom": "Menu duo", "pup": 40, "pu": 28, "stock": "ok"},
            {"partner": "UGC", "nom": "Place de cinéma UGC (e-billet)", "pup": 13, "pu": 7, "stock": "rupture"},
            {"partner": "UGC", "nom": "Mauvais prix", "pup": 5, "pu": 9},
            {"nom": "Sans prestataire", "pup": 1, "pu": 1},
        ]
        st, r = a.call("POST", "/api/import", {"rows": rows})
        self.assertEqual(st, 200, r)
        self.assertEqual((r["newPartners"], r["newItems"], r["updItems"], r["skipped"]), (1, 1, 1, 2))
        db = a.call("GET", "/api/bootstrap")[1]["db"]
        ugc = [i for i in db["items"] if i["nom"].startswith("Place de cinéma UGC")][0]
        self.assertEqual((ugc["pu"], ugc["stock"]), (7.0, "rupture"))
        a.call("PUT", "/api/items/" + ugc["id"], {"pu": 8, "stock": "ok"})

    def test_malformed_requests(self):
        a = self.admin()
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("POST", "/api/partners", body="pas du json", headers={"X-CSE": "1", "Content-Type": "application/json", "Cookie": a.cookie})
        self.assertEqual(c.getresponse().status, 400)
        self.assertEqual(a.call("GET", "/api/inexistant")[0], 404)
        self.assertEqual(a.call("DELETE", "/api/bootstrap")[0], 405)

    def _updroit(self, cl, kind, data, name="doc.pdf"):
        h = {"X-CSE": "1", "Content-Type": "application/octet-stream", "X-Filename": name, "Cookie": cl.cookie}
        conn = http.client.HTTPConnection("127.0.0.1", cl.port, timeout=15)
        try:
            conn.request("POST", "/api/droits/files/" + kind, body=data, headers=h)
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_droits_workflow_and_budget(self):
        a = self.admin()
        a.call("POST", "/api/users", {"email": "dr@cse.test", "nom": "Droits", "mat": "EMP960", "role": "salarie", "plafond": 50, "mustChange": False, "pw": "Droits12345"})
        c = self.sal("dr@cse.test", "Droits12345")
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"
        # classification : cohérence groupe / classe
        for bad in ("C7", "Z1", "", "C", "6C", "A19"):
            self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "seul", "enfants": 0, "classif": bad})[0], 400, bad)
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "inconnue", "enfants": 0, "classif": "C6"})[0], 400)
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "seul", "enfants": -1, "classif": "C6"})[0], 400)
        # pas de justificatif avant déclaration
        self.assertEqual(self._updroit(c, "paie", pdf)[0], 409)
        # marié + 2 enfants, classe 6 : famille + paie requis (pas de domicile)
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 2, "enfantsNes": [datetime.date.today().year - 5, datetime.date.today().year - 9], "classif": "c 6"})[0], 200)
        me = c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]
        self.assertEqual(me["droits"]["classif"], "C6")
        self.assertEqual([x["kind"] for x in me["droits"]["requis"]], ["famille", "paie"])
        self.assertEqual(me["droits"]["etat"], "incomplete")
        self.assertEqual(me["plafond"], 50)  # budget manuel tant que non validé
        self.assertEqual(self._updroit(c, "domicile", pdf)[0], 409)
        self.assertEqual(self._updroit(c, "paie", b"MZevil")[0], 400)
        st, r1 = self._updroit(c, "famille", pdf, "livret.pdf")
        self.assertEqual(st, 200, r1)
        st, r2 = self._updroit(c, "paie", pdf, "paie.pdf")
        self.assertEqual(st, 200)
        me = c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]
        self.assertEqual(me["droits"]["etat"], "pending")
        # lecture : propriétaire et admin, intégrable en iframe du même site
        st, body, resp = c.call("GET", "/api/dfiles/" + r1["id"], raw=True)
        self.assertEqual((st, body), (200, pdf))
        self.assertEqual(resp.getheader("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(len(resp.msg.get_all("X-Frame-Options")), 1)
        self.assertEqual(len(resp.msg.get_all("Content-Security-Policy")), 1)
        self.assertEqual(a.call("GET", "/api/dfiles/" + r1["id"], raw=True)[0], 200)
        self.assertEqual(self.sal().call("GET", "/api/dfiles/" + r1["id"], raw=True)[0], 404)
        self.assertEqual(self.sal().call("PUT", "/api/dfiles/" + r1["id"] + "/review", {"statut": "validated"})[0], 403)
        # refus : motif obligatoire
        self.assertEqual(a.call("PUT", "/api/dfiles/" + r1["id"] + "/review", {"statut": "refused"})[0], 400)
        self.assertEqual(a.call("PUT", "/api/dfiles/" + r1["id"] + "/review", {"statut": "refused", "note": "Illisible"})[0], 200)
        me = c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]
        self.assertEqual(me["droits"]["etat"], "incomplete")
        self.assertEqual(c.call("DELETE", "/api/dfiles/" + r1["id"])[0], 200)
        st, r1 = self._updroit(c, "famille", pdf, "livret2.pdf")
        # validation des deux : budget issu du barème (classe 6 -> 300 + couple 100 + 2 x 75 = 550)
        self.assertEqual(a.call("PUT", "/api/dfiles/" + r1["id"] + "/review", {"statut": "validated"})[0], 200)
        self.assertEqual(a.call("PUT", "/api/dfiles/" + r2["id"] + "/review", {"statut": "validated"})[0], 200)
        me = c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]
        self.assertEqual(me["droits"]["etat"], "validated")
        self.assertEqual(me["droits"]["estimation"]["total"], 550)
        self.assertEqual((me["plafond"], me["plafondManuel"], me["budgetSource"]), (550, 50, "bareme"))
        self.assertEqual(c.call("DELETE", "/api/dfiles/" + r1["id"])[0], 409)  # validé : non supprimable
        # le budget effectif (barème) est celui utilisé pour les commandes : 5 x 12 € = 60 € > 50 € manuel
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ballotin", "qte": 5}]})
        self.assertEqual(st, 200, r)
        # modification de la déclaration : justificatifs validés repassent en attente, budget manuel
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 3, "enfantsNes": [datetime.date.today().year - 3, datetime.date.today().year - 7, datetime.date.today().year - 11], "classif": "C6"})[0], 200)
        me = c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]
        self.assertEqual(me["droits"]["etat"], "pending")
        self.assertEqual(me["plafond"], 50)
        # barème : validation et exigence du dossier
        bar = a.call("GET", "/api/bootstrap")[1]["db"]["bareme"]
        self.assertEqual(a.call("PUT", "/api/bareme", {**bar, "tiers": [{"cmin": 1, "cmax": 8, "base": 1}, {"cmin": 8, "cmax": 18, "base": 1}]})[0], 400)
        self.assertEqual(a.call("PUT", "/api/bareme", {**bar, "requireDossier": True})[0], 200)
        st, r = c.call("POST", "/api/refunds", {"type": "sortie", "titre": "Cinéma", "date": "2026-01-10", "montant": 20})
        self.assertEqual(st, 409, r)
        # la boutique n'exige jamais de justificatifs
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.sal().call("PUT", "/api/bareme", bar)[0], 403)
        self.assertEqual(a.call("PUT", "/api/bareme", {**bar, "requireDossier": False})[0], 200)
        # correction par l'administrateur
        uid = me["id"]
        self.assertEqual(a.call("PUT", "/api/users/%s/droits" % uid, {"situation": "seul", "enfants": 0, "classif": "E10"})[0], 200)
        # salarié : pas d'accès aux justificatifs d'un autre via le bootstrap
        other = self.sal().call("GET", "/api/bootstrap")[1]["db"]
        self.assertEqual(len(other["users"]), 1)

    def test_images_partners_and_items(self):
        a, c = self.admin(), self.sal()
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 64

        def up(cl, kind, oid, data, name="logo.png"):
            h = {"X-CSE": "1", "Content-Type": "application/octet-stream", "X-Filename": name, "Cookie": cl.cookie}
            conn = http.client.HTTPConnection("127.0.0.1", cl.port, timeout=15)
            try:
                conn.request("POST", "/api/images/%s/%s" % (kind, oid), body=data, headers=h)
                r = conn.getresponse()
                return r.status, json.loads(r.read())
            finally:
                conn.close()
        pid = a.call("POST", "/api/partners", {"nom": "Logo Test", "cat": "Services", "desc": "d"})[1]["id"]
        iid = a.call("POST", "/api/items", {"partnerId": pid, "nom": "Art", "pup": 10, "pu": 5, "stock": "ok", "actif": True})[1]["id"]
        self.assertEqual(up(c, "partners", pid, png)[0], 403)  # salarié interdit
        self.assertEqual(up(a, "partners", pid, b"%PDF-1.4 x")[0], 400)  # PDF refusé
        self.assertEqual(up(a, "partners", pid, b"MZevil")[0], 400)
        self.assertEqual(up(a, "partners", pid, b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024 + 1))[0], 413)
        self.assertEqual(up(a, "partners", "inconnu", png)[0], 404)
        st, r = up(a, "partners", pid, png)
        self.assertEqual(st, 200, r)
        first = r["id"]
        st, r = up(a, "partners", pid, png, "autre.png")  # remplacement
        self.assertNotEqual(r["id"], first)
        self.assertEqual(up(a, "items", iid, png)[0], 200)
        db = c.call("GET", "/api/bootstrap")[1]["db"]
        p = [x for x in db["partners"] if x["id"] == pid][0]
        self.assertEqual(p["img"], r["id"])
        self.assertTrue([x for x in db["items"] if x["id"] == iid][0]["img"])
        st, body, resp = c.call("GET", "/api/images/" + r["id"], raw=True)
        self.assertEqual((st, body), (200, png))
        self.assertEqual(resp.getheader("Content-Type"), "image/png")
        self.assertEqual(len(resp.msg.get_all("Cache-Control")), 1)
        self.assertEqual(Client(self.port).call("GET", "/api/images/" + r["id"], raw=True)[0], 401)
        self.assertEqual(c.call("DELETE", "/api/images/partners/" + pid)[0], 403)
        self.assertEqual(a.call("DELETE", "/api/images/partners/" + pid)[0], 200)
        self.assertIsNone([x for x in a.call("GET", "/api/bootstrap")[1]["db"]["partners"] if x["id"] == pid][0]["img"])
        self.assertEqual(a.call("DELETE", "/api/partners/" + pid)[0], 200)
        self.assertEqual(a.call("GET", "/api/images/" + first, raw=True)[0], 404)

    def test_catalogue_pdf(self):
        a, c = self.admin(), self.sal()
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"

        def up(cl, pid, data, name="cat%C3%A9.pdf"):
            h = {"X-CSE": "1", "Content-Type": "application/octet-stream", "X-Filename": name, "Cookie": cl.cookie}
            conn = http.client.HTTPConnection("127.0.0.1", cl.port, timeout=15)
            try:
                conn.request("POST", "/api/catalogs/partner/" + pid, body=data, headers=h)
                r = conn.getresponse()
                return r.status, json.loads(r.read())
            finally:
                conn.close()
        pid = a.call("POST", "/api/partners", {"nom": "Cat Test", "cat": "Services", "desc": "d"})[1]["id"]
        self.assertEqual(up(c, pid, pdf)[0], 403)
        self.assertEqual(up(a, pid, b"a;b\n1;2")[0], 400)
        self.assertEqual(up(a, "inconnu", pdf)[0], 404)
        st, r = up(a, pid, pdf)
        self.assertEqual(st, 200, r)
        p = [x for x in c.call("GET", "/api/bootstrap")[1]["db"]["partners"] if x["id"] == pid][0]
        self.assertEqual(p["catalogue"]["id"], r["id"])
        st, body, resp = c.call("GET", "/api/catalogs/" + r["id"], raw=True)
        self.assertEqual((st, body), (200, pdf))
        self.assertIn("SAMEORIGIN", resp.getheader("X-Frame-Options"))
        self.assertEqual(Client(self.port).call("GET", "/api/catalogs/" + r["id"], raw=True)[0], 401)
        self.assertEqual(c.call("DELETE", "/api/catalogs/partner/" + pid)[0], 403)
        self.assertEqual(a.call("DELETE", "/api/catalogs/partner/" + pid)[0], 200)
        self.assertEqual(a.call("GET", "/api/catalogs/" + r["id"], raw=True)[0], 404)
        st, r2 = up(a, pid, pdf)
        self.assertEqual(a.call("DELETE", "/api/partners/" + pid)[0], 200)
        self.assertEqual(a.call("GET", "/api/catalogs/" + r2["id"], raw=True)[0], 404)

    def test_cheques_vacances(self):
        a = self.admin()
        a.call("POST", "/api/users", {"email": "cv@cse.test", "nom": "Cv", "mat": "EMP970", "role": "salarie", "plafond": 50, "mustChange": False, "pw": "Cheque12345"})
        c = self.sal("cv@cse.test", "Cheque12345")
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"

        def offer(cl):
            return cl.call("GET", "/api/bootstrap")[1]["db"]["cvOffers"][0]
        o = offer(c)
        self.assertEqual((o["choix"], o["total"]), ("proposed", None))  # situation inconnue
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "accept"})[0], 409)
        yr = datetime.date.today().year
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 2, "classif": "C6"})[0], 400)  # années de naissance exigées
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 2, "enfantsNes": [yr - 5], "classif": "C6"})[0], 400)
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 1, "enfantsNes": [yr + 1], "classif": "C6"})[0], 400)
        self.assertEqual(c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 0, "enfantsNes": [yr - 5], "classif": "C6"})[0], 400)
        c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 2, "enfantsNes": [yr - 5, yr - 9], "classif": "C6"})
        # barème 1-6 : 300 € à 90 % ; couple +100 € ; 2 enfants de moins de 16 ans +2 x 50 € -> 500 €, 90 % pris en charge, 50 € à payer
        o = offer(c)
        self.assertEqual((o["total"], o["pct"], o["charge"], o["payer"], o["kids"], o["choix"]), (500.0, 90, 450.0, 50.0, 2, "proposed"), o)
        # un enfant qui atteint 16 ans dans l'année (né en yr-16) ou plus est exclu du supplément ; yr-15 est encore compté
        c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 3, "enfantsNes": [yr - 16, yr - 20, yr - 15], "classif": "C6"})
        o = offer(c)
        self.assertEqual((o["total"], o["kids"], o["enfants"]), (450.0, 1, 3), o)
        c.call("PUT", "/api/me/droits", {"situation": "seul", "enfants": 1, "enfantsNes": [yr - 16], "classif": "C6"})
        self.assertEqual(offer(c)["total"], 300.0)
        # barème : 7-10 -> 270 € / 85 %, 11-18 -> 60 € / 60 %
        c.call("PUT", "/api/me/droits", {"situation": "seul", "enfants": 0, "classif": "D8"})
        o = offer(c)
        self.assertEqual((o["total"], o["pct"], o["payer"]), (270.0, 85, 40.5), o)
        c.call("PUT", "/api/me/droits", {"situation": "seul", "enfants": 0, "classif": "F11"})
        o = offer(c)
        self.assertEqual((o["total"], o["pct"], o["payer"]), (60.0, 60, 24.0), o)
        c.call("PUT", "/api/me/droits", {"situation": "marie", "enfants": 2, "enfantsNes": [yr - 5, yr - 9], "classif": "C6"})
        # aucun lien avec le budget de subvention ni les remboursements
        me = c.call("GET", "/api/bootstrap")[1]["db"]["users"][0]
        self.assertEqual(me["plafond"], 50)
        # sans obligation : on peut décliner, puis changer d'avis
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "decline"})[0], 200)
        self.assertEqual(offer(c)["choix"], "declined")
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "accept"})[0], 200)
        self.assertEqual(offer(c)["choix"], "wanted")
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "reset"})[0], 200)
        self.assertEqual(offer(c)["choix"], "proposed")
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "x"})[0], 400)
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "accept"})[0], 200)
        # vue de l'administrateur : toutes les offres ; le salarié ne voit que la sienne
        adm = [x for x in a.call("GET", "/api/bootstrap")[1]["db"]["cvOffers"] if x["choix"] == "wanted"]
        self.assertEqual(len(adm), 1)
        rid = adm[0]["id"]
        self.assertEqual(len(self.sal().call("GET", "/api/bootstrap")[1]["db"]["cvOffers"]), 1)
        # remise : exige un dossier validé et un administrateur
        self.assertEqual(c.call("PUT", "/api/cv/requests/%s/deliver" % rid, {})[0], 403)
        self.assertEqual(a.call("PUT", "/api/cv/requests/%s/deliver" % rid, {})[0], 409)
        for k in ("famille", "paie"):
            st, r = self._updroit(c, k, pdf)
            a.call("PUT", "/api/dfiles/" + r["id"] + "/review", {"statut": "validated"})
        self.assertEqual(a.call("PUT", "/api/cv/requests/%s/deliver" % rid, {"reponse": "Remis au local"})[0], 200)
        self.assertEqual(offer(c)["choix"], "delivered")
        self.assertEqual(c.call("POST", "/api/cv/choice", {"choix": "decline"})[0], 409)
        # un changement ultérieur du barème ne modifie pas ce qui a été remis
        cv = a.call("GET", "/api/bootstrap")[1]["db"]["cv"]
        self.assertEqual(c.call("PUT", "/api/cv", cv)[0], 403)
        bad = {**cv, "tiers": [{"cmin": 1, "cmax": 8, "base": 1, "pct": 50}, {"cmin": 8, "cmax": 18, "base": 1, "pct": 40}]}
        self.assertEqual(a.call("PUT", "/api/cv", bad)[0], 400)
        self.assertEqual(a.call("PUT", "/api/cv", {**cv, "tiers": [{"cmin": 1, "cmax": 18, "base": 100, "pct": 50}], "coupleEur": 0, "enfantEur": 0})[0], 200)
        self.assertEqual(offer(c)["total"], 500.0)
        # fermeture de l'opération
        self.assertEqual(a.call("PUT", "/api/cv", {**cv, "actif": False})[0], 200)
        a.call("PUT", "/api/cv", cv)

    def test_messages_assistant(self):
        a = self.admin()
        c = self.sal()
        self.assertEqual(c.call("POST", "/api/messages", {"sujet": "", "texte": "x"})[0], 400)
        self.assertEqual(c.call("POST", "/api/messages", {"sujet": "x" * 121, "texte": "x"})[0], 400)
        st, r = c.call("POST", "/api/messages", {"sujet": "Permanence", "texte": "Quand puis-je passer ?"})
        self.assertEqual(st, 200)
        self.assertTrue(r["ref"].startswith("MSG-"))
        mine = c.call("GET", "/api/bootstrap")[1]["db"]["messages"]
        self.assertEqual([(m["sujet"], m["statut"]) for m in mine], [("Permanence", "new")])
        # un autre salarié ne voit pas ce message ; l'administrateur voit tout
        other = self.sal("mehdi.benali@cse.test", "Mehdi2026!")
        self.assertEqual(other.call("GET", "/api/bootstrap")[1]["db"]["messages"], [])
        self.assertEqual(len(a.call("GET", "/api/bootstrap")[1]["db"]["messages"]), 1)
        # seul l'administrateur répond
        self.assertEqual(c.call("PUT", "/api/messages/" + r["id"], {"reponse": "ok", "statut": "done"})[0], 403)
        self.assertEqual(a.call("PUT", "/api/messages/" + r["id"], {"reponse": "Mardi et jeudi, 12h-14h", "statut": "done"})[0], 200)
        m = c.call("GET", "/api/bootstrap")[1]["db"]["messages"][0]
        self.assertEqual((m["statut"], m["reponse"]), ("done", "Mardi et jeudi, 12h-14h"))
        self.assertEqual(a.call("PUT", "/api/messages/" + r["id"], {"reponse": "Mardi et jeudi, 12h-14h", "statut": "new"})[0], 200)
        self.assertEqual(a.call("PUT", "/api/messages/" + r["id"], {"statut": "x"})[0], 400)
        self.assertEqual(a.call("PUT", "/api/messages/ffffffffffff", {"reponse": "x"})[0], 404)
        # l'administrateur n'écrit pas à l'assistant ; au plus 5 messages en attente par salarié
        self.assertEqual(a.call("POST", "/api/messages", {"sujet": "a", "texte": "b"})[0], 403)
        for i in range(4):
            self.assertEqual(other.call("POST", "/api/messages", {"sujet": "s%d" % i, "texte": "t"})[0], 200)
        self.assertEqual(other.call("POST", "/api/messages", {"sujet": "s4", "texte": "t"})[0], 200)
        self.assertEqual(other.call("POST", "/api/messages", {"sujet": "s5", "texte": "t"})[0], 409)

    def test_messages_conversation(self):
        a, c = self.admin(), self.sal()
        other = self.sal("mehdi.benali@cse.test", "Mehdi2026!")
        st, r = c.call("POST", "/api/messages", {"sujet": "Chèques", "texte": "Bonjour"})
        self.assertEqual(st, 200)
        mid = r["id"]
        # un autre salarié ne peut ni lire, ni écrire, ni marquer lu
        self.assertEqual(other.call("POST", "/api/messages/%s/reply" % mid, {"texte": "x"})[0], 404)
        self.assertEqual(other.call("POST", "/api/messages/%s/read" % mid)[0], 404)
        self.assertNotIn(mid, [x["id"] for x in other.call("GET", "/api/messages")[1]])
        self.assertEqual(c.call("POST", "/api/messages/%s/reply" % mid, {"texte": "  "})[0], 400)
        # l'admin répond : conversation traitée, message non lu côté salarié
        self.assertEqual(a.call("POST", "/api/messages/%s/reply" % mid, {"texte": "Bonjour, dites-moi tout"})[0], 200)
        find = lambda cl: next(x for x in cl.call("GET", "/api/messages")[1] if x["id"] == mid)
        m = find(c)
        self.assertEqual([(x["role"], x["lu"]) for x in m["fil"]], [("salarie", False), ("admin", False)])
        self.assertEqual(m["statut"], "done")
        self.assertEqual(c.call("POST", "/api/messages/%s/read" % mid)[0], 200)
        m = find(c)
        self.assertEqual([(x["role"], x["lu"]) for x in m["fil"]], [("salarie", False), ("admin", True)])
        # le salarié relance : la conversation repasse « à traiter »
        self.assertEqual(c.call("POST", "/api/messages/%s/reply" % mid, {"texte": "Merci, voici ma question"})[0], 200)
        m = find(a)
        self.assertEqual((m["statut"], len(m["fil"])), ("new", 3))
        self.assertEqual(a.call("POST", "/api/messages/%s/read" % mid)[0], 200)
        m = next(x for x in c.call("GET", "/api/bootstrap")[1]["db"]["messages"] if x["id"] == mid)
        self.assertEqual([x["lu"] for x in m["fil"] if x["role"] == "salarie"], [True, True])
        self.assertEqual(a.call("POST", "/api/messages/ffffffffffff/reply", {"texte": "x"})[0], 404)

    def test_site_logo(self):
        a, c = self.admin(), self.sal()
        png = b"\x89PNG\r\n\x1a\n" + b"1" * 64

        def up(cl, data):
            h = {"X-CSE": "1", "Content-Type": "application/octet-stream", "X-Filename": "logo.png", "Cookie": cl.cookie}
            conn = http.client.HTTPConnection("127.0.0.1", cl.port, timeout=15)
            try:
                conn.request("POST", "/api/images/site/logo", body=data, headers=h)
                r = conn.getresponse()
                return r.status, json.loads(r.read())
            finally:
                conn.close()
        self.assertIsNone(Client(self.port).call("GET", "/api/config")[1].get("logo"))
        self.assertEqual(up(c, png)[0], 403)
        self.assertEqual(up(a, b"GIF89a")[0], 400)
        st, r = up(a, png)
        self.assertEqual(st, 200, r)
        lid = r["id"]
        self.assertEqual(c.call("GET", "/api/bootstrap")[1]["db"]["site"]["logo"], lid)
        self.assertEqual(Client(self.port).call("GET", "/api/config")[1]["logo"], lid)  # visible avant connexion
        st, body, resp = Client(self.port).call("GET", "/api/logo/" + lid, raw=True)
        self.assertEqual((st, body), (200, png))
        self.assertEqual(a.call("DELETE", "/api/images/partners/inconnu")[0], 200)
        self.assertEqual(c.call("DELETE", "/api/images/site/logo")[0], 403)
        self.assertEqual(a.call("DELETE", "/api/images/site/logo")[0], 200)
        self.assertIsNone(c.call("GET", "/api/bootstrap")[1]["db"]["site"]["logo"])

    def test_sql_injection_is_inert(self):
        a = self.admin()
        st, r = a.call("POST", "/api/partners", {"nom": "x'); DROP TABLE users;--", "cat": "Services", "desc": "d"})
        self.assertEqual(st, 200)
        self.assertEqual(a.call("GET", "/api/bootstrap")[0], 200)
        self.assertEqual(Client(self.port).login("admin@cse.test", "' OR 1=1 --")[0], 401)


if __name__ == "__main__":
    unittest.main()
