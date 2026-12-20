"""
MAP – Comptes utilisateurs : inscription, connexion, mot de passe oublié, préférences, administrateurs.

- Le site et l'API sont réservés aux utilisateurs connectés (cookie de session « map_session », 30 jours).
- Peuvent s'inscrire : les adresses des domaines de MAP_DOMAINES_AUTORISES (ex. « ecole-air.fr »),
  les adresses ajoutées par un administrateur et l'administrateur par défaut (MAP_ADMIN_EMAIL).
  L'inscription est confirmée par un lien envoyé à l'adresse, pour prouver qu'elle appartient bien à la personne.
- Administrateurs : MAP_ADMIN_EMAIL (toujours administrateur), plus les comptes nommés par un administrateur.
- Mots de passe : hachés avec scrypt (bibliothèque standard), jamais stockés en clair.
- Les liens des e-mails utilisent MAP_URL (adresse publique du site), jamais l'en-tête Host de la requête.
"""
import hashlib
import os
import re
import secrets
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

import base
import courriel

RACINE = Path(__file__).resolve().parent.parent
PAGE_CONNEXION = RACINE / "site" / "connexion.html"
COOKIE = "map_session"
DUREE_SESSION = timedelta(days=30)
DUREE_LIEN = {"confirmation": timedelta(hours=24), "reinitialisation": timedelta(hours=1)}
MDP_MIN = 10
ECART_VISITES = timedelta(minutes=30)   # une visite comptée au plus toutes les 30 min par utilisateur
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# tirets typographiques des correcteurs automatiques : « -- » devient « — », les autres variantes valent un tiret
TIRETS = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2015\u2212", "-"), "\u2014": "--"})

routeur = APIRouter()


# ---------------------------------------------------------------------------
# Base et réglages
# ---------------------------------------------------------------------------
def chemin_base() -> Path:
    from serveur import app   # lu à chaque appel : les tests peuvent changer la base
    return Path(app.BASE)


def connexion_ecriture():
    # multi_thread : FastAPI ouvre cette dépendance et exécute la route dans deux threads différents
    cx = base.ouvrir(chemin_base(), multi_thread=True)   # crée ou migre la base si besoin
    try:
        yield cx
    finally:
        cx.close()


def admin_par_defaut() -> str:
    return os.environ.get("MAP_ADMIN_EMAIL", "").strip().lower()


def domaines() -> list:
    return [d.strip().lower().lstrip("@") for d in os.environ.get("MAP_DOMAINES_AUTORISES", "").split(",")
            if d.strip()]


def url_site() -> str:
    return os.environ.get("MAP_URL", "http://localhost:8000").rstrip("/")


def autorisee(cx, email: str) -> bool:
    return (email == admin_par_defaut() or email.rsplit("@", 1)[-1] in domaines()
            or cx.execute("SELECT 1 FROM adresses_autorisees WHERE email = ?", (email,)).fetchone() is not None)


def normaliser_email(email: str) -> str:
    email = (email or "").strip().lower().translate(TIRETS)
    if not EMAIL.match(email) or len(email) > 254 or not email.isascii():   # le serveur SMTP refuse les adresses non ASCII
        raise HTTPException(422, "Adresse e-mail invalide.")
    return email


