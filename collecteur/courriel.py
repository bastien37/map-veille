"""
MAP – Envoi d'e-mails par SMTP (confirmation d'inscription, mot de passe oublié, synthèse quotidienne).
Même fonctionnement et mêmes variables que Petit bout. Désactivé tant que SMTP_HOST est vide.

Variables du .env :
    SMTP_HOST      serveur d'envoi ; Alwaysdata : smtp-NOM.alwaysdata.net (vide : e-mails affichés dans la console)
    SMTP_PORT      587 par défaut
    SMTP_SECURITY  starttls (défaut), ssl ou none
    SMTP_USER      vide : envoi sans authentification (cas d'Alwaysdata pour un site ou une tâche hébergés chez eux)
    SMTP_PASSWORD  mot de passe de SMTP_USER
    SMTP_FROM      expéditeur, ex. « MAP <ne-pas-repondre@NOM.alwaysdata.net> » ; obligatoire si SMTP_USER est vide
"""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

log = logging.getLogger("map.courriel")


def actif() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


def envoyer(destinataires, sujet: str, texte: str) -> int:
    """Envoie un message à chaque destinataire (personne ne voit les autres adresses).
    Ne lève pas d'erreur : un échec est noté dans les journaux. Renvoie le nombre de messages envoyés."""
    destinataires = list(destinataires)
    if not destinataires:
        return 0
    if not actif():   # développement : pas de serveur d'envoi, on montre le message
        for d in destinataires:
            print(f"--- e-mail non envoyé (SMTP_HOST vide) ---\nÀ : {d}\nObjet : {sujet}\n\n{texte}\n---")
        return 0
    hote, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or 587)
    securite = (os.environ.get("SMTP_SECURITY") or "starttls").lower()
    utilisateur, mdp = os.environ.get("SMTP_USER", ""), os.environ.get("SMTP_PASSWORD", "")
    expediteur = os.environ.get("SMTP_FROM") or utilisateur
    if not expediteur:
        log.error("Envoi de l'e-mail impossible : SMTP_FROM (ou SMTP_USER) est vide dans le .env")
        return 0
    domaine = parseaddr(expediteur)[1].split("@")[-1] or "map"
    envoyes = 0
    try:
        contexte = ssl.create_default_context()
        serveur = (smtplib.SMTP_SSL(hote, port, context=contexte, timeout=20) if securite == "ssl"
                   else smtplib.SMTP(hote, port, timeout=20))
        with serveur:
            if securite == "starttls":
                serveur.starttls(context=contexte)
            if utilisateur:
                serveur.login(utilisateur, mdp)
            for d in destinataires:
                m = EmailMessage()
                m["From"], m["To"], m["Subject"] = expediteur, d, sujet
                m["Message-ID"] = make_msgid(domain=domaine)   # sans lui, des messageries classent en spam
                m.set_content(texte)
                serveur.send_message(m)
                envoyes += 1
    except (OSError, smtplib.SMTPException):
        log.exception("Envoi de l'e-mail impossible (vérifiez SMTP_* dans le .env)")
    return envoyes
