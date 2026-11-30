#!/usr/bin/env python3
"""Serveur du site CSE : API JSON, authentification, base SQLite et fichiers statiques.

Bibliothèque standard uniquement (Python 3.9 ou plus récent). Aucune installation requise.

Démarrage rapide :
    python3 server.py --demo                      # données et comptes de démonstration
    CSE_ADMIN_EMAIL=... CSE_ADMIN_PASSWORD=... python3 server.py   # première installation
"""
import argparse
import csv
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DB_PATH = Path(os.environ.get("CSE_DB", str(BASE / "data" / "cse.sqlite3")))
SECURE_COOKIES = os.environ.get("CSE_SECURE_COOKIES") == "1"
SESSION_HOURS = int(os.environ.get("CSE_SESSION_HOURS", "12"))
PBKDF2_ITERS = 240_000
MAX_BODY = 1_000_000

CATS = ["Billetterie", "Gastronomie", "Loisirs", "Voyages", "Sport et bien-être", "Culture", "Services"]
ORDER_STATUS = {"pending": "En attente", "validated": "Validée", "ready": "Prête à retirer", "delivered": "Remise", "cancelled": "Annulée"}
STOCK = {"ok": "Disponible", "indispo": "Indisponible", "rupture": "Rupture de stock"}
REFUND_STATUS = {"pending": "En attente", "approved": "Acceptée", "paid": "Remboursée", "refused": "Refusée", "cancelled": "Annulée"}
REFUND_TYPES = ["sortie", "sport"]
SITE_DEFAULT = {
    "nom": "CSE · Espace salariés",
    "email": "cse@entreprise.test",
    "tel": "01 00 00 00 00",
    "adresse": "Local du CSE",
    "permanence": "À définir",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, nom TEXT NOT NULL, mat TEXT,
  role TEXT NOT NULL CHECK (role IN ('admin','salarie')),
  plafond_c INTEGER NOT NULL DEFAULT 0, actif INTEGER NOT NULL DEFAULT 1,
  pw_hash TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, email TEXT NOT NULL, ok INTEGER NOT NULL, ip TEXT);
