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
import html
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
from pathlib import Path

log = logging.getLogger("map.courriel")
LOGO = Path(__file__).resolve().parent.parent / "site" / "logo-eae.png"
BLEU, TEXTE, GRIS = "#000091", "#161616", "#666666"   # couleurs du DSFR


def gabarit(titre: str, contenu: str, bouton: tuple = None, pied: str = "") -> str:
    """Mise en page HTML commune des e-mails (tableaux et styles en ligne : seules formes bien rendues
    par les messageries). contenu : HTML déjà échappé ; bouton : (texte, lien)."""
    lien_bouton = (f'<p style="margin:28px 0 8px"><a href="{html.escape(bouton[1])}" style="background:{BLEU};color:#ffffff;'
                   f'text-decoration:none;padding:12px 22px;font-weight:bold;display:inline-block">{html.escape(bouton[0])}</a></p>'
                   if bouton else "")
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(titre)}</title></head>
<body style="margin:0;padding:0;background:#f6f6f6;font-family:Arial,Helvetica,sans-serif;color:{TEXTE}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f6f6f6"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border-top:4px solid {BLEU}">
<tr><td style="padding:20px 28px;border-bottom:1px solid #dddddd">
  <table role="presentation" cellpadding="0" cellspacing="0"><tr>
    <td style="padding-right:16px"><img src="cid:logo-eae" width="130" alt="École de l'air et de l'espace" style="display:block;border:0"></td>
    <td style="font-size:20px;font-weight:bold;color:{TEXTE}">MAP<br><span style="font-size:13px;font-weight:normal;color:{GRIS}">Monitoring de l'Actualité Planétaire</span></td>
  </tr></table>
</td></tr>
<tr><td style="padding:28px 28px 8px;font-size:16px;line-height:1.55">
  <h1 style="font-size:22px;line-height:1.3;margin:0 0 18px;color:{TEXTE}">{html.escape(titre)}</h1>
  {contenu}{lien_bouton}
</td></tr>
<tr><td style="padding:18px 28px 24px;font-size:12px;line-height:1.5;color:{GRIS};border-top:1px solid #eeeeee">{pied}</td></tr>
</table></td></tr></table></body></html>"""


def synthese_html(texte: str) -> str:
    """Synthèse d'Albert (« ## Zone », « - [Thème] phrase ») en HTML pour l'e-mail, tout échappé."""
    sortie, liste = [], False
    for brut in texte.splitlines():
        l = brut.strip().replace("**", "")
        puce = re.match(r"^[-*•]\s+", l)
        if liste and not puce:
            sortie.append("</ul>")
            liste = False
        if not l:
            continue
        if l.startswith("#"):
            sortie.append(f'<h2 style="font-size:17px;margin:22px 0 6px;color:{BLEU}">{html.escape(l.lstrip("# "))}</h2>')
        elif puce:
            if not liste:
                sortie.append('<ul style="margin:0;padding-left:20px">')
                liste = True
            m = re.match(r"^\[([^\]]+)\]\s*(.*)$", l[puce.end():])
            etiquette = (f'<span style="background:#e8edff;color:{BLEU};font-size:11px;font-weight:bold;'
                         f'text-transform:uppercase;padding:1px 6px">{html.escape(m.group(1))}</span> ') if m else ""
            sortie.append(f'<li style="margin:0 0 6px">{etiquette}{html.escape(m.group(2) if m else l[puce.end():])}</li>')
        else:
            sortie.append(f'<p style="margin:0 0 12px">{html.escape(l)}</p>')
    return "".join(sortie) + ("</ul>" if liste else "")


def actif() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


def envoyer(destinataires, sujet: str, texte: str, html_: str = None) -> int:
    """Envoie un message à chaque destinataire (personne ne voit les autres adresses).
    Ne lève pas d'erreur : un échec est noté dans les journaux. Renvoie le nombre de messages envoyés.
    html_ : version mise en forme (voir gabarit()) ; le texte reste pour les messageries sans HTML."""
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
                if html_:
                    m.add_alternative(html_, subtype="html")
                    if "cid:logo-eae" in html_ and LOGO.exists():   # logo joint : pas d'image distante bloquée
                        m.get_payload()[1].add_related(LOGO.read_bytes(), "image", "png", cid="<logo-eae>")
                serveur.send_message(m)
                envoyes += 1
    except (OSError, smtplib.SMTPException):
        log.exception("Envoi de l'e-mail impossible (vérifiez SMTP_* dans le .env)")
    return envoyes