def _h(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


def _iso(delta=timedelta(0)) -> str:
    return (base.maintenant_utc() + delta).isoformat()


# ---------------------------------------------------------------------------
# Mots de passe
# ---------------------------------------------------------------------------
def hacher_mdp(mdp: str) -> str:
    sel = os.urandom(16)
    h = hashlib.scrypt(mdp.encode(), salt=sel, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${sel.hex()}${h.hex()}"


def verifier_mdp(mdp: str, stocke: str) -> bool:
    try:
        _, n, r, p, sel, h = stocke.split("$")
        calcule = hashlib.scrypt(mdp.encode(), salt=bytes.fromhex(sel), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return secrets.compare_digest(calcule.hex(), h)


def valider_mdp(mdp: str):
    if len(mdp or "") < MDP_MIN:
        raise HTTPException(422, f"Le mot de passe doit faire au moins {MDP_MIN} caractères.")


# Limite les essais de mot de passe : 8 échecs en 15 minutes bloquent l'adresse 15 minutes.
_echecs: dict = {}
_verrou_echecs = threading.Lock()


def _trop_d_echecs(email: str) -> bool:
    with _verrou_echecs:
        recents = [t for t in _echecs.get(email, []) if t > time.time() - 900]
        _echecs[email] = recents
        return len(recents) >= 8


def _noter_echec(email: str):
    with _verrou_echecs:
        _echecs.setdefault(email, []).append(time.time())


# ---------------------------------------------------------------------------
# Sessions, jetons envoyés par e-mail, visites
# ---------------------------------------------------------------------------
def ouvrir_session(cx, request: Request, response: Response, utilisateur_id: int):
    jeton = secrets.token_urlsafe(32)
    cx.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_h(jeton), utilisateur_id, _iso(DUREE_SESSION)))
    noter_visite(cx, cx.execute("SELECT * FROM utilisateurs WHERE id = ?", (utilisateur_id,)).fetchone(),
                 forcer=True)
    cx.commit()
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(COOKIE, jeton, max_age=int(DUREE_SESSION.total_seconds()), httponly=True,
                        samesite="lax", secure=https, path="/")


def creer_jeton(cx, utilisateur_id: int, type_: str) -> str:
    jeton = secrets.token_urlsafe(32)
    if type_ == "confirmation":   # plusieurs liens d'activation valables à la fois : un renvoi n'annule pas le précédent
        cx.execute("DELETE FROM jetons WHERE utilisateur_id = ? AND type = ? AND expire <= ?", (utilisateur_id, type_, _iso()))
    else:   # mot de passe : seul le dernier lien compte
        cx.execute("DELETE FROM jetons WHERE utilisateur_id = ? AND type = ?", (utilisateur_id, type_))
    cx.execute("INSERT INTO jetons VALUES (?, ?, ?, ?)", (_h(jeton), utilisateur_id, type_, _iso(DUREE_LIEN[type_])))
    cx.commit()
    return jeton


def utiliser_jeton(cx, jeton: str, type_: str, consommer: bool = True):
    """Renvoie l'utilisateur du jeton s'il est valable ; consommer : le supprime (le lien ne sert qu'une fois)."""
    ligne = cx.execute("""SELECT u.* FROM jetons j JOIN utilisateurs u ON u.id = j.utilisateur_id
                          WHERE j.jeton_hash = ? AND j.type = ? AND j.expire > ?""",
                       (_h(jeton or ""), type_, _iso())).fetchone()
    if ligne and consommer:
        cx.execute("DELETE FROM jetons WHERE jeton_hash = ?", (_h(jeton),))
        cx.commit()
    return ligne


def noter_visite(cx, u, forcer: bool = False):
    maintenant = base.maintenant_utc()
    if forcer or not u["derniere_visite"] or u["derniere_visite"] < (maintenant - ECART_VISITES).isoformat():
        cx.execute("INSERT INTO visites (utilisateur_id, date) VALUES (?, ?)", (u["id"], maintenant.isoformat()))
        cx.execute("UPDATE utilisateurs SET derniere_visite = ? WHERE id = ?", (maintenant.isoformat(), u["id"]))
        cx.commit()


def utilisateur_courant(request: Request, cx):
    jeton = request.cookies.get(COOKIE)
    if not jeton:
        return None
    u = cx.execute("""SELECT u.* FROM sessions s JOIN utilisateurs u ON u.id = s.utilisateur_id
                      WHERE s.jeton_hash = ? AND s.expire > ? AND u.confirme = 1""",
                   (_h(jeton), _iso())).fetchone()
    # un accès retiré par l'administration (domaine ou adresse) coupe aussi les sessions ouvertes
    return u if u and autorisee(cx, u["email"]) else None


def est_admin(u) -> bool:
    return bool(u["admin"]) or u["email"] == admin_par_defaut()


def utilisateur(request: Request, cx=Depends(connexion_ecriture)):
    u = utilisateur_courant(request, cx)
    if not u:
        raise HTTPException(401, "Connexion requise.")
    return u


def administrateur(u=Depends(utilisateur)):
    if not est_admin(u):
        raise HTTPException(403, "Réservé aux administrateurs.")
    return u


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
ETATS_ACCESSIBILITE = {"non": "non conforme", "partiellement": "partiellement conforme", "totalement": "totalement conforme"}


def etat_accessibilite():
    """MAP_ACCESSIBILITE = non | partiellement | totalement. Par défaut « non conforme » : sans audit, c'est la mention réglementaire."""
    return ETATS_ACCESSIBILITE.get(os.environ.get("MAP_ACCESSIBILITE", "").strip().lower(), "non conforme")


def page_html(chemin):
    """Page servie avec la mention d'accessibilité du pied de page."""
    return HTMLResponse(chemin.read_text(encoding="utf-8").replace("{{accessibilite}}", etat_accessibilite()),
                        headers={"Cache-Control": "no-store"})


@routeur.get("/connexion", include_in_schema=False)
def page_connexion():
    return page_html(PAGE_CONNEXION)


@routeur.get("/mentions", include_in_schema=False)
def page_mentions():
    """Mentions légales et données personnelles : publiques (consultables avant de créer un compte).
    MAP_RESPONSABLE et MAP_CONTACT sont facultatifs : vides, les phrases qui les citent disparaissent."""
    import html
    valeurs = {"responsable": os.environ.get("MAP_RESPONSABLE", "").strip(),
               "contact": os.environ.get("MAP_CONTACT", "").strip(),
               # résultats d'audit (facultatifs) : taux de critères respectés, et date/auditeur en texte libre
               "taux": os.environ.get("MAP_ACCESSIBILITE_TAUX", "").strip().rstrip("% "),
               "audit": os.environ.get("MAP_ACCESSIBILITE_AUDIT", "").strip()}
    conditions = {**valeurs, "les_deux": valeurs["responsable"] and valeurs["contact"],
                  "responsable_ou_contact": valeurs["responsable"] or valeurs["contact"]}
    page = (RACINE / "site" / "mentions.html").read_text(encoding="utf-8")
    for cle, vrai in conditions.items():   # <!--si:x-->…<!--/si:x--> et <!--sinon:x-->…<!--/sinon:x-->
        garde, retire = ("si", "sinon") if vrai else ("sinon", "si")
        page = re.sub(rf"<!--{retire}:{cle}-->.*?<!--/{retire}:{cle}-->", "", page, flags=re.S)
        page = page.replace(f"<!--{garde}:{cle}-->", "").replace(f"<!--/{garde}:{cle}-->", "")
    for cle, valeur in valeurs.items():
        page = page.replace("{{" + cle + "}}", html.escape(valeur))
    return HTMLResponse(page.replace("{{accessibilite}}", etat_accessibilite()))


# ---------------------------------------------------------------------------
# Inscription, connexion, mot de passe oublié
# ---------------------------------------------------------------------------
class Identifiants(BaseModel):
    email: str
    mot_de_passe: str
    langue: Optional[str] = Field(None, pattern="^(fr|en)$")   # inscription : langue de la page, pour les e-mails


class Adresse(BaseModel):
    email: str


class Reinitialisation(BaseModel):
    jeton: str
    mot_de_passe: str


MESSAGES = {   # e-mails de compte, dans la langue choisie par la personne (utilisateurs.langue)
    "fr": {
        "confirmation": ("MAP – Confirmez votre adresse", "Confirmez votre adresse",
                         "Bonjour,\n\nPour activer votre compte MAP, ouvrez ce lien (valable 24 h) :\n{lien}\n\n"
                         "Si vous n'avez pas demandé de compte, ignorez ce message.",
                         "<p>Bonjour,</p><p>Pour activer votre compte MAP, confirmez votre adresse. "
                         "Le lien est valable 24 heures.</p>", "Activer mon compte",
                         "Si vous n'avez pas demandé de compte, ignorez ce message : aucun compte ne sera activé."),
        "reinitialisation": ("MAP – Nouveau mot de passe", "Choisir un nouveau mot de passe",
                             "Bonjour,\n\nPour choisir un nouveau mot de passe, ouvrez ce lien (valable 1 h) :\n{lien}\n\n"
                             "Si vous n'avez rien demandé, ignorez ce message : votre mot de passe ne change pas.",
                             "<p>Bonjour,</p><p>Un lien pour choisir votre mot de passe MAP vous a été envoyé. "
                             "Il est valable 1 heure.</p>", "Choisir un nouveau mot de passe",
                             "Si vous n'avez rien demandé, ignorez ce message : votre mot de passe ne change pas."),
        "active": ("MAP – Votre compte est activé", "Votre compte est activé",
                   "Bonjour,\n\nVotre compte MAP est activé. Connectez-vous avec votre adresse e-mail et votre mot de passe :\n{lien}",
                   "<p>Bonjour,</p><p>Votre compte MAP est activé. Connectez-vous avec votre adresse e-mail et le mot de "
                   "passe choisi à l'inscription.</p>", "Me connecter à MAP",
                   "Mot de passe oublié ? Utilisez « Mot de passe oublié » sur la page de connexion."),
    },
    "en": {
        "confirmation": ("MAP – Confirm your email address", "Confirm your email address",
                         "Hello,\n\nTo activate your MAP account, open this link (valid for 24 hours):\n{lien}\n\n"
                         "If you did not ask for an account, ignore this message.",
                         "<p>Hello,</p><p>To activate your MAP account, please confirm your email address. "
                         "The link is valid for 24 hours.</p>", "Activate my account",
                         "If you did not ask for an account, ignore this message: no account will be activated."),
        "reinitialisation": ("MAP – New password", "Choose a new password",
                             "Hello,\n\nTo choose a new password, open this link (valid for 1 hour):\n{lien}\n\n"
                             "If you did not ask for anything, ignore this message: your password stays the same.",
                             "<p>Hello,</p><p>Here is a link to choose your MAP password. "
                             "It is valid for 1 hour.</p>", "Choose a new password",
                             "If you did not ask for anything, ignore this message: your password stays the same."),
        "active": ("MAP – Your account is activated", "Your account is activated",
                   "Hello,\n\nYour MAP account is activated. Sign in with your email address and your password:\n{lien}",
                   "<p>Hello,</p><p>Your MAP account is activated. Sign in with your email address and the password "
                   "you chose when you signed up.</p>", "Sign in to MAP",
                   "If you forgot your password, use “Forgotten password” on the sign-in page."),
    },
}


def _message(type_: str, u, lien: str):
    """(sujet, texte, html) d'un e-mail de compte, dans la langue de la personne."""
    langue = u["langue"] if u["langue"] in MESSAGES else "fr"
    sujet, titre, texte, corps, bouton, pied = MESSAGES[langue][type_]
    return sujet, texte.format(lien=lien), courriel.gabarit(titre, corps, (bouton, lien), pied, langue=langue)


def _message_confirmation(cx, u):
    """(sujet, texte, html) du message avec le lien d'activation du compte."""
    return _message("confirmation", u, f"{url_site()}/api/compte/confirmer?jeton={creer_jeton(cx, u['id'], 'confirmation')}")


def _message_reinitialisation(cx, u):
    """(sujet, texte, html) du message avec le lien pour choisir un nouveau mot de passe."""
    return _message("reinitialisation", u, f"{url_site()}/connexion?jeton={creer_jeton(cx, u['id'], 'reinitialisation')}")


def activer(cx, u):
    """Active le compte et prévient la personne par e-mail, une seule fois (le lien peut être ouvert plusieurs fois)."""
    if u["confirme"]:
        return
    cx.execute("UPDATE utilisateurs SET confirme = 1 WHERE id = ?", (u["id"],))
    cx.commit()
    courriel.envoyer([u["email"]], *_message("active", u, f"{url_site()}/connexion"), journal=cx, type_="compte_active")


def _envoyer_confirmation(cx, u):
    # envoi immédiat, comme depuis l'administration : les envois en tâche de fond n'arrivaient pas en production
    courriel.envoyer([u["email"]], *_message_confirmation(cx, u), journal=cx, type_="activation")


@routeur.post("/api/compte/inscription", tags=["compte"], summary="Créer un compte (confirmation par e-mail)")
def inscription(saisie: Identifiants, cx=Depends(connexion_ecriture)):
    email = normaliser_email(saisie.email)
    if not autorisee(cx, email):
        d = domaines()
        raise HTTPException(403, "Adresse non autorisée. MAP est réservé aux adresses "
                                 + (" ou ".join("@" + x for x in d) + " " if d else "")
                                 + "et aux adresses autorisées par un administrateur.")
    valider_mdp(saisie.mot_de_passe)
    message = {"message": f"Un e-mail de confirmation a été envoyé à {email}. "
                          "Ouvrez le lien qu'il contient pour activer votre compte."}
    u = cx.execute("SELECT * FROM utilisateurs WHERE email = ?", (email,)).fetchone()
    if u and u["confirme"]:
        return message   # même réponse : ne révèle pas qui a déjà un compte
    if u:
        cx.execute("UPDATE utilisateurs SET mdp_hash = ?, langue = COALESCE(?, langue) WHERE id = ?",
                   (hacher_mdp(saisie.mot_de_passe), saisie.langue, u["id"]))
    else:
        cx.execute("INSERT INTO utilisateurs (email, mdp_hash, cree, langue) VALUES (?, ?, ?, ?)",
                   (email, hacher_mdp(saisie.mot_de_passe), _iso(), saisie.langue))
    cx.commit()
    _envoyer_confirmation(cx, cx.execute("SELECT * FROM utilisateurs WHERE email = ?", (email,)).fetchone())
    return message


@routeur.get("/api/compte/confirmer", tags=["compte"], summary="Lien de confirmation reçu par e-mail")
def confirmer(jeton: str = "", cx=Depends(connexion_ecriture)):
    # Les messageries (anti-hameçonnage) ouvrent souvent les liens avant la personne : le lien reste donc
    # valable jusqu'à expiration (activer deux fois ne change rien) et n'ouvre pas de session, sinon
    # n'importe qui possédant le lien serait connecté. On se connecte ensuite avec son mot de passe.
    u = utiliser_jeton(cx, jeton, "confirmation", consommer=False)
    if not u:
        return RedirectResponse("/connexion?erreur=lien", 303)
    activer(cx, u)
    return RedirectResponse("/connexion?confirme=1", 303)


@routeur.post("/api/compte/connexion", tags=["compte"], summary="Se connecter")
def connexion(saisie: Identifiants, request: Request, response: Response, cx=Depends(connexion_ecriture)):
    email = (saisie.email or "").strip().lower().translate(TIRETS)
    if _trop_d_echecs(email):
        raise HTTPException(429, "Trop d'essais. Réessayez dans 15 minutes ou utilisez « Mot de passe oublié ».")
    u = cx.execute("SELECT * FROM utilisateurs WHERE email = ?", (email,)).fetchone()
    if not u or not verifier_mdp(saisie.mot_de_passe, u["mdp_hash"]):
        _noter_echec(email)
        raise HTTPException(401, "Adresse ou mot de passe incorrect.")
    if not autorisee(cx, email):
        raise HTTPException(403, "Cette adresse n'a plus accès à MAP. Contactez un administrateur.")
    if not u["confirme"]:
        _envoyer_confirmation(cx, u)
        raise HTTPException(403, "Adresse pas encore confirmée : un nouvel e-mail de confirmation vient d'être envoyé.")
    ouvrir_session(cx, request, response, u["id"])
    return {"email": u["email"], "admin": est_admin(u)}


@routeur.post("/api/compte/deconnexion", tags=["compte"], status_code=204, summary="Se déconnecter")
def deconnexion(request: Request, response: Response, cx=Depends(connexion_ecriture)):
    if request.cookies.get(COOKIE):
        cx.execute("DELETE FROM sessions WHERE jeton_hash = ?", (_h(request.cookies[COOKIE]),))
        cx.commit()
    response.delete_cookie(COOKIE, path="/")


@routeur.post("/api/compte/oubli", tags=["compte"], summary="Recevoir un lien pour changer de mot de passe")
def oubli(saisie: Adresse, cx=Depends(connexion_ecriture)):
    email = normaliser_email(saisie.email)
    u = cx.execute("SELECT * FROM utilisateurs WHERE email = ?", (email,)).fetchone()
    if u and autorisee(cx, email):
        courriel.envoyer([email], *_message_reinitialisation(cx, u), journal=cx, type_="mot_de_passe")
    return {"message": f"Si un compte existe pour {email}, un e-mail avec un lien vient de lui être envoyé."}


@routeur.post("/api/compte/reinitialiser", tags=["compte"], summary="Choisir un nouveau mot de passe")
def reinitialiser(saisie: Reinitialisation, request: Request, response: Response, cx=Depends(connexion_ecriture)):
    valider_mdp(saisie.mot_de_passe)
    u = utiliser_jeton(cx, saisie.jeton, "reinitialisation")
    if not u:
        raise HTTPException(400, "Lien expiré ou déjà utilisé : demandez-en un nouveau.")
    # le lien reçu prouve l'adresse ; les anciennes sessions sont fermées
    cx.execute("UPDATE utilisateurs SET mdp_hash = ?, confirme = 1 WHERE id = ?",
               (hacher_mdp(saisie.mot_de_passe), u["id"]))
    cx.execute("DELETE FROM sessions WHERE utilisateur_id = ?", (u["id"],))
    ouvrir_session(cx, request, response, u["id"])
    return {"email": u["email"], "admin": est_admin(u)}


# ---------------------------------------------------------------------------
# Mon compte
# ---------------------------------------------------------------------------
class Preferences(BaseModel):
    recoit_synthese: Optional[bool] = None
    recoit_hebdo: Optional[bool] = None
    zones: Optional[list[str]] = None      # codes ; liste vide = toutes
    themes: Optional[list[str]] = None
    tuto_vu: Optional[bool] = None
    langue: Optional[str] = Field(None, pattern="^(fr|en)$")


def _compte(u) -> dict:
    return {"email": u["email"], "admin": est_admin(u), "recoit_synthese": bool(u["recoit_synthese"]),
            "recoit_hebdo": bool(u["recoit_hebdo"]),
            "zones": [z for z in u["zones"].split(",") if z], "themes": [t for t in u["themes"].split(",") if t],
            "tuto_vu": bool(u["tuto_vu"]), "langue": u["langue"]}


@routeur.get("/api/compte", tags=["compte"], summary="Utilisateur connecté (compte aussi la visite)")
def mon_compte(u=Depends(utilisateur), cx=Depends(connexion_ecriture)):
    noter_visite(cx, u)
    return _compte(u)


@routeur.patch("/api/compte", tags=["compte"],
               summary="Synthèses reçues par e-mail (quotidienne, hebdomadaire) et zones/thèmes choisis")
def preferences(p: Preferences, u=Depends(utilisateur), cx=Depends(connexion_ecriture)):
    for codes, ref in ((p.zones, base.ZONES), (p.themes, base.THEMES)):
        if codes and any(c not in ref for c in codes):
            raise HTTPException(422, f"Code inconnu. Codes valides : {', '.join(ref)}")
    valeurs = {"recoit_synthese": None if p.recoit_synthese is None else int(p.recoit_synthese),
               "recoit_hebdo": None if p.recoit_hebdo is None else int(p.recoit_hebdo),
               "zones": None if p.zones is None else ",".join(p.zones),
               "themes": None if p.themes is None else ",".join(p.themes),
               "tuto_vu": None if p.tuto_vu is None else int(p.tuto_vu), "langue": p.langue}
    for colonne, v in valeurs.items():   # noms de colonnes fixes ci-dessus, jamais issus de la requête
        if v is not None:
            cx.execute(f"UPDATE utilisateurs SET {colonne} = ? WHERE id = ?", (v, u["id"]))
    cx.commit()
    return _compte(cx.execute("SELECT * FROM utilisateurs WHERE id = ?", (u["id"],)).fetchone())


@routeur.delete("/api/compte", tags=["compte"], summary="Supprimer son compte et ses données (droit à l'effacement)")
def supprimer_mon_compte(request: Request, u=Depends(utilisateur), cx=Depends(connexion_ecriture)):
    if u["email"] == admin_par_defaut():
        raise HTTPException(422, "L'administrateur par défaut (MAP_ADMIN_EMAIL) ne peut pas supprimer son compte.")
    cx.execute("DELETE FROM utilisateurs WHERE id = ?", (u["id"],))   # sessions, liens et visites suivent (cascade)
    cx.commit()
    reponse = JSONResponse({"supprime": True})
    reponse.delete_cookie(COOKIE, path="/", secure=request.url.scheme == "https"
                          or request.headers.get("x-forwarded-proto") == "https", httponly=True, samesite="lax")
    return reponse


# ---------------------------------------------------------------------------
# Administration des comptes et statistiques de visites
# ---------------------------------------------------------------------------
class Role(BaseModel):
    admin: bool


@routeur.get("/api/admin/utilisateurs", tags=["administration"], summary="Comptes et adresses autorisées")
def lister(_=Depends(administrateur), cx=Depends(connexion_ecriture)):
    depuis = _iso(-timedelta(days=30))
    comptes = [{**dict(r), "confirme": bool(r["confirme"]), "recoit_synthese": bool(r["recoit_synthese"]),
                "recoit_hebdo": bool(r["recoit_hebdo"]),
                "admin": est_admin(r), "defaut": r["email"] == admin_par_defaut()}
               for r in cx.execute(
                   """SELECT u.id, u.email, u.confirme, u.admin, u.recoit_synthese, u.recoit_hebdo, u.cree, u.derniere_visite,
                             (SELECT COUNT(*) FROM visites v WHERE v.utilisateur_id = u.id AND v.date >= ?) AS visites_30j
                      FROM utilisateurs u ORDER BY u.derniere_visite IS NULL, u.derniere_visite DESC""", (depuis,))]
    for c in comptes:
        c.pop("mdp_hash", None)
    return {"admin_defaut": admin_par_defaut(), "domaines": domaines(), "utilisateurs": comptes,
            "adresses": [dict(r) for r in cx.execute("SELECT * FROM adresses_autorisees ORDER BY email")]}


@routeur.patch("/api/admin/utilisateurs/{utilisateur_id}", tags=["administration"],
               summary="Nommer ou retirer un administrateur")
def changer_role(utilisateur_id: int, r: Role, _=Depends(administrateur), cx=Depends(connexion_ecriture)):
    u = cx.execute("SELECT * FROM utilisateurs WHERE id = ?", (utilisateur_id,)).fetchone()
    if not u:
        raise HTTPException(404, "Compte introuvable.")
    if u["email"] == admin_par_defaut():
        raise HTTPException(422, "L'administrateur par défaut (MAP_ADMIN_EMAIL) le reste toujours.")
    cx.execute("UPDATE utilisateurs SET admin = ? WHERE id = ?", (int(r.admin), utilisateur_id))
    cx.commit()
    return {"id": utilisateur_id, "admin": r.admin}


@routeur.get("/api/admin/envois", tags=["administration"], summary="Journal des e-mails envoyés")
def journal_envois(jours: int = Query(7, ge=1, le=90), statut: str = Query("", pattern="^(|envoye|filtre|echec)$"),
                   email: str = "", _=Depends(administrateur), cx=Depends(connexion_ecriture)):
    depuis = _iso(-timedelta(days=jours))
    clauses, params = ["date >= ?"], [depuis]
    if statut:
        clauses.append("statut = ?")
        params.append(statut)
    if email.strip():
        clauses.append("email LIKE ?")
        params.append(f"%{email.strip().lower()}%")
    where = " AND ".join(clauses)
    compteurs = dict.fromkeys(("envoye", "filtre", "echec"), 0)
    compteurs.update({r[0]: r[1] for r in cx.execute(
        "SELECT statut, COUNT(*) FROM envois WHERE date >= ? GROUP BY statut", (depuis,))})
    envois = [dict(r) for r in cx.execute(
        f"SELECT date, email, type, sujet, statut, erreur FROM envois WHERE {where} ORDER BY date DESC LIMIT 300", params)]
    return {"compteurs": compteurs, "envois": envois}


@routeur.get("/api/admin/quota", tags=["administration"],
             summary="Destinataires acceptés par le serveur d'envoi sur les dernières 24 heures, et sa limite")
def quota_envois(_=Depends(administrateur), cx=Depends(connexion_ecriture)):
    depuis = _iso(-timedelta(hours=24))   # la table ne garde que 24 h ; le filtre couvre le temps depuis le dernier envoi
    total = cx.execute("SELECT COUNT(*) FROM quota_envois WHERE date >= ?", (depuis,)).fetchone()[0]
    par_date = [dict(r) for r in cx.execute(
        "SELECT date, COUNT(*) AS nb FROM quota_envois WHERE date >= ? GROUP BY date ORDER BY date", (depuis,))]
    return {"limite": int(os.environ.get("SMTP_LIMITE") or 500), "total": total, "envois": par_date}


@routeur.post("/api/admin/utilisateurs/{utilisateur_id}/lien", tags=["administration"],
              summary="Renvoyer le lien d'activation (compte non confirmé) ou de mot de passe (compte confirmé)")
def renvoyer_lien(utilisateur_id: int, _=Depends(administrateur), cx=Depends(connexion_ecriture)):
    u = cx.execute("SELECT * FROM utilisateurs WHERE id = ?", (utilisateur_id,)).fetchone()
    if not u:
        raise HTTPException(404, "Compte introuvable.")
    if not courriel.actif():
        raise HTTPException(503, "Envoi d'e-mails non configuré (SMTP_HOST vide dans le .env).")
    message = _message_reinitialisation(cx, u) if u["confirme"] else _message_confirmation(cx, u)
    # envoi immédiat (pas en tâche de fond) : l'administrateur sait tout de suite si l'envoi a échoué
    if not courriel.envoyer([u["email"]], *message, journal=cx,
                            type_="mot_de_passe" if u["confirme"] else "activation"):
        raise HTTPException(502, "L'envoi a échoué : voir les journaux du site (réglages SMTP_* du .env).")
    return {"message": ("Lien pour choisir un mot de passe" if u["confirme"] else "Lien d'activation")
            + f" envoyé à {u['email']}."}


@routeur.post("/api/admin/utilisateurs/{utilisateur_id}/confirmer", tags=["administration"],
              summary="Activer un compte sans le lien reçu par e-mail")
def confirmer_compte(utilisateur_id: int, _=Depends(administrateur), cx=Depends(connexion_ecriture)):
    u = cx.execute("SELECT * FROM utilisateurs WHERE id = ?", (utilisateur_id,)).fetchone()
    if not u:
        raise HTTPException(404, "Compte introuvable.")
    cx.execute("DELETE FROM jetons WHERE utilisateur_id = ? AND type = 'confirmation'", (utilisateur_id,))   # liens devenus inutiles
    cx.commit()
    activer(cx, u)
    return {"message": f"Compte {u['email']} activé : la personne en est prévenue par e-mail et peut se connecter "
                       "avec son mot de passe."}


@routeur.delete("/api/admin/utilisateurs/{utilisateur_id}", tags=["administration"], status_code=204,
                summary="Supprimer un compte")
def supprimer(utilisateur_id: int, moi=Depends(administrateur), cx=Depends(connexion_ecriture)):
    u = cx.execute("SELECT * FROM utilisateurs WHERE id = ?", (utilisateur_id,)).fetchone()
    if not u:
        raise HTTPException(404, "Compte introuvable.")
    if u["email"] == admin_par_defaut() or u["id"] == moi["id"]:
        raise HTTPException(422, "Impossible de supprimer l'administrateur par défaut ou son propre compte.")
    cx.execute("DELETE FROM utilisateurs WHERE id = ?", (utilisateur_id,))   # sessions et visites en cascade
    cx.commit()


@routeur.post("/api/admin/adresses", tags=["administration"], status_code=201,
              summary="Autoriser une adresse hors domaine de l'École")
def autoriser(a: Adresse, moi=Depends(administrateur), cx=Depends(connexion_ecriture)):
    email = normaliser_email(a.email)
    cx.execute("INSERT OR IGNORE INTO adresses_autorisees VALUES (?, ?, ?)", (email, moi["email"], _iso()))
    cx.commit()
    return {"email": email}


@routeur.delete("/api/admin/adresses/{email}", tags=["administration"], status_code=204,
                summary="Retirer une adresse autorisée (son compte perd l'accès)")
def retirer(email: str, _=Depends(administrateur), cx=Depends(connexion_ecriture)):
    cx.execute("DELETE FROM adresses_autorisees WHERE email = ?", (email.strip().lower(),))
    cx.commit()


@routeur.get("/api/admin/visites", tags=["administration"],
             summary="Dates des visites (regroupées par heure et par jour dans le navigateur)")
def visites(jours: int = Query(90, ge=1, le=365), _=Depends(administrateur), cx=Depends(connexion_ecriture)):
    # les dates restent en UTC : le navigateur les convertit à l'heure locale avant de les regrouper
    return {"jours": jours, "visites": [r[0] for r in cx.execute(
        "SELECT date FROM visites WHERE date >= ? ORDER BY date", (_iso(-timedelta(days=jours)),))]}