CREATE INDEX IF NOT EXISTS idx_login_email ON login_log(email, at);
CREATE TABLE IF NOT EXISTS partners (
  id TEXT PRIMARY KEY, nom TEXT NOT NULL, cat TEXT NOT NULL, descr TEXT NOT NULL DEFAULT '',
  avantage TEXT NOT NULL DEFAULT '', conditions TEXT NOT NULL DEFAULT '', contact TEXT NOT NULL DEFAULT '',
  actif INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY, partner_id TEXT NOT NULL REFERENCES partners(id) ON DELETE CASCADE,
  nom TEXT NOT NULL, pup_c INTEGER NOT NULL, pu_c INTEGER NOT NULL,
  stock TEXT NOT NULL DEFAULT 'ok', actif INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id),
  statut TEXT NOT NULL, created TEXT, year INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE TABLE IF NOT EXISTS order_lines (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  item_id TEXT, partner_id TEXT, partner TEXT NOT NULL, nom TEXT NOT NULL,
  qte INTEGER NOT NULL, pu_c INTEGER NOT NULL, pup_c INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS refund_rules (
  type TEXT PRIMARY KEY, label TEXT NOT NULL, taux REAL NOT NULL, plafond_c INTEGER NOT NULL,
  annuel_c INTEGER NOT NULL, actif INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS refunds (
  id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id),
  type TEXT NOT NULL, titre TEXT NOT NULL, date TEXT NOT NULL, montant_c INTEGER NOT NULL,
  justif TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', statut TEXT NOT NULL,
  accorde_c INTEGER NOT NULL DEFAULT 0, reponse TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, processed TEXT);
CREATE INDEX IF NOT EXISTS idx_refunds_user ON refunds(user_id);
CREATE TABLE IF NOT EXISTS news (id TEXT PRIMARY KEY, titre TEXT NOT NULL, date TEXT NOT NULL, texte TEXT NOT NULL, seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, titre TEXT NOT NULL, date TEXT NOT NULL, lieu TEXT NOT NULL, texte TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS docs (id TEXT PRIMARY KEY, titre TEXT NOT NULL, descr TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL);
"""

_write_lock = threading.Lock()


# ----------------------------------------------------------------------------
# Utilitaires
# ----------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_id():
    return uuid.uuid4().hex[:12]


def cents(x):
    return int(round(float(x) * 100))


def euros(c):
    return round(c / 100, 2)


def hash_pw(pw, salt=None, iters=PBKDF2_ITERS):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, iters)
    return "pbkdf2_sha256$%d$%s$%s" % (iters, salt.hex(), h.hex())


def check_pw(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


DUMMY_HASH = hash_pw("dummy-password-for-timing")


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def tx(conn):
    """Transaction d'écriture : verrou d'écriture unique, annulation automatique en cas d'erreur."""
    with _write_lock:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def seq_next(conn, table):
    return conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM %s" % table).fetchone()[0]


# ----------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def v_str(body, key, label, maxlen=200, required=False):
    v = body.get(key, "")
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise ApiError(400, "Champ « %s » invalide." % label)
    v = v.strip()
    if required and not v:
        raise ApiError(400, "Renseignez « %s »." % label)
    if len(v) > maxlen:
        raise ApiError(400, "« %s » est trop long (%d caractères maximum)." % (label, maxlen))
    return v


def v_num(body, key, label, minv=0.0, maxv=1_000_000.0, required=True):
    v = body.get(key)
    if v is None or v == "":
        if required:
            raise ApiError(400, "Renseignez « %s »." % label)
        return None
    if isinstance(v, bool):
        raise ApiError(400, "« %s » doit être un nombre." % label)
    try:
        x = float(str(v).replace(",", "."))
    except ValueError:
        raise ApiError(400, "« %s » doit être un nombre." % label)
    if not math.isfinite(x) or x < minv or x > maxv:
        raise ApiError(400, "« %s » doit être compris entre %s et %s." % (label, minv, maxv))
    return x


def v_bool(body, key, default=True):
    v = body.get(key, default)
    return bool(v)


def v_date(body, key, label, required=True):
    v = v_str(body, key, label, 10, required)
    if not v:
        return ""
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise ApiError(400, "« %s » doit être une date (AAAA-MM-JJ)." % label)
    return v


def v_email(body):
    e = v_str(body, "email", "Adresse e-mail", 120, True).lower()
    if not EMAIL_RE.match(e):
        raise ApiError(400, "Adresse e-mail invalide.")
    return e


def v_link(v, label):
    if v and not v.startswith("https://"):
        raise ApiError(400, "« %s » doit commencer par https://" % label)
    return v


# ----------------------------------------------------------------------------
# Base de données : initialisation et données de démonstration
# ----------------------------------------------------------------------------
def init_db(demo=False):
    conn = connect()
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    with tx(conn):
        if conn.execute("SELECT COUNT(*) FROM refund_rules").fetchone()[0] == 0:
            rules = [("sortie", "Sortie", 50, 4000, 15000, 1), ("sport", "Activité sportive", 50, 10000, 20000, 1)]
            conn.executemany("INSERT INTO refund_rules VALUES (?,?,?,?,?,?)", rules)
        for k, v in SITE_DEFAULT.items():
            conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES (?,?)", ("site_" + k, v))
        has_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0
        if not has_users:
            if demo:
                seed_demo(conn)
            else:
                email = os.environ.get("CSE_ADMIN_EMAIL", "").strip().lower()
                pw = os.environ.get("CSE_ADMIN_PASSWORD", "")
                generated = False
                if not email:
                    email = "admin@cse.local"
                if len(pw) < 8:
                    pw = secrets.token_urlsafe(12)
                    generated = True
                conn.execute(
                    "INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?)",
                    (new_id(), email, "Administrateur CSE", None, "admin", 0, 1, hash_pw(pw), now_iso()),
                )
                print("\n  Compte administrateur créé : %s" % email)
                if generated:
                    print("  Mot de passe généré (à changer après la première connexion) : %s\n" % pw)
    conn.close()


def seed_demo(conn):
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('demo','1')")
    users = {}
    for email, nom, mat, role, pw, plafond in [
        ("admin@cse.test", "Administrateur CSE", None, "admin", "Admin2026!", 0),
        ("camille.laurent@cse.test", "Camille Laurent", "EMP001", "salarie", "Camille2026!", 300),
        ("mehdi.benali@cse.test", "Mehdi Benali", "EMP002", "salarie", "Mehdi2026!", 300),
    ]:
        uid = new_id()
        users[email] = uid
        conn.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?)",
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
        conn.execute("INSERT INTO orders VALUES (?,?,?,?,?,?)", (oid, ref, users[email], "validated", None, year))
        for iid, q in lines:
            it = next(x for x in items if x[0] == iid)
            conn.execute(
                "INSERT INTO order_lines(order_id,item_id,partner_id,partner,nom,qte,pu_c,pup_c) VALUES (?,?,?,?,?,?,?,?)",
                (oid, iid, it[1], names[it[1]], it[2], q, cents(it[4]), cents(it[3])))
    news = [
        ("Commandes groupées de fin d’année ouvertes", "2026-11-18", "Commandez vos chocolats et coffrets dans la boutique. Le retrait se fait au local du CSE une fois la commande validée."),
        ("Nouveau partenaire : billetterie UGC", "2026-11-10", "Les places de cinéma UGC sont disponibles au tarif CSE dans la boutique, à l’unité ou par lot de cinq."),
        ("Votre budget de subvention annuel", "2026-09-01", "Chaque salarié dispose d’un budget de subvention annuel, affiché sur la page d’accueil. Il baisse à chaque commande non annulée."),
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
        ("Règlement des prestations du CSE", "Conditions d’accès, budget de subvention et modalités de commande."),
        ("Compte rendu de la dernière réunion", "Décisions et budgets votés."),
        ("Formulaire de demande de subvention", "À remettre au secrétariat du CSE."),
    ]
    for i, (t, d) in enumerate(docs, 1):
        conn.execute("INSERT INTO docs VALUES (?,?,?,?,?)", (new_id(), t, d, "", i))
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('site_nom','CSE · Espace salariés')")
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('site_adresse','Local du CSE, bâtiment A, rez-de-chaussée')")
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('site_permanence','Mardi et jeudi, de 12h à 14h')")


# ----------------------------------------------------------------------------
# Sérialisation
# ----------------------------------------------------------------------------
def user_out(r, last=None):
    return {"id": r["id"], "email": r["email"], "nom": r["nom"], "mat": r["mat"], "role": r["role"],
            "plafond": euros(r["plafond_c"]), "actif": bool(r["actif"]), "lastLogin": last}


def partner_out(r):
    return {"id": r["id"], "nom": r["nom"], "cat": r["cat"], "desc": r["descr"], "avantage": r["avantage"],
            "conditions": r["conditions"], "contact": r["contact"], "actif": bool(r["actif"])}


def item_out(r):
    return {"id": r["id"], "partnerId": r["partner_id"], "nom": r["nom"], "pup": euros(r["pup_c"]),
            "pu": euros(r["pu_c"]), "stock": r["stock"], "actif": bool(r["actif"])}


def refund_out(r):
    return {"id": r["id"], "ref": r["ref"], "userId": r["user_id"], "type": r["type"], "titre": r["titre"],
            "date": r["date"], "montant": euros(r["montant_c"]), "justif": r["justif"], "note": r["note"],
            "statut": r["statut"], "accorde": euros(r["accorde_c"]), "reponse": r["reponse"], "created": r["created"]}


def orders_out(conn, rows):
    ids = [r["id"] for r in rows]
    lines = {}
    if ids:
        q = "SELECT * FROM order_lines WHERE order_id IN (%s) ORDER BY id" % ",".join("?" * len(ids))
        for l in conn.execute(q, ids):
            lines.setdefault(l["order_id"], []).append({
                "itemId": l["item_id"], "partnerId": l["partner_id"], "partner": l["partner"], "nom": l["nom"],
                "qte": l["qte"], "pu": euros(l["pu_c"]), "pup": euros(l["pup_c"])})
    return [{"id": r["id"], "ref": r["ref"], "userId": r["user_id"], "statut": r["statut"], "date": r["created"],
             "year": r["year"], "lines": lines.get(r["id"], [])} for r in rows]


def site_out(conn):
    out = dict(SITE_DEFAULT)
    for r in conn.execute("SELECT key,value FROM meta WHERE key LIKE 'site_%'"):
        out[r["key"][5:]] = r["value"]
    return out


def rules_out(conn):
    return {r["type"]: {"label": r["label"], "taux": r["taux"], "plafond": euros(r["plafond_c"]),
                        "annuel": euros(r["annuel_c"]), "actif": bool(r["actif"])}
            for r in conn.execute("SELECT * FROM refund_rules")}


def bootstrap(ctx):
    conn, u = ctx.conn, ctx.user
    admin = u["role"] == "admin"
    d = {}
    if admin:
        last = {r["email"]: r["m"] for r in conn.execute("SELECT email, MAX(at) m FROM login_log WHERE ok=1 GROUP BY email")}
        d["users"] = [user_out(r, last.get(r["email"])) for r in conn.execute("SELECT * FROM users ORDER BY created, nom")]
        d["partners"] = [partner_out(r) for r in conn.execute("SELECT * FROM partners ORDER BY seq")]
        d["items"] = [item_out(r) for r in conn.execute("SELECT * FROM items ORDER BY seq")]
        d["orders"] = orders_out(conn, conn.execute("SELECT * FROM orders ORDER BY ref").fetchall())
        d["refunds"] = [refund_out(r) for r in conn.execute("SELECT * FROM refunds ORDER BY created")]
        d["logins"] = [{"id": r["id"], "at": r["at"], "email": r["email"], "ok": bool(r["ok"])}
                       for r in conn.execute("SELECT * FROM login_log ORDER BY id DESC LIMIT 20")]
    else:
        d["users"] = [user_out(u)]
        d["partners"] = [partner_out(r) for r in conn.execute("SELECT * FROM partners WHERE actif=1 ORDER BY seq")]
        d["items"] = [item_out(r) for r in conn.execute(
            "SELECT i.* FROM items i JOIN partners p ON p.id=i.partner_id WHERE i.actif=1 AND p.actif=1 ORDER BY i.seq")]
        d["orders"] = orders_out(conn, conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY ref", (u["id"],)).fetchall())
        d["refunds"] = [refund_out(r) for r in conn.execute("SELECT * FROM refunds WHERE user_id=? ORDER BY created", (u["id"],))]
        d["logins"] = []
    d["news"] = [{"id": r["id"], "titre": r["titre"], "date": r["date"], "texte": r["texte"]} for r in conn.execute("SELECT * FROM news ORDER BY seq")]
    d["events"] = [{"id": r["id"], "titre": r["titre"], "date": r["date"], "lieu": r["lieu"], "texte": r["texte"]} for r in conn.execute("SELECT * FROM events ORDER BY seq")]
    d["docs"] = [{"id": r["id"], "titre": r["titre"], "desc": r["descr"], "url": r["url"]} for r in conn.execute("SELECT * FROM docs ORDER BY seq")]
    d["site"] = site_out(conn)
    d["refundRules"] = rules_out(conn)
    return {"me": u["id"], "db": d}


# ----------------------------------------------------------------------------
# Authentification
# ----------------------------------------------------------------------------
def login(ctx):
    email = v_str(ctx.body, "email", "Adresse e-mail", 120).lower()
    pw = ctx.body.get("password")
    if not email or not isinstance(pw, str) or not pw:
        raise ApiError(400, "Renseignez votre adresse e-mail et votre mot de passe.")
    conn = ctx.conn
    since = (datetime.now(timezone.utc) - timedelta(minutes=10)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    fails_mail = conn.execute("SELECT COUNT(*) FROM login_log WHERE email=? AND ok=0 AND at>=?", (email, since)).fetchone()[0]
    fails_ip = conn.execute("SELECT COUNT(*) FROM login_log WHERE ip=? AND ok=0 AND at>=?", (ctx.ip, since)).fetchone()[0]
    if fails_mail >= 5 or fails_ip >= 30:
        raise ApiError(429, "Trop de tentatives. Réessayez dans quelques minutes.")
    row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = check_pw(pw, row["pw_hash"] if row else DUMMY_HASH) and row is not None
    why = ""
    if ok and not row["actif"]:
        ok, why = False, "Ce compte est désactivé. Contactez le CSE."
    with tx(conn):
        conn.execute("INSERT INTO login_log(at,email,ok,ip) VALUES (?,?,?,?)", (now_iso(), email[:120], 1 if ok else 0, ctx.ip))
        conn.execute("DELETE FROM login_log WHERE id < (SELECT COALESCE(MAX(id),0)-5000 FROM login_log)")
        if ok:
            token = secrets.token_urlsafe(32)
            exp = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            conn.execute("INSERT INTO sessions VALUES (?,?,?,?)", (sha(token), row["id"], now_iso(), exp))
            conn.execute("DELETE FROM sessions WHERE expires < ?", (now_iso(),))
    if not ok:
        raise ApiError(401, why or "Adresse e-mail ou mot de passe incorrect.")
    ctx.set_cookie = token
    return {"ok": True}


def logout(ctx):
    token = ctx.token
    if token:
        with tx(ctx.conn):
            ctx.conn.execute("DELETE FROM sessions WHERE token_hash=?", (sha(token),))
    ctx.clear_cookie = True
    return {"ok": True}


def change_password(ctx):
    cur, new = ctx.body.get("current"), ctx.body.get("new")
    if not isinstance(cur, str) or not isinstance(new, str):
        raise ApiError(400, "Renseignez l’ancien et le nouveau mot de passe.")
    if not check_pw(cur, ctx.user["pw_hash"]):
        raise ApiError(403, "L’ancien mot de passe est incorrect.")
    if len(new) < 8:
        raise ApiError(400, "Le nouveau mot de passe doit contenir au moins 8 caractères.")
    if new == cur:
        raise ApiError(400, "Choisissez un mot de passe différent de l’ancien.")
    with tx(ctx.conn):
        ctx.conn.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_pw(new), ctx.user["id"]))
        ctx.conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash!=?", (ctx.user["id"], sha(ctx.token)))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Commandes
# ----------------------------------------------------------------------------
def used_budget_c(conn, user_id, year):
    return conn.execute(
        "SELECT COALESCE(SUM((l.pup_c-l.pu_c)*l.qte),0) FROM order_lines l JOIN orders o ON o.id=l.order_id "
        "WHERE o.user_id=? AND o.statut!='cancelled' AND o.year=?", (user_id, year)).fetchone()[0]


def next_ref(conn, table, prefix):
    n = 0
    for r in conn.execute("SELECT ref FROM %s" % table):
        m = re.search(r"(\d+)$", r["ref"])
        if m:
            n = max(n, int(m.group(1)))
    return "%s-%d-%03d" % (prefix, date.today().year, n + 1)


def create_order(ctx):
    u = ctx.user
    if u["role"] != "salarie":
        raise ApiError(403, "Seuls les salariés passent commande.")
    lines = ctx.body.get("lines")
    if not isinstance(lines, list) or not lines or len(lines) > 50:
        raise ApiError(400, "Votre panier est vide.")
    merged = {}
    for l in lines:
        if not isinstance(l, dict) or not isinstance(l.get("itemId"), str):
            raise ApiError(400, "Panier invalide.")
        q = l.get("qte")
        if isinstance(q, bool) or not isinstance(q, int) or q < 1 or q > 20:
            raise ApiError(400, "La quantité doit être comprise entre 1 et 20.")
        merged[l["itemId"]] = merged.get(l["itemId"], 0) + q
    year = date.today().year
    with tx(ctx.conn) as conn:
        rows = []
        for iid, q in merged.items():
            it = conn.execute("SELECT i.*, p.nom pnom, p.actif pactif FROM items i JOIN partners p ON p.id=i.partner_id WHERE i.id=?", (iid,)).fetchone()
            if not it or not it["actif"] or not it["pactif"]:
                raise ApiError(409, "Un article de votre panier n’est plus proposé. Mettez à jour votre panier.")
            if it["stock"] != "ok":
                raise ApiError(409, "« %s » est %s." % (it["nom"], STOCK[it["stock"]].lower()))
            if q > 20:
                raise ApiError(400, "La quantité maximale par article est 20.")
            rows.append((it, q))
        sub = sum((it["pup_c"] - it["pu_c"]) * q for it, q in rows)
        left = u["plafond_c"] - used_budget_c(conn, u["id"], year)
        if sub > left:
            raise ApiError(409, "Budget de subvention insuffisant : il vous reste %.2f €, cette commande en demande %.2f €." % (max(left, 0) / 100, sub / 100))
        oid, ref = new_id(), next_ref(conn, "orders", "CSE")
        conn.execute("INSERT INTO orders VALUES (?,?,?,?,?,?)", (oid, ref, u["id"], "pending", now_iso(), year))
        for it, q in rows:
            conn.execute("INSERT INTO order_lines(order_id,item_id,partner_id,partner,nom,qte,pu_c,pup_c) VALUES (?,?,?,?,?,?,?,?)",
                         (oid, it["id"], it["partner_id"], it["pnom"], it["nom"], q, it["pu_c"], it["pup_c"]))
    return {"id": oid, "ref": ref}


def set_order_status(ctx, oid):
    st = ctx.body.get("statut")
    if st not in ORDER_STATUS:
        raise ApiError(400, "Statut inconnu.")
    with tx(ctx.conn) as conn:
        o = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or (ctx.user["role"] != "admin" and o["user_id"] != ctx.user["id"]):
            raise ApiError(404, "Commande introuvable.")
        if ctx.user["role"] != "admin":
            if not (o["statut"] == "pending" and st == "cancelled"):
                raise ApiError(403, "Seule une commande en attente peut être annulée.")
        conn.execute("UPDATE orders SET statut=? WHERE id=?", (st, oid))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Prestataires, articles
# ----------------------------------------------------------------------------
def partner_fields(b, partial=False, cur=None):
    def pick(key, label, maxlen, required=False):
        if partial and key not in b:
            return None
        return v_str(b, key, label, maxlen, required)
    f = {}
    f["nom"] = pick("nom", "Nom du prestataire", 80, True)
    f["cat"] = pick("cat", "Catégorie", 40, True)
    if f["cat"] is not None and f["cat"] not in CATS:
        raise ApiError(400, "Catégorie inconnue.")
    f["descr"] = pick("desc", "Description", 600, True)
    f["avantage"] = pick("avantage", "Avantage CSE", 160)
    f["conditions"] = pick("conditions", "Conditions", 600)
    f["contact"] = pick("contact", "Contact", 160)
    if "actif" in b or not partial:
        f["actif"] = 1 if v_bool(b, "actif", True) else 0
    return {k: v for k, v in f.items() if v is not None}


def create_partner(ctx):
    f = partner_fields(ctx.body)
    pid = new_id()
    with tx(ctx.conn) as conn:
        conn.execute("INSERT INTO partners(id,nom,cat,descr,avantage,conditions,contact,actif,seq) VALUES (?,?,?,?,?,?,?,?,?)",
                     (pid, f["nom"], f["cat"], f["descr"], f.get("avantage", ""), f.get("conditions", ""), f.get("contact", ""), f["actif"], seq_next(conn, "partners")))
    return {"id": pid}


def update_row(conn, table, rid, fields):
    if not fields:
        return
    sets = ", ".join("%s=?" % k for k in fields)
    cur = conn.execute("UPDATE %s SET %s WHERE id=?" % (table, sets), list(fields.values()) + [rid])
    if cur.rowcount == 0:
        raise ApiError(404, "Élément introuvable.")


def update_partner(ctx, pid):
    f = partner_fields(ctx.body, partial=True)
    with tx(ctx.conn) as conn:
        update_row(conn, "partners", pid, f)
    return {"ok": True}


def delete_partner(ctx, pid):
    with tx(ctx.conn) as conn:
        if conn.execute("DELETE FROM partners WHERE id=?", (pid,)).rowcount == 0:
            raise ApiError(404, "Prestataire introuvable.")
    return {"ok": True}


def item_fields(b, partial=False):
    f = {}
    if not partial or "partnerId" in b:
        f["partner_id"] = v_str(b, "partnerId", "Prestataire", 40, True)
    if not partial or "nom" in b:
        f["nom"] = v_str(b, "nom", "Nom de l’article", 160, True)
    if not partial or "pup" in b:
        f["pup_c"] = cents(v_num(b, "pup", "Prix public", 0, 100000))
    if not partial or "pu" in b:
        f["pu_c"] = cents(v_num(b, "pu", "Prix CSE", 0, 100000))
    if not partial or "stock" in b:
        st = v_str(b, "stock", "Disponibilité", 10) or "ok"
        if st not in STOCK:
            raise ApiError(400, "Disponibilité inconnue.")
        f["stock"] = st
    if not partial or "actif" in b:
        f["actif"] = 1 if v_bool(b, "actif", True) else 0
    return f


def create_item(ctx):
    f = item_fields(ctx.body)
    if f["pu_c"] > f["pup_c"]:
        raise ApiError(400, "Le prix CSE doit être inférieur ou égal au prix public.")
    iid = new_id()
    with tx(ctx.conn) as conn:
        if not conn.execute("SELECT 1 FROM partners WHERE id=?", (f["partner_id"],)).fetchone():
            raise ApiError(400, "Prestataire inconnu.")
        conn.execute("INSERT INTO items(id,partner_id,nom,pup_c,pu_c,stock,actif,seq) VALUES (?,?,?,?,?,?,?,?)",
                     (iid, f["partner_id"], f["nom"], f["pup_c"], f["pu_c"], f["stock"], f["actif"], seq_next(conn, "items")))
    return {"id": iid}


def update_item(ctx, iid):
    f = item_fields(ctx.body, partial=True)
    with tx(ctx.conn) as conn:
        cur = conn.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
        if not cur:
            raise ApiError(404, "Article introuvable.")
        pup, pu = f.get("pup_c", cur["pup_c"]), f.get("pu_c", cur["pu_c"])
        if pu > pup:
            raise ApiError(400, "Le prix CSE doit être inférieur ou égal au prix public.")
        if "partner_id" in f and not conn.execute("SELECT 1 FROM partners WHERE id=?", (f["partner_id"],)).fetchone():
            raise ApiError(400, "Prestataire inconnu.")
        update_row(conn, "items", iid, f)
    return {"ok": True}


def delete_item(ctx, iid):
    with tx(ctx.conn) as conn:
        if conn.execute("DELETE FROM items WHERE id=?", (iid,)).rowcount == 0:
            raise ApiError(404, "Article introuvable.")
    return {"ok": True}


def import_rows(ctx):
    rows = ctx.body.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) > 2000:
        raise ApiError(400, "Le fichier doit contenir entre 1 et 2000 lignes.")
    res = {"newPartners": 0, "updPartners": 0, "newItems": 0, "updItems": 0, "unchanged": 0, "skipped": 0}
    with tx(ctx.conn) as conn:
        for r in rows:
            if not isinstance(r, dict):
                res["skipped"] += 1
                continue
            try:
                pname = v_str(r, "partner", "Prestataire", 80, True)
                p = conn.execute("SELECT * FROM partners WHERE lower(nom)=lower(?)", (pname,)).fetchone()
                cat = r.get("cat") if r.get("cat") in CATS else None
                fields = {}
                for src, dst, mx in (("desc", "descr", 600), ("avantage", "avantage", 160), ("conditions", "conditions", 600), ("contact", "contact", 160)):
                    if r.get(src):
                        fields[dst] = v_str(r, src, src, mx)
                if cat:
                    fields["cat"] = cat
                if p:
                    if fields:
                        update_row(conn, "partners", p["id"], fields)
                        res["updPartners"] += 1
                    pid = p["id"]
                else:
                    pid = new_id()
                    conn.execute("INSERT INTO partners(id,nom,cat,descr,avantage,conditions,contact,actif,seq) VALUES (?,?,?,?,?,?,?,?,?)",
                                 (pid, pname, fields.get("cat", "Services"), fields.get("descr", "Prestataire ajouté par import CSV."),
                                  fields.get("avantage", ""), fields.get("conditions", ""), fields.get("contact", ""), 1, seq_next(conn, "partners")))
                    res["newPartners"] += 1
                nom = v_str(r, "nom", "Article", 160)
                if nom:
                    pup = cents(v_num(r, "pup", "Prix public", 0, 100000))
                    pu = cents(v_num(r, "pu", "Prix CSE", 0, 100000))
                    if pu > pup:
                        raise ApiError(400, "prix")
                    stk = r.get("stock") if r.get("stock") in STOCK else None
                    it = conn.execute("SELECT * FROM items WHERE partner_id=? AND lower(nom)=lower(?)", (pid, nom)).fetchone()
                    if it:
                        if it["pup_c"] == pup and it["pu_c"] == pu and (not stk or stk == it["stock"]):
                            res["unchanged"] += 1
                        else:
                            upd = {"pup_c": pup, "pu_c": pu}
                            if stk:
                                upd["stock"] = stk
                            update_row(conn, "items", it["id"], upd)
                            res["updItems"] += 1
                    else:
                        conn.execute("INSERT INTO items(id,partner_id,nom,pup_c,pu_c,stock,actif,seq) VALUES (?,?,?,?,?,?,?,?)",
                                     (new_id(), pid, nom, pup, pu, stk or "ok", 1, seq_next(conn, "items")))
                        res["newItems"] += 1
            except ApiError:
                res["skipped"] += 1
    return res


