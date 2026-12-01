"""Lance un serveur JETABLE (base temporaire + comptes d'exemple) pour tests/front_smoke.js.
    python3 tests/serve_seeded.py 8099
Ne sert qu'aux tests : le vrai serveur (server.py) ne crée aucun compte d'exemple."""
import os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
d = tempfile.mkdtemp()
os.environ["CSE_DB"] = str(Path(d) / "test.sqlite3")
import server
from seed import seed_demo
server.DB_PATH = Path(os.environ["CSE_DB"])
server.init_db()
with server.tx(server.connect()) as c:
    seed_demo(c)
srv = server.make_server("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8099)
print("Serveur de test sur le port", srv.server_address[1], flush=True)
srv.serve_forever()
