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

    def discuter(cle, donnees, duree_max=480):
        appels.append(("chat/completions", donnees))
        if donnees["messages"][0]["content"].startswith("Translate"):
            return "Key points.\n## Asia\n- A fact."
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
    assert ligne["texte_en"].startswith("Key points")   # traduite par Albert juste après
    assert appels[-1][1]["messages"][1]["content"] == ligne["texte"]
    envoye = appels[-2][1]["messages"][1]["content"]
    assert "[Asie et Indo-Pacifique | Conflits et défense] Titre 0 (Test)" in envoye
    assert ligne["nb_articles"] == 2 and "Titre 2" not in envoye   # seuls les nouveaux articles

    n = len(appels)
    assert synthese.generer(cx, maintenant, cle="x", jours=[jour]) == []   # fil inchangé : pas d'appel
    assert len(appels) == n
    cx.execute("UPDATE syntheses SET texte_en = NULL")   # traduction ratée : retentée seule à la collecte suivante
    assert synthese.generer(cx, maintenant, cle="x", jours=[jour]) == []
    assert [c for c, _ in appels[n:]] == ["models", "chat/completions"]   # choix du modèle, puis traduction seule
    assert cx.execute("SELECT texte_en FROM syntheses").fetchone()[0]
    assert synthese.generer(cx, maintenant, cle="x", jours=[jour], forcer=True)
    cx.close()


def test_route_resume(base_test, monkeypatch):
    monkeypatch.setattr(serveur, "BASE", base_test)
    monkeypatch.setenv("MAP_DOMAINES_AUTORISES", "ecole.test")
    client = connecter(TestClient(serveur.app), base_test, "lecteur@ecole.test")
    assert client.get("/api/resume").json() == {"jours": [], "semaines": [], "synthese": None}

    cx = base.ouvrir(base_test)
    cx.execute("INSERT INTO syntheses (jour, texte, modele, nb_articles, cree) VALUES ('2026-12-03', 'Texte', 'm', 4, '2026-12-03T06:15:00+00:00')")
    cx.commit()
    cx.close()
    r = client.get("/api/resume").json()
    assert r["jours"] == ["2026-12-03"] and r["synthese"]["texte"] == "Texte"
    assert client.get("/api/resume", params={"jour": "2026-12-01"}).status_code == 404
    assert client.get("/api/resume", params={"jour": "hier"}).status_code == 422


TEXTE = """La journée est marquée par l'Ukraine.

## Russie et Europe de l'Est
- [Conflits et défense] Frappes sur Kharkiv.
- [Économie et énergie] Gazoduc en panne.

## Asie et Indo-Pacifique
- [Conflits et défense] Manœuvres autour de Taïwan.
- Un point sans étiquette."""


def test_filtrer_par_zone_et_theme():
    assert synthese.filtrer(TEXTE, [""], [""]) == TEXTE
    asie = synthese.filtrer(TEXTE, ["asi"], [])
    assert "Taïwan" in asie and "Kharkiv" not in asie and "La journée" not in asie
    defense = synthese.filtrer(TEXTE, [], ["def"])
    assert "Kharkiv" in defense and "Gazoduc" not in defense and "La journée" in defense
    assert "sans étiquette" in defense   # point sans thème : gardé
    assert synthese.filtrer(TEXTE, ["afr"], []) is None


def test_semaine_precedente():
    lundi_soir = datetime(2026, 12, 7, 6, 15, tzinfo=timezone.utc)
    assert synthese.semaine_precedente(lundi_soir)[:2] == ("2026-W49", datetime(2026, 11, 30).date())


def test_diffusion_personnalisee_et_hebdo(base_test, monkeypatch):
    import courriel
    envoyes = []
    monkeypatch.setattr(courriel, "envoyer", lambda d, s, t, h=None, **_: envoyes.append((d[0], s, t, list(d))) or len(d))
    faux = []
    faux_albert(faux, monkeypatch)
    monkeypatch.setattr(synthese, "discuter", lambda cle, d, duree_max=480: TEXTE)
    cx = base.ouvrir(base_test)
    for email, quot, hebdo, zones in (("tout@ecole.test", 1, 1, ""), ("tout2@ecole.test", 1, 0, ""), ("asie@ecole.test", 1, 0, "asi"),
                                      ("afrique@ecole.test", 1, 0, "afr"), ("non@ecole.test", 0, 0, "")):
        cx.execute("INSERT INTO utilisateurs (email, mdp_hash, confirme, recoit_synthese, recoit_hebdo, zones, cree) "
                   "VALUES (?, 'x', 1, ?, ?, ?, '')", (email, quot, hebdo, zones))
    cx.execute("INSERT INTO syntheses (jour, texte, modele, nb_articles, cree) VALUES (?, ?, 'm', 2, '')", (JOUR, TEXTE))
    cx.commit()
    assert synthese.diffuser(cx, JOUR) == 3   # « afrique » : rien sur sa zone, pas d'e-mail
    assert sorted(e[3] for e in envoyes) == [["asie@ecole.test"], ["tout@ecole.test", "tout2@ecole.test"]]   # mêmes réglages : 1 message
    assert [tuple(r) for r in cx.execute("SELECT email, type, statut FROM envois")] == [
        ("afrique@ecole.test", "synthese", "filtre")]   # noté au journal (les envois réels le sont par courriel)
    base.noter_envoi(cx, "x@ecole.test", "activation", "s", "envoye")
    synthese.diffuser(cx, JOUR)   # nouvel envoi : il remplace le précédent dans le journal, pas les autres e-mails
    assert sorted(tuple(r) for r in cx.execute("SELECT email, type FROM envois")) == [
        ("afrique@ecole.test", "synthese"), ("x@ecole.test", "activation")]
    par_qui = {d: t for d, _, t, _ in envoyes}
    assert "Kharkiv" in par_qui["tout@ecole.test"] and "Kharkiv" not in par_qui["asie@ecole.test"]
    # synthèse hebdomadaire : articles ajoutés la semaine dernière
    lundi_suivant = MAINTENANT + timedelta(days=7 - MAINTENANT.weekday())
    semaine, nb = synthese.generer_hebdo(cx, lundi_suivant, cle="x")
    attendu = cx.execute("SELECT COUNT(*) FROM fil WHERE ajout >= ?",
                         ((lundi_suivant - timedelta(days=7)).date().isoformat(),)).fetchone()[0]
    assert nb == attendu >= 2 and synthese.generer_hebdo(cx, lundi_suivant, cle="x") is None   # une seule fois
    envoyes.clear()
    assert synthese.diffuser_hebdo(cx, semaine) == 1 and envoyes[0][0] == "tout@ecole.test"
    assert "semaine" in envoyes[0][1]
    cx.close()


def test_discuter_coupe_un_modele_qui_ne_finit_pas(monkeypatch):
    # un modèle qui « réfléchit » : des données arrivent sans fin, le délai entre deux morceaux ne joue jamais
    reflexion = ['data: {"choices":[{"delta":{"reasoning_content":"…"}}]}\n'] * 50
    monkeypatch.setattr(synthese.urllib.request, "urlopen", lambda req, timeout: FauxFlux(reflexion))
    with pytest.raises(RuntimeError, match="pas fini"):
        synthese.discuter("x", {"model": "m", "messages": []}, duree_max=-1)