# ----------------------------------------------------------------------------
# Salariés (comptes)
# ----------------------------------------------------------------------------
def admins_left(conn, excluding=None):
    q = "SELECT COUNT(*) FROM users WHERE role='admin' AND actif=1"
    args = ()
    if excluding:
        q += " AND id!=?"
        args = (excluding,)
    return conn.execute(q, args).fetchone()[0]


def create_user(ctx):
    b = ctx.body
    email = v_email(b)
    nom = v_str(b, "nom", "Nom et prénom", 100, True)
    role = v_str(b, "role", "Rôle", 10, True)
    if role not in ("admin", "salarie"):
        raise ApiError(400, "Rôle inconnu.")
    mat = v_str(b, "mat", "Matricule", 30) or None
    if role == "salarie" and not mat:
        raise ApiError(400, "Renseignez le matricule d’un salarié.")
    plafond = cents(v_num(b, "plafond", "Budget de subvention", 0, 100000))
    pw = b.get("pw")
    if not isinstance(pw, str) or len(pw) < 8:
        raise ApiError(400, "Le mot de passe doit contenir au moins 8 caractères.")
    uid = new_id()
    with tx(ctx.conn) as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise ApiError(409, "Cette adresse e-mail est déjà utilisée.")
        conn.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?)",
                     (uid, email, nom, mat, role, plafond, 1 if v_bool(b, "actif", True) else 0, hash_pw(pw), now_iso()))
    return {"id": uid}


