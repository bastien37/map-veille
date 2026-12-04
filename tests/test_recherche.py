"""Recherche dans les titres et choix de la période (/api/articles et /api/synthese)."""
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
sys.path.insert(0, str(RACINE))
import base  # noqa: E402
import collect  # noqa: E402
from serveur import app as serveur  # noqa: E402
from conftest import connecter  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    chemin = tmp_path / "map.sqlite"
    cx = base.ouvrir(chemin)
    maintenant = base.maintenant_utc()
    for i, (titre, zone, age) in enumerate([("Tensions dans le détroit de Taïwan", "asi", 2),
                                            ("Sommet de l'OTAN à Vilnius", "eur", 30),
                                            ("Taïwan : nouvelles manœuvres chinoises", "asi", 24 * 10)]):
        date = (maintenant - timedelta(hours=age)).isoformat()
        cx.execute("INSERT INTO articles (lien, titre, titre_norm, source, date_pub, zone, theme, ajout, maj) "
                   "VALUES (?, ?, ?, 'Test', ?, ?, 'def', ?, ?)",
                   (f"https://ex.fr/{i}", titre, collect.normaliser(titre), date, zone, date, date))
    cx.commit()
    cx.close()
    monkeypatch.setattr(serveur, "BASE", chemin)
    monkeypatch.setenv("MAP_DOMAINES_AUTORISES", "ecole.test")
    return connecter(TestClient(serveur.app), chemin, "lecteur@ecole.test")


def test_recherche_sans_accents_ni_majuscules(client):
    r = client.get("/api/articles", params={"q": "TAIWAN"}).json()
    assert r["total"] == 2 and all("Taïwan" in a["titre"] for a in r["articles"])
    assert client.get("/api/articles", params={"q": "taiwan detroit"}).json()["total"] == 1   # tous les mots
    assert client.get("/api/synthese", params={"q": "taiwan"}).json()["zones"]["asi"]["total"] == 2


def test_periode(client):
    assert client.get("/api/articles", params={"jours": 1}).json()["total"] == 1
    assert client.get("/api/articles", params={"jours": 7}).json()["total"] == 2
    assert client.get("/api/articles", params={"jours": 30}).json()["total"] == 3
    assert client.get("/api/articles", params={"q": "x" * 101}).status_code == 422


def test_pays(client):
    cx = base.ouvrir(serveur.BASE)
    cx.execute("UPDATE articles SET pays = 'TWN' WHERE titre LIKE '%Taïwan%'")
    cx.commit()
    cx.close()
    r = client.get("/api/pays").json()
    assert r["pays"] == {"TWN": {"total": 2, "nouveaux": 1}} and r["total"] == 3 and r["sans_pays"] == 1
    assert client.get("/api/articles", params={"pays": "TWN"}).json()["total"] == 2
    assert client.get("/api/articles", params={"pays": "twn"}).status_code == 422
    carte = client.get("/api/carte-pays").json()["pays"]
    assert carte["FRA"]["nom"] == "France" and carte["TWN"]["d"].startswith("M") and len(carte) > 150
