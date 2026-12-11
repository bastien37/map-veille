"""Tri des articles par Albert (collecteur/tri_ia.py) et validation des propositions par l'admin. Sans réseau."""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
sys.path.insert(0, str(RACINE))
import base  # noqa: E402
import synthese  # noqa: E402
import tri_ia  # noqa: E402
from serveur import app as serveur  # noqa: E402
from conftest import connecter  # noqa: E402

APPELS = []   # appels faits à Albert pendant un test
ARTICLES = [   # (titre, zone, thème) : les deux premiers sont « à trier »
    ("Kremlin talks stall again", None, None),
    ("Finale de la Coupe du monde de rugby", None, None),
    ("Séisme au Japon", "asi", "cli"),
]


@pytest.fixture
def chemin(tmp_path, monkeypatch):
    c = tmp_path / "map.sqlite"
    cx = base.ouvrir(c)
    m = base.maintenant_utc().isoformat()
    for i, (titre, zone, theme) in enumerate(ARTICLES):
        cx.execute("INSERT INTO articles (lien, titre, titre_norm, source, date_pub, zone, theme, ajout, maj) "
                   "VALUES (?, ?, ?, 'T', ?, ?, ?, ?, ?)", (f"https://ex.fr/{i}", titre, titre.lower(), m, zone, theme, m, m))
    cx.commit()
    cx.close()
    monkeypatch.setattr(synthese, "choisir_modele", lambda cle: "m")
    reponse = [{"n": 1, "zone": "rus", "theme": "dip", "pays": "rus"},
               {"n": 2, "zone": None, "theme": None, "pays": None},
               {"n": 3, "zone": "asi", "theme": "cli", "pays": "XYZ"}]   # pays inconnu : ignoré
    appels = []

    def discuter(cle, donnees, duree_max=480):
        appels.append(donnees)
        return "```json\n" + json.dumps(reponse) + "\n```"   # Albert entoure parfois sa réponse
    monkeypatch.setattr(synthese, "discuter", discuter)
    monkeypatch.setattr(serveur, "BASE", c)
    monkeypatch.setenv("MAP_ADMIN_EMAIL", "chef@ecole.test")
    APPELS[:] = []
    monkeypatch.setattr(sys.modules[__name__], "APPELS", appels)
    return c


def test_propositions_sans_publication(chemin):
    cx = base.ouvrir(chemin)
    assert tri_ia.analyser(cx, base.maintenant_utc(), cle="x") == (1, 2)
    lignes = {r["titre"]: dict(r) for r in cx.execute("SELECT titre, zone, ia_zone, ia_theme, pays FROM articles")}
    assert lignes["Kremlin talks stall again"] == {"titre": "Kremlin talks stall again", "zone": None,
                                                   "ia_zone": "rus", "ia_theme": "dip", "pays": "RUS"}
    assert lignes["Finale de la Coupe du monde de rugby"]["ia_zone"] == tri_ia.HORS_SUJET
    assert lignes["Séisme au Japon"]["pays"] is None
    assert cx.execute("SELECT COUNT(*) FROM fil").fetchone()[0] == 1   # rien n'est publié sans validation
    assert tri_ia.analyser(cx, base.maintenant_utc(), cle="x") == (0, 0)   # déjà vus : pas renvoyés à Albert
    assert len(APPELS) == 1
    cx.close()


def test_validation_et_masquage_par_l_admin(chemin):
    cx = base.ouvrir(chemin)
    tri_ia.analyser(cx, base.maintenant_utc(), cle="x")
    cx.close()
    admin = connecter(TestClient(serveur.app), chemin, "chef@ecole.test")
    assert admin.get("/api/admin/articles", params={"statut": "a_trier", "ia": "propose"}).json()["total"] == 1
    assert admin.post("/api/admin/articles/valider-ia").json() == {"classes": 1}
    assert admin.post("/api/admin/articles/masquer-hors-sujet").json() == {"masques": 1}
    assert admin.get("/api/admin/articles", params={"statut": "a_trier"}).json()["total"] == 0
    cx = base.ouvrir(chemin)
    assert cx.execute("SELECT zone, theme, manuel FROM articles WHERE titre LIKE 'Kremlin%'").fetchone()[:] == ("rus", "dip", 1)
    cx.close()


def test_lire_reponse():
    assert tri_ia.lire_reponse('Voici : [{"n": 1}]') == [{"n": 1}]
    with pytest.raises(ValueError):
        tri_ia.lire_reponse("désolé")


def test_tri_limite_dans_le_temps(chemin, monkeypatch):
    monkeypatch.setattr(tri_ia, "LOT", 1)          # un article par lot
    monkeypatch.setattr(tri_ia, "DUREE_MAX", -1)   # temps déjà écoulé après le premier lot
    cx = base.ouvrir(chemin)
    tri_ia.analyser(cx, base.maintenant_utc(), cle="x")
    assert len(APPELS) == 1   # les autres lots attendent la collecte suivante
    assert cx.execute("SELECT COUNT(*) FROM articles WHERE ia_zone IS NULL").fetchone()[0] == 2
    cx.close()


def test_proposition_toujours_complete(chemin, monkeypatch):
    cx = base.ouvrir(chemin)
    cx.execute("DELETE FROM articles")
    for i, titre in enumerate(["Sans thème", "Sans zone", "Thème en toutes lettres"]):
        cx.execute("INSERT INTO articles (titre, titre_norm, source, date_pub, lien, ajout, maj) VALUES (?, ?, 'T', ?, ?, ?, ?)",
                   (titre, titre.lower(), base.maintenant_utc().isoformat(), f"https://x.test/{i}",
                    base.maintenant_utc().isoformat(), base.maintenant_utc().isoformat()))
    cx.commit()
    reponses = {"Sans thème": {"zone": "eur", "theme": None, "pays": "FRA"},
                "Sans zone": {"zone": None, "theme": "def", "pays": "UKR"},
                "Thème en toutes lettres": {"zone": "Europe", "theme": "Économie et énergie", "pays": None}}
    monkeypatch.setattr(tri_ia, "classer_lot", lambda lot, cle, modele: {
        a["id"]: {**reponses[a["titre"]], "zone": tri_ia._code(reponses[a["titre"]]["zone"], base.ZONES),
                  "theme": tri_ia._code(reponses[a["titre"]]["theme"], base.THEMES)} for a in lot})
    tri_ia.analyser(cx, base.maintenant_utc(), cle="x")
    l = {r["titre"]: (r["ia_zone"], r["ia_theme"]) for r in cx.execute("SELECT titre, ia_zone, ia_theme FROM articles")}
    assert l == {"Sans thème": (tri_ia.HORS_SUJET, None), "Sans zone": ("rus", "def"),
                 "Thème en toutes lettres": ("eur", "eco")}
    cx.close()