def update_user(ctx, uid):
    b = ctx.body
    email = v_email(b)
    nom = v_str(b, "nom", "Nom et prénom", 100, True)
    role = v_str(b, "role", "Rôle", 10, True)
    if role not in ("admin", "salarie"):
        raise ApiError(400, "Rôle inconnu.")
    mat = v_str(b, "mat", "Matricule", 30) or None
    if role == "salarie" and not mat:
        raise ApiError(400, "Renseignez le matricule d’un salarié.")
    plafond = cents(v_num(b, "plafond", "Budget de subvention", 0, 100000))
    actif = 1 if v_bool(b, "actif", True) else 0
    pw = b.get("pw")
    if pw not in (None, "") and (not isinstance(pw, str) or len(pw) < 8):
        raise ApiError(400, "Le mot de passe doit contenir au moins 8 caractères.")
    with tx(ctx.conn) as conn:
        cur = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not cur:
            raise ApiError(404, "Compte introuvable.")
        if conn.execute("SELECT 1 FROM users WHERE email=? AND id!=?", (email, uid)).fetchone():
            raise ApiError(409, "Cette adresse e-mail est déjà utilisée.")
        loses_admin = cur["role"] == "admin" and cur["actif"] and (role != "admin" or not actif)
        if loses_admin and admins_left(conn, uid) == 0:
            raise ApiError(409, "Il doit rester au moins un administrateur actif.")
        if uid == ctx.user["id"] and (role != "admin" or not actif):
            raise ApiError(409, "Vous ne pouvez pas retirer vos propres droits ni désactiver votre compte.")
        conn.execute("UPDATE users SET email=?, nom=?, mat=?, role=?, plafond_c=?, actif=? WHERE id=?",
                     (email, nom, mat, role, plafond, actif, uid))
        if pw:
            conn.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_pw(pw), uid))
            conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        if not actif:
            conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    return {"ok": True}


