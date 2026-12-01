"""Tests de l'API : lancent un vrai serveur sur un port libre avec une base temporaire.
    python3 -m unittest discover -s tests -v
"""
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
        st, r = Client(self.port).call("POST", "/api/setup", {"email": "x@y.fr", "nom": "X", "pw": "Motdepasse1"})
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
            self.assertEqual(c.call("POST", "/api/setup", {"email": "x@y.fr", "nom": "X", "pw": "court"})[0], 400)
            self.assertEqual(c.call("POST", "/api/setup", {"email": "pasmail", "nom": "X", "pw": "Motdepasse1"})[0], 400)
            self.assertEqual(c.call("POST", "/api/setup", {"email": "Chef@Cse.fr", "nom": "Chef", "pw": "Motdepasse1"})[0], 200)
            self.assertFalse(c.call("GET", "/api/config")[1]["setup"])
            self.assertEqual(c.call("POST", "/api/setup", {"email": "a@b.fr", "nom": "A", "pw": "Motdepasse1"})[0], 409)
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
        st, r = a.call("POST", "/api/users", {"email": "pw@cse.test", "nom": "Test Pw", "mat": "EMP900", "role": "salarie", "plafond": 100, "pw": "Initial123"})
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
                        ("GET", "/api/export/orders.csv", None), ("POST", "/api/content/news", {})]:
            self.assertEqual(c.call(m, p, b)[0], 403, p)

    def test_employee_cannot_touch_others_orders(self):
        a = self.admin()
        orders = a.call("GET", "/api/bootstrap")[1]["db"]["orders"]
        mehdi = [u for u in a.call("GET", "/api/bootstrap")[1]["db"]["users"] if u["email"].startswith("mehdi")][0]
        theirs = [o for o in orders if o["userId"] == mehdi["id"]][0]
        c = self.sal()
        self.assertEqual(c.call("PATCH", "/api/orders/" + theirs["id"], {"statut": "cancelled"})[0], 404)

    def test_admin_cannot_order(self):
        a = self.admin()
        self.assertEqual(a.call("POST", "/api/orders", {"lines": [{"itemId": "i_ugc1", "qte": 1}]})[0], 403)

    # --- commandes ---
    def test_order_budget_and_stock(self):
        a = self.admin()
        st, r = a.call("POST", "/api/users", {"email": "budget@cse.test", "nom": "Budget Test", "mat": "EMP901", "role": "salarie", "plafond": 20, "pw": "Budget1234"})
        self.assertEqual(st, 200, r)
        c = self.sal("budget@cse.test", "Budget1234")
        # 1 ballotin = 12 € de subvention ; 2 = 24 € > 20 €
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ballotin", "qte": 2}]})
        self.assertEqual(st, 409, r)
        self.assertIn("Budget", r["error"])
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ballotin", "qte": 1}]})
        self.assertEqual(st, 200, r)
        st, r = c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ballotin", "qte": 1}]})
        self.assertEqual(st, 409)  # 12 + 12 > 20
        # annulation libère le budget
        oid = c.call("GET", "/api/bootstrap")[1]["db"]["orders"][0]["id"]
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "cancelled"})[0], 200)
        self.assertEqual(c.call("POST", "/api/orders", {"lines": [{"itemId": "i_ballotin", "qte": 1}]})[0], 200)
        # le salarié ne peut pas valider lui-même
        oid = c.call("GET", "/api/bootstrap")[1]["db"]["orders"][-1]["id"]
        self.assertEqual(c.call("PATCH", "/api/orders/" + oid, {"statut": "validated"})[0], 403)

    def test_prices_come_from_server(self):
        a = self.admin()
        a.call("POST", "/api/users", {"email": "prix@cse.test", "nom": "Prix Test", "mat": "EMP902", "role": "salarie", "plafond": 300, "pw": "Prix123456"})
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
        a.call("POST", "/api/users", {"email": "rmb@cse.test", "nom": "Rmb Test", "mat": "EMP903", "role": "salarie", "plafond": 300, "pw": "Rmb1234567"})
        c = self.sal("rmb@cse.test", "Rmb1234567")
        st, r = c.call("POST", "/api/refunds", {"type": "sport", "titre": "Natation", "date": "2026-01-10", "montant": 400, "justif": "F-1"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["estimation"], 100.0)  # 50 % de 400 = 200, plafonné à 100
        rid = r["id"]
        st, r = a.call("PUT", "/api/refunds/" + rid, {"statut": "approved", "accorde": 150})
        self.assertEqual(st, 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid, {"statut": "approved", "accorde": 100})[0], 200)
        # annuel 200 : 100 déjà accordés, une deuxième demande ne peut dépasser 100
        st, r = c.call("POST", "/api/refunds", {"type": "sport", "titre": "Tennis", "date": "2026-02-10", "montant": 300, "justif": "F-2"})
        rid2 = r["id"]
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid2, {"statut": "approved", "accorde": 100.01})[0], 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + rid2, {"statut": "paid", "accorde": 100})[0], 200)
        # plafond annuel atteint
        st, r = c.call("POST", "/api/refunds", {"type": "sport", "titre": "Judo", "date": "2026-03-10", "montant": 100, "justif": "F-3"})
        self.assertEqual(r["estimation"], 0)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "approved", "accorde": 1})[0], 409)
        self.assertEqual(a.call("PUT", "/api/refunds/" + r["id"], {"statut": "refused", "reponse": "Plafond atteint"})[0], 200)

    def test_refund_validation(self):
        c = self.sal()
        base = {"type": "sortie", "titre": "Cinéma", "date": "2026-01-10", "montant": 20, "justif": "T-1"}
        for k, v in [("date", "2999-01-01"), ("montant", 0), ("montant", -5), ("type", "autre"), ("justif", ""), ("date", "hier")]:
            b = dict(base)
            b[k] = v
            self.assertEqual(c.call("POST", "/api/refunds", b)[0], 400 if k != "type" else 400, k)
        self.assertEqual(c.call("PUT", "/api/refunds/abc", {"statut": "approved", "accorde": 1})[0], 403)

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
        ok = {"email": "uniq@cse.test", "nom": "Uniq", "mat": "EMP904", "role": "salarie", "plafond": 50, "pw": "Uniq123456"}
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
        a.call("POST", "/api/users", {"email": "off@cse.test", "nom": "Off", "mat": "EMP905", "role": "salarie", "plafond": 10, "pw": "Off1234567"})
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

    def test_export_csv(self):
        a = self.admin()
        st, body, r = a.call("GET", "/api/export/orders.csv", raw=True)
        self.assertEqual(st, 200)
        self.assertIn("text/csv", r.getheader("Content-Type"))
        txt = body.decode("utf-8")
        self.assertTrue(txt.startswith("﻿\"Nom du Salarie\""))
        self.assertIn("Jeff de Bruges", txt)

    def test_malformed_requests(self):
        a = self.admin()
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("POST", "/api/partners", body="pas du json", headers={"X-CSE": "1", "Content-Type": "application/json", "Cookie": a.cookie})
        self.assertEqual(c.getresponse().status, 400)
        self.assertEqual(a.call("GET", "/api/inexistant")[0], 404)
        self.assertEqual(a.call("DELETE", "/api/bootstrap")[0], 405)

    def test_sql_injection_is_inert(self):
        a = self.admin()
        st, r = a.call("POST", "/api/partners", {"nom": "x'); DROP TABLE users;--", "cat": "Services", "desc": "d"})
        self.assertEqual(st, 200)
        self.assertEqual(a.call("GET", "/api/bootstrap")[0], 200)
        self.assertEqual(Client(self.port).login("admin@cse.test", "' OR 1=1 --")[0], 401)


if __name__ == "__main__":
    unittest.main()
