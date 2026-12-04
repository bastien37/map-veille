"""Tests de la synthèse Albert (collecteur/synthese.py) et de la route /api/resume, sans réseau."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
sys.path.insert(0, str(RACINE))
import base  # noqa: E402
import synthese  # noqa: E402
from serveur import app as serveur  # noqa: E402
from conftest import connecter  # noqa: E402


MAINTENANT = datetime.now(timezone.utc).replace(microsecond=0)
JOUR = MAINTENANT.date().isoformat()


@pytest.fixture
def base_test(tmp_path):
    """Base avec deux articles publiés aujourd'hui (indépendante des dates des flux de test)."""
    chemin = tmp_path / "map.sqlite"
    cx = base.ouvrir(chemin)
    ancien = (MAINTENANT - timedelta(hours=30)).isoformat()   # déjà collecté hier : pas nouveau
    for i, (zone, theme, ajout) in enumerate([("asi", "def", MAINTENANT.isoformat()),
                                              ("eur", "dip", MAINTENANT.isoformat()), ("ame", "eco", ancien)]):
        cx.execute("INSERT INTO articles (lien, titre, titre_norm, source, date_pub, zone, theme, ajout, maj) "
                   "VALUES (?, ?, ?, 'Test', ?, ?, ?, ?, ?)",
                   (f"https://ex.fr/{i}", f"Titre {i}", f"titre {i}", MAINTENANT.isoformat(), zone, theme,
                    ajout, ajout))
    cx.commit()
    cx.close()
    return chemin


def faux_albert(appels, monkeypatch):
    def appeler(chemin, cle, donnees=None):
        appels.append((chemin, donnees))
        return {"data": [{"id": "embed", "type": "text-embeddings-inference"},
                         {"id": "modele-chat", "type": "text-generation"}]}

    def discuter(cle, donnees):
        appels.append(("chat/completions", donnees))
        return "À retenir.\n## Asie\n- Un fait."
    monkeypatch.setattr(synthese, "appeler", appeler)
    monkeypatch.setattr(synthese, "discuter", discuter)


class FauxFlux:
    """Réponse HTTP en streaming (server-sent events), comme celle d'Albert."""
    def __init__(self, lignes):
        self.lignes = [l.encode() for l in lignes]

    def __iter__(self):
        return iter(self.lignes)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_discuter_reassemble_le_flux(monkeypatch):
    lignes = ['data: {"choices":[{"delta":{"role":"assistant"}}]}\n', "\n",
              'data: {"choices":[{"delta":{"content":"Bon"}}]}\n', ": ping\n",
              'data: {"choices":[{"delta":{"content":"jour"}}]}\n', "data: [DONE]\n"]
    monkeypatch.setattr(synthese.urllib.request, "urlopen", lambda req, timeout: FauxFlux(lignes))
    assert synthese.discuter("x", {"model": "m", "messages": []}) == "Bonjour"


def test_generer_puis_ignorer_si_fil_inchange(base_test, monkeypatch):
    appels = []
    faux_albert(appels, monkeypatch)
    cx = base.ouvrir(base_test)
    jour, maintenant = JOUR, MAINTENANT

    faits = synthese.generer(cx, maintenant, cle="x", jours=[jour, "2000-01-01"])
    assert [j for j, _ in faits] == [jour]   # pas d'appel pour un jour sans article
    ligne = cx.execute("SELECT * FROM syntheses WHERE jour = ?", (jour,)).fetchone()
    assert ligne["modele"] == "modele-chat" and ligne["texte"].startswith("À retenir")
    envoye = appels[-1][1]["messages"][1]["content"]
    assert "[Asie et Indo-Pacifique | Conflits et défense] Titre 0 (Test)" in envoye
    assert ligne["nb_articles"] == 2 and "Titre 2" not in envoye   # seuls les nouveaux articles

    n = len(appels)
    assert synthese.generer(cx, maintenant, cle="x", jours=[jour]) == []   # fil inchangé : pas d'appel
    assert len(appels) == n
    assert synthese.generer(cx, maintenant, cle="x", jours=[jour], forcer=True)
    cx.close()


def test_route_resume(base_test, monkeypatch):
    monkeypatch.setattr(serveur, "BASE", base_test)
    monkeypatch.setenv("MAP_DOMAINES_AUTORISES", "ecole.test")
    client = connecter(TestClient(serveur.app), base_test, "lecteur@ecole.test")
    assert client.get("/api/resume").json() == {"jours": [], "synthese": None}

    cx = base.ouvrir(base_test)
    cx.execute("INSERT INTO syntheses VALUES ('2026-12-03', 'Texte', 'm', 4, '2026-12-03T06:15:00+00:00')")
    cx.commit()
    cx.close()
    r = client.get("/api/resume").json()
    assert r["jours"] == ["2026-12-03"] and r["synthese"]["texte"] == "Texte"
    assert client.get("/api/resume", params={"jour": "2026-12-01"}).status_code == 404
    assert client.get("/api/resume", params={"jour": "hier"}).status_code == 422