def delete_user(ctx, uid):
    with tx(ctx.conn) as conn:
        cur = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not cur:
            raise ApiError(404, "Compte introuvable.")
        if uid == ctx.user["id"]:
            raise ApiError(409, "Vous ne pouvez pas supprimer votre propre compte.")
        if cur["role"] == "admin" and cur["actif"] and admins_left(conn, uid) == 0:
            raise ApiError(409, "Il doit rester au moins un administrateur actif.")
        if conn.execute("SELECT 1 FROM orders WHERE user_id=? UNION SELECT 1 FROM refunds WHERE user_id=?", (uid, uid)).fetchone():
            raise ApiError(409, "Ce salarié a des commandes ou des demandes : désactivez son compte à la place.")
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Contenu du site
# ----------------------------------------------------------------------------
CONTENT = {
    "news": {"table": "news", "fields": [("titre", "Titre", 160, True, "str"), ("date", "Date", 10, True, "date"), ("texte", "Texte", 2000, True, "str")]},
    "events": {"table": "events", "fields": [("titre", "Titre", 160, True, "str"), ("date", "Date", 10, True, "date"), ("lieu", "Lieu", 160, True, "str"), ("texte", "Détails", 1000, False, "str")]},
    "docs": {"table": "docs", "fields": [("titre", "Titre", 160, True, "str"), ("desc", "Description", 600, False, "str"), ("url", "Lien", 300, False, "link")]},
}


