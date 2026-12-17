"""Traduction des titres (collecteur/traduction.py) et langues en base (v11). Sans réseau."""
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
import base  # noqa: E402
import traduction  # noqa: E402


def _article(cx, titre, langue, zone="eur", titre_trad=None, n=[0]):
    n[0] += 1
    m = base.maintenant_utc().isoformat()
    cx.execute("INSERT INTO articles (lien, titre, titre_norm, source, date_pub, zone, theme, ajout, maj, langue, "
               "titre_trad) VALUES (?, ?, ?, 'S', ?, ?, 'def', ?, ?, ?, ?)",
               (f"https://x.test/{n[0]}", titre, titre.lower(), m, zone, m, m, langue, titre_trad))


def test_titres_traduits_puis_reportes_si_quota(tmp_path, monkeypatch):
    cx = base.ouvrir(tmp_path / "map.sqlite")
    _article(cx, "War in Sudan", "en")
    _article(cx, "Sommet à Bruxelles", "fr")
    _article(cx, "x" * 500, "fr")                              # trop long pour MyMemory
    _article(cx, "Ancien article", "fr", titre_trad="")       # d'avant la mise en place : jamais traduit
    _article(cx, "À trier", "fr", zone=None)                   # hors du fil : pas traduit
    cx.commit()
    appels = []

    def traduire(texte, de, vers):
        appels.append((texte, de, vers))
        if len(appels) > 1:
            raise traduction.QuotaAtteint("quota")
        return f"<{vers}> {texte}"
    monkeypatch.setattr(traduction, "traduire", traduire)
    faits, reste = traduction.traduire_titres(cx)
    assert faits == 1 and reste == 1   # le second titre attend la collecte suivante
    lignes = dict(cx.execute("SELECT titre, titre_trad FROM articles").fetchall())
    assert lignes["x" * 500] == "" and lignes["Ancien article"] == "" and lignes["À trier"] is None
    traduit = [t for t in ("War in Sudan", "Sommet à Bruxelles") if lignes[t]]
    assert len(traduit) == 1 and lignes[traduit[0]].startswith("<")
    assert {(de, vers) for _, de, vers in appels} <= {("en", "fr"), ("fr", "en")}
    cx.close()


def test_migration_v11_langue_des_anciens_articles(tmp_path):
    chemin = tmp_path / "map.sqlite"
    cx = base.ouvrir(chemin)
    _article(cx, "BBC title", "fr")
    cx.execute("UPDATE articles SET source = 'BBC News (World)'")
    for col in ("titre_trad", "langue"):
        cx.execute(f"ALTER TABLE articles DROP COLUMN {col}")
    cx.execute("ALTER TABLE sources DROP COLUMN langue")
    cx.execute("PRAGMA user_version = 10")
    cx.commit()
    cx.close()
    cx = base.ouvrir(chemin)
    assert tuple(cx.execute("SELECT langue, titre_trad FROM articles").fetchone()) == ("en", "")
    assert cx.execute("SELECT langue FROM sources WHERE nom = 'BBC News (World)'").fetchone()[0] == "en"
    assert cx.execute("SELECT langue FROM sources WHERE nom = 'Le Monde'").fetchone()[0] == "fr"
    cx.close()