def content_fields(kind, b):
    spec = CONTENT.get(kind)
    if not spec:
        raise ApiError(404, "Rubrique inconnue.")
    out = {}
    for key, label, mx, req, typ in spec["fields"]:
        v = v_date(b, key, label, req) if typ == "date" else v_str(b, key, label, mx, req)
        if typ == "link":
            v = v_link(v, label)
        out["descr" if key == "desc" else key] = v
    return spec["table"], out


def create_content(ctx, kind):
    table, f = content_fields(kind, ctx.body)
    cid = new_id()
    with tx(ctx.conn) as conn:
        cols = ["id"] + list(f) + ["seq"]
        conn.execute("INSERT INTO %s(%s) VALUES (%s)" % (table, ",".join(cols), ",".join("?" * len(cols))),
                     [cid] + list(f.values()) + [seq_next(conn, table)])
    return {"id": cid}


def update_content(ctx, kind, cid):
    table, f = content_fields(kind, ctx.body)
    with tx(ctx.conn) as conn:
        update_row(conn, table, cid, f)
    return {"ok": True}


def delete_content(ctx, kind, cid):
    spec = CONTENT.get(kind)
    if not spec:
        raise ApiError(404, "Rubrique inconnue.")
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM %s WHERE id=?" % spec["table"], (cid,))
    return {"ok": True}


def update_site(ctx):
    b = ctx.body
    vals = {"nom": v_str(b, "nom", "Nom", 80, True), "email": v_str(b, "email", "E-mail", 120, True),
            "tel": v_str(b, "tel", "Téléphone", 40), "adresse": v_str(b, "adresse", "Adresse", 200),
            "permanence": v_str(b, "permanence", "Permanence", 200)}
    with tx(ctx.conn) as conn:
        for k, v in vals.items():
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", ("site_" + k, v))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Remboursements
# ----------------------------------------------------------------------------
def refund_cap_c(conn, user_id, rtype, montant_c, year, except_id=""):
    rule = conn.execute("SELECT * FROM refund_rules WHERE type=?", (rtype,)).fetchone()
    cap = montant_c
    if rule["plafond_c"] > 0:
        cap = min(cap, rule["plafond_c"])
    if rule["annuel_c"] > 0:
        used = conn.execute(
            "SELECT COALESCE(SUM(accorde_c),0) FROM refunds WHERE user_id=? AND type=? AND statut IN ('approved','paid') "
            "AND substr(created,1,4)=? AND id!=?", (user_id, rtype, str(year), except_id)).fetchone()[0]
        cap = min(cap, max(0, rule["annuel_c"] - used))
    return cap


def create_refund(ctx):
    u, b = ctx.user, ctx.body
    if u["role"] != "salarie":
        raise ApiError(403, "Seuls les salariés demandent un remboursement.")
    rtype = v_str(b, "type", "Type de dépense", 10, True)
    titre = v_str(b, "titre", "Intitulé", 120, True)
    d = v_date(b, "date", "Date de l’activité")
    montant = cents(v_num(b, "montant", "Montant payé", 0.01, 100000))
    justif = v_str(b, "justif", "Référence du justificatif", 80, True)
    note = v_str(b, "note", "Précisions", 500)
    if d > date.today().isoformat():
        raise ApiError(400, "La date de l’activité ne peut pas être dans le futur.")
    with tx(ctx.conn) as conn:
        rule = conn.execute("SELECT * FROM refund_rules WHERE type=?", (rtype,)).fetchone()
        if not rule:
            raise ApiError(400, "Type de dépense inconnu.")
        if not rule["actif"]:
            raise ApiError(409, "Les demandes sont fermées pour ce type de dépense.")
        rid, ref = new_id(), next_ref(conn, "refunds", "RMB")
        conn.execute("INSERT INTO refunds(id,ref,user_id,type,titre,date,montant_c,justif,note,statut,accorde_c,reponse,created,processed) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (rid, ref, u["id"], rtype, titre, d, montant, justif, note, "pending", 0, "", now_iso(), None))
        cap = refund_cap_c(conn, u["id"], rtype, montant, date.today().year, rid)
        est = min(int(montant * rule["taux"] / 100), cap)
    return {"id": rid, "ref": ref, "estimation": euros(est)}


def cancel_refund(ctx, rid):
    with tx(ctx.conn) as conn:
        r = conn.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
        if not r or r["user_id"] != ctx.user["id"]:
            raise ApiError(404, "Demande introuvable.")
        if r["statut"] != "pending":
            raise ApiError(409, "Seule une demande en attente peut être annulée.")
        conn.execute("UPDATE refunds SET statut='cancelled' WHERE id=?", (rid,))
    return {"ok": True}


def process_refund(ctx, rid):
    b = ctx.body
    st = b.get("statut")
    if st not in ("pending", "approved", "paid", "refused"):
        raise ApiError(400, "Décision inconnue.")
    reponse = v_str(b, "reponse", "Message", 500)
    ok = st in ("approved", "paid")
    accorde = cents(v_num(b, "accorde", "Montant accordé", 0, 100000, required=ok)) if ok else 0
    with tx(ctx.conn) as conn:
        r = conn.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
        if not r:
            raise ApiError(404, "Demande introuvable.")
        cap = refund_cap_c(conn, r["user_id"], r["type"], r["montant_c"], r["created"][:4], rid)
        if ok and accorde > cap:
            raise ApiError(409, "Le montant accordé dépasse le plafond applicable (%.2f €)." % (cap / 100))
        conn.execute("UPDATE refunds SET statut=?, accorde_c=?, reponse=?, processed=? WHERE id=?", (st, accorde, reponse, now_iso(), rid))
    return {"ok": True}


def update_rule(ctx, rtype):
    b = ctx.body
    taux = v_num(b, "taux", "Taux", 0, 100)
    plafond = cents(v_num(b, "plafond", "Plafond par demande", 0, 100000))
    annuel = cents(v_num(b, "annuel", "Plafond annuel", 0, 1000000))
    actif = 1 if v_bool(b, "actif", True) else 0
    with tx(ctx.conn) as conn:
        if conn.execute("UPDATE refund_rules SET taux=?, plafond_c=?, annuel_c=?, actif=? WHERE type=?", (taux, plafond, annuel, actif, rtype)).rowcount == 0:
            raise ApiError(404, "Règle introuvable.")
    return {"ok": True}


# ----------------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------------
def export_orders(ctx):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    w.writerow(["Nom du Salarie", "Matricule", "Reference Commande", "Prestataire", "Nom de l Article", "Quantite",
                "Prix Unitaire CSE (€)", "Prix Total CSE (€)", "Prix Unitaire Public (€)", "Prix Total Public (€)", "Subvention CSE (€)", "Statut"])
    q = ("SELECT u.nom, u.mat, o.ref, o.statut, l.partner, l.nom lnom, l.qte, l.pu_c, l.pup_c FROM order_lines l "
         "JOIN orders o ON o.id=l.order_id JOIN users u ON u.id=o.user_id ORDER BY o.ref, l.id")
    for r in ctx.conn.execute(q):
        w.writerow([r["nom"], r["mat"] or "", r["ref"], r["partner"], r["lnom"], r["qte"], "%.2f" % (r["pu_c"] / 100),
                    "%.2f" % (r["pu_c"] * r["qte"] / 100), "%.2f" % (r["pup_c"] / 100), "%.2f" % (r["pup_c"] * r["qte"] / 100),
                    "%.2f" % ((r["pup_c"] - r["pu_c"]) * r["qte"] / 100), r["statut"]])
    return Raw("﻿" + out.getvalue(), "text/csv; charset=utf-8", {"Content-Disposition": 'attachment; filename="commandes-cse.csv"'})


class Raw:
    def __init__(self, body, ctype, headers=None):
        self.body, self.ctype, self.headers = body, ctype, headers or {}


def public_config(ctx):
    demo = ctx.conn.execute("SELECT value FROM meta WHERE key='demo'").fetchone()
    cfg = {"demo": bool(demo), "siteName": site_out(ctx.conn)["nom"]}
    if demo:
        cfg["tests"] = [
            {"email": "admin@cse.test", "nom": "Administrateur CSE", "note": "Gère le site, les partenaires et les commandes", "pw": "Admin2026!"},
            {"email": "camille.laurent@cse.test", "nom": "Camille Laurent", "note": "Salariée · EMP001", "pw": "Camille2026!"},
            {"email": "mehdi.benali@cse.test", "nom": "Mehdi Benali", "note": "Salarié · EMP002", "pw": "Mehdi2026!"},
        ]
    return cfg


# ----------------------------------------------------------------------------
# Routage HTTP
# ----------------------------------------------------------------------------
ROUTES = []


def route(method, pattern, fn, auth="user"):
    ROUTES.append((method, re.compile("^" + pattern + "$"), fn, auth))


route("GET", r"/api/config", public_config, None)
route("POST", r"/api/login", login, None)
route("POST", r"/api/logout", logout, "user")
route("GET", r"/api/bootstrap", bootstrap, "user")
route("POST", r"/api/me/password", change_password, "user")
route("POST", r"/api/orders", create_order, "user")
route("PATCH", r"/api/orders/([0-9a-f]+)", set_order_status, "user")
route("POST", r"/api/refunds", create_refund, "user")
route("POST", r"/api/refunds/([0-9a-f]+)/cancel", cancel_refund, "user")
route("PUT", r"/api/refunds/([0-9a-f]+)", process_refund, "admin")
route("PUT", r"/api/rules/([a-z]+)", update_rule, "admin")
route("POST", r"/api/partners", create_partner, "admin")
route("PUT", r"/api/partners/([\w-]+)", update_partner, "admin")
route("DELETE", r"/api/partners/([\w-]+)", delete_partner, "admin")
route("POST", r"/api/items", create_item, "admin")
route("PUT", r"/api/items/([\w-]+)", update_item, "admin")
route("DELETE", r"/api/items/([\w-]+)", delete_item, "admin")
route("POST", r"/api/import", import_rows, "admin")
route("POST", r"/api/users", create_user, "admin")
route("PUT", r"/api/users/([0-9a-f]+)", update_user, "admin")
route("DELETE", r"/api/users/([0-9a-f]+)", delete_user, "admin")
route("POST", r"/api/content/([a-z]+)", create_content, "admin")
route("PUT", r"/api/content/([a-z]+)/([0-9a-f]+)", update_content, "admin")
route("DELETE", r"/api/content/([a-z]+)/([0-9a-f]+)", delete_content, "admin")
route("PUT", r"/api/site", update_site, "admin")
route("GET", r"/api/export/orders\.csv", export_orders, "admin")

STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/style.css": "style.css"}
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class Ctx:
    pass


class Handler(BaseHTTPRequestHandler):
    server_version = "CSE"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def security_headers(self):
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if SECURE_COOKIES:
            self.send_header("Strict-Transport-Security", "max-age=31536000")

    def send_bytes(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.security_headers()
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status, data, extra=None):
        self.send_bytes(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def client_ip(self):
        return self.client_address[0]

    def do_GET(self):
        self.handle_any()

    def do_HEAD(self):
        self.handle_any()

    def do_POST(self):
        self.handle_any()

    def do_PUT(self):
        self.handle_any()

    def do_PATCH(self):
        self.handle_any()

    def do_DELETE(self):
        self.handle_any()

    def handle_any(self):
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/"):
                self.handle_api(path)
            elif self.command in ("GET", "HEAD"):
                self.handle_static(path)
            else:
                raise ApiError(405, "Méthode non autorisée.")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "Erreur interne du serveur."})

    def handle_static(self, path):
        name = STATIC_FILES.get(path)
        if not name:
            return self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")
        f = STATIC / name
        self.send_bytes(200, f.read_bytes(), MIME[f.suffix])

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ApiError(413, "Requête trop volumineuse.")
        if n == 0:
            return {}
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "Requête illisible.")
        if not isinstance(data, dict):
            raise ApiError(400, "Requête invalide.")
        return data

    def cookie_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "cse_session":
                return v
        return None

    def handle_api(self, path):
        match = None
        allowed = set()
        for method, rx, fn, auth in ROUTES:
            m = rx.match(path)
            if m:
                allowed.add(method)
                if method == self.command:
                    match = (m, fn, auth)
        if not match:
            raise ApiError(405 if allowed else 404, "Route inconnue.")
        m, fn, auth = match
        ctx = Ctx()
        ctx.ip = self.client_ip()
        ctx.token = self.cookie_token()
        ctx.set_cookie = None
        ctx.clear_cookie = False
        ctx.user = None
        ctx.body = {}
        if self.command != "GET":
            if self.headers.get("X-CSE") != "1":
                raise ApiError(403, "Requête refusée.")
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                raise ApiError(403, "Origine refusée.")
            ctx.body = self.read_body()
        conn = connect()
        ctx.conn = conn
        try:
            if auth:
                ctx.user = self.authenticate(conn, ctx.token)
                if not ctx.user:
                    raise ApiError(401, "Session expirée. Reconnectez-vous.")
                if auth == "admin" and ctx.user["role"] != "admin":
                    raise ApiError(403, "Action réservée aux administrateurs.")
            result = fn(ctx, *m.groups())
        finally:
            conn.close()
        extra = {}
        if ctx.set_cookie:
            extra["Set-Cookie"] = "cse_session=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d%s" % (
                ctx.set_cookie, SESSION_HOURS * 3600, "; Secure" if SECURE_COOKIES else "")
        if ctx.clear_cookie:
            extra["Set-Cookie"] = "cse_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0%s" % ("; Secure" if SECURE_COOKIES else "")
        if isinstance(result, Raw):
            extra.update(result.headers)
            return self.send_bytes(200, result.body.encode("utf-8"), result.ctype, extra)
        self.send_json(200, result, extra)

    @staticmethod
    def authenticate(conn, token):
        if not token:
            return None
        return conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>? AND u.actif=1",
            (sha(token), now_iso())).fetchone()


def make_server(host, port):
    ThreadingHTTPServer.daemon_threads = True
    return ThreadingHTTPServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="Serveur du site CSE")
    ap.add_argument("--host", default=os.environ.get("CSE_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("CSE_PORT", "8080")))
    ap.add_argument("--demo", action="store_true", help="crée des comptes et des données de démonstration si la base est vide")
    args = ap.parse_args()
    init_db(demo=args.demo)
    srv = make_server(args.host, args.port)
    print("Site CSE disponible sur http://%s:%d (base : %s)" % (args.host, args.port, DB_PATH))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.")


if __name__ == "__main__":
    main()
