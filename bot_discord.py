"""
Bot Discord AvisFoot.

Pour l'instant : il construit le serveur Discord (rôles, catégories, salons, permissions, messages
d'accueil) et gère les boutons de rôles de #choisir-ses-rôles.
La construction se refait à chaque démarrage sans rien casser : ce qui existe déjà (même nom) est
gardé et ses permissions sont remises comme prévu ; ce qui manque est créé.

Token : token_discord.txt (jamais sur GitHub) ou variable DISCORD_TOKEN.
Serveur : le seul serveur où le bot est invité, ou DISCORD_SERVEUR (id) s'il y en a plusieurs.
"""
import asyncio
import json
import os
from datetime import datetime

import discord

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ETAT = os.path.join(DOSSIER, "etat_discord.json")
NOM = "AvisFoot"


def log(*a):
    print(datetime.now().strftime("%d/%m %H:%M:%S"), *a, flush=True)


def lire_token():
    t = os.environ.get("DISCORD_TOKEN", "").strip()
    f = os.path.join(DOSSIER, "token_discord.txt")
    if not t and os.path.exists(f):
        t = open(f, encoding="utf-8").read().strip()
    return t


def charger_etat():
    try:
        with open(F_ETAT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def sauver_etat(e):
    with open(F_ETAT + ".tmp", "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.replace(F_ETAT + ".tmp", F_ETAT)


P = discord.Permissions
C = discord.Colour

# ------------------------------------------------------------------ plan du serveur
ROLES = [  # du plus haut au plus bas
    {"nom": "👑 Fondateur", "couleur": C.gold(), "perms": P(administrator=True), "separe": True},
    {"nom": "🛡️ Modérateur", "couleur": C.blue(), "separe": True,
     "perms": P(manage_messages=True, moderate_members=True, kick_members=True, mute_members=True,
                move_members=True, view_audit_log=True, manage_threads=True)},
    {"nom": "💎 VIP", "couleur": C.purple(), "perms": P.none(), "separe": True},
    {"nom": "🔔 Notif pronos", "couleur": C.default(), "perms": P.none(), "mention": True},
    {"nom": "📊 Notif résultats", "couleur": C.default(), "perms": P.none(), "mention": True},
]

# accès : "lecture" (tout le monde lit, seuls fondateurs / bot écrivent), "ecriture" (tout le monde écrit),
#         "vip_lecture", "vip_ecriture" (rôle VIP seulement), "staff" (fondateurs + modos)
PLAN = [
    ("📌 BIENVENUE", [
        ("👋・bienvenue", "lecture", "Bienvenue sur AvisFoot"),
        ("📜・règlement", "lecture", "Les règles du serveur"),
        ("📢・annonces", "lecture", "Les nouveautés d'AvisFoot"),
        ("🔔・choisir-ses-rôles", "lecture", "Choisis tes notifications"),
        ("⚠️・jeu-responsable", "lecture", "Parier comporte des risques : aide et contacts"),
    ]),
    ("⚽ PRONOS", [
        ("🎯・pronos-du-jour", "lecture", "Les pronos AvisFoot du jour"),
        ("🔥・paris-audacieux", "lecture", "Paris plus risqués, chacun avec un argument"),
        ("✅・résultats", "lecture", "Résultats des pronos, à la fin de chaque match"),
        ("📊・bilans", "lecture", "Bilans des soirées et des semaines"),
    ]),
    ("💎 VIP", [
        ("💎・pronos-vip", "vip_lecture", "Pronos réservés aux VIP"),
        ("💬・discussion-vip", "vip_ecriture", "Entre VIP"),
    ]),
    ("💬 COMMUNAUTÉ", [
        ("💬・discussion-générale", "ecriture", "On parle foot"),
        ("⚽・avant-match", "ecriture", "Compos, absents, vos avis avant les matchs"),
        ("🧾・vos-tickets", "ecriture", "Partagez vos tickets"),
        ("💡・suggestions", "ecriture", "Vos idées pour AvisFoot"),
        ("🔊 Match en direct", "vocal", None),
        ("🔊 Discussion", "vocal", None),
    ]),
    ("🛠️ STAFF", [
        ("🛡️・staff", "staff", "Entre fondateurs et modos"),
        ("🤖・logs-bot", "staff", "Journal du bot"),
    ]),
]

MESSAGES = {
    "👋・bienvenue": (
        "## ⚽ Bienvenue sur AvisFoot !\n\n"
        "Ici, on partage nos **analyses et pronos foot** : les pronos du jour, des paris plus audacieux "
        "avec leurs arguments, et les résultats à la fin de chaque match.\n\n"
        "📜 Lis le <#règlement>\n🔔 Choisis tes notifications dans <#choisir-ses-rôles>\n"
        "🎯 Les pronos sont dans <#pronos-du-jour>\n\n"
        "⚠️ **Aucun pari n'est sûr.** Ne mise jamais plus que ce que tu peux te permettre de perdre. "
        "Serveur réservé aux **18 ans et plus**."),
    "📜・règlement": (
        "## 📜 Règlement d'AvisFoot\n\n"
        "**1.** Respect de tout le monde : pas d'insultes, de racisme, de harcèlement.\n"
        "**2.** Pas de spam ni de pub (autres serveurs, liens d'affiliation, codes promo) sans accord du staff.\n"
        "**3.** Pas de vente ou d'achat de pronos, pas de « pronos garantis » : ça n'existe pas.\n"
        "**4.** Restez dans le thème de chaque salon.\n"
        "**5.** Serveur réservé aux **18 ans et plus**. Les jeux d'argent sont interdits aux mineurs.\n"
        "**6.** Nos pronos sont des **avis**, pas des certitudes : chacun est responsable de ses mises.\n\n"
        "Le staff peut supprimer un message ou exclure un membre qui ne respecte pas ces règles."),
    "⚠️・jeu-responsable": (
        "## ⚠️ Jouer reste un jeu\n\n"
        "• Aucun pari n'est sûr : même un prono à 80 % perd 1 fois sur 5.\n"
        "• Fixe-toi un budget et ne le dépasse pas. Ne cherche jamais à « te refaire » après une perte.\n"
        "• Ne mise pas l'argent du loyer, des courses ou des factures.\n\n"
        "Si le jeu devient un problème pour toi ou un proche : **Joueurs Info Service**, "
        "**09 74 75 13 13** (anonyme, non surtaxé, 7 j/7 de 8 h à 2 h) ou "
        "<https://www.joueurs-info-service.fr>.\n"
        "Tu peux aussi demander ton interdiction de jeux auprès de l'ANJ."),
    "📢・annonces": "## 📢 Annonces\n\nLes nouveautés d'AvisFoot seront publiées ici.",
}


def droits(acces, g, roles, moi):
    """Permissions d'un salon selon son type d'accès."""
    tous = g.default_role
    vip, modo = roles["💎 VIP"], roles["🛡️ Modérateur"]
    lire = discord.PermissionOverwrite(view_channel=True, read_message_history=True)
    bot = discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, attach_files=True,
                                      manage_messages=True, read_message_history=True, connect=True)
    o = {moi: bot}
    if acces == "lecture":
        o[tous] = discord.PermissionOverwrite(view_channel=True, send_messages=False, add_reactions=True,
                                              create_public_threads=False, create_private_threads=False)
    elif acces == "ecriture":
        o[tous] = discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True,
                                              embed_links=True, add_reactions=True)
    elif acces == "vocal":
        o[tous] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True, stream=True)
    elif acces in ("vip_lecture", "vip_ecriture"):
        o[tous] = discord.PermissionOverwrite(view_channel=False)
        o[vip] = discord.PermissionOverwrite(view_channel=True, read_message_history=True, add_reactions=True,
                                             send_messages=acces == "vip_ecriture", attach_files=acces == "vip_ecriture")
        o[modo] = lire
    elif acces == "staff":
        o[tous] = discord.PermissionOverwrite(view_channel=False)
        o[modo] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    return o


def cat_droits(nom_cat, g, roles, moi):
    if nom_cat == "💎 VIP":
        return droits("vip_lecture", g, roles, moi)
    if nom_cat == "🛠️ STAFF":
        return droits("staff", g, roles, moi)
    return {g.default_role: discord.PermissionOverwrite(view_channel=True), moi: discord.PermissionOverwrite(view_channel=True)}


# salons renommés : l'ancien salon est renommé (pas de doublon), son message est gardé
ANCIENS_NOMS = {"🛟・jeu-responsable": "⚠️・jeu-responsable"}

# ------------------------------------------------------------------ boutons de rôles
class BoutonsRoles(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)  # boutons permanents (marchent aussi après un redémarrage)

    async def basculer(self, inter, nom_role):
        role = discord.utils.get(inter.guild.roles, name=nom_role)
        if not role:
            return await inter.response.send_message("Rôle introuvable, préviens le staff.", ephemeral=True)
        if role in inter.user.roles:
            await inter.user.remove_roles(role, reason="Choix du membre")
            await inter.response.send_message(f"Rôle {role.name} retiré.", ephemeral=True)
        else:
            await inter.user.add_roles(role, reason="Choix du membre")
            await inter.response.send_message(f"Rôle {role.name} ajouté ✅", ephemeral=True)

    @discord.ui.button(label="Notif pronos", emoji="🔔", style=discord.ButtonStyle.primary, custom_id="avisfoot:notif_pronos")
    async def pronos(self, inter, bouton):
        await self.basculer(inter, "🔔 Notif pronos")

    @discord.ui.button(label="Notif résultats", emoji="📊", style=discord.ButtonStyle.secondary, custom_id="avisfoot:notif_resultats")
    async def resultats(self, inter, bouton):
        await self.basculer(inter, "📊 Notif résultats")


# ------------------------------------------------------------------ construction
async def construire(g: discord.Guild, etat):
    log(f"Construction du serveur « {g.name} » ({g.id})")
    moi = g.me
    # 0) serveur neuf : on enlève les salons par défaut de Discord (et seulement eux)
    defauts = {"général", "general", "Général", "General", "Salons textuels", "Salons vocaux", "Text Channels", "Voice Channels"}
    if not etat.get("construit") and all(c.name in defauts for c in g.channels):
        for c in g.channels:
            await c.delete(reason="Serveur neuf : salons par défaut remplacés par ceux d'AvisFoot")
    if g.name != NOM and not etat.get("construit"):
        try:
            await g.edit(name=NOM, reason="Nom du serveur")
        except discord.HTTPException:
            pass

    for ancien, nouveau in ANCIENS_NOMS.items():
        c = discord.utils.get(g.channels, name=ancien)
        if c and not discord.utils.get(g.channels, name=nouveau):
            await c.edit(name=nouveau)
            log("  salon renommé :", ancien, "->", nouveau)
        if ancien in etat.get("messages", {}):
            etat["messages"].setdefault(nouveau, etat["messages"].pop(ancien))

    # 1) rôles (créés sous le rôle du bot, du plus haut au plus bas)
    roles = {}
    for r in ROLES:
        role = discord.utils.get(g.roles, name=r["nom"])
        if not role:
            role = await g.create_role(name=r["nom"], colour=r["couleur"], permissions=r["perms"],
                                       hoist=r.get("separe", False), mentionable=r.get("mention", False),
                                       reason="Rôles AvisFoot")
            log("  rôle créé :", r["nom"])
        roles[r["nom"]] = role
    haut = moi.top_role.position
    try:
        await g.edit_role_positions({roles[r["nom"]]: max(1, haut - 1 - i) for i, r in enumerate(ROLES)})
    except discord.HTTPException as ex:
        log("  ordre des rôles non modifié :", ex)
    # le propriétaire du serveur reçoit 👑 Fondateur
    try:
        prop = g.owner or await g.fetch_member(g.owner_id)
        if roles["👑 Fondateur"] not in prop.roles:
            await prop.add_roles(roles["👑 Fondateur"], reason="Propriétaire du serveur")
    except discord.HTTPException as ex:
        log("  rôle Fondateur non donné au propriétaire :", ex)

    # 2) catégories et salons
    salons = {}
    for pos_cat, (nom_cat, liste) in enumerate(PLAN):
        cat = discord.utils.get(g.categories, name=nom_cat)
        ow = cat_droits(nom_cat, g, roles, moi)
        if not cat:
            cat = await g.create_category(nom_cat, overwrites=ow, position=pos_cat, reason="Salons AvisFoot")
            log("  catégorie créée :", nom_cat)
        else:
            await cat.edit(overwrites=ow, position=pos_cat)
        for pos, (nom, acces, sujet) in enumerate(liste):
            ow = droits(acces, g, roles, moi)
            if acces == "vocal":
                c = discord.utils.get(g.voice_channels, name=nom)
                if not c:
                    c = await g.create_voice_channel(nom, category=cat, overwrites=ow, position=pos, reason="Salons AvisFoot")
                    log("  salon vocal créé :", nom)
                else:
                    await c.edit(category=cat, overwrites=ow, position=pos)
            else:
                c = discord.utils.get(g.text_channels, name=nom)
                if not c:
                    c = await g.create_text_channel(nom, category=cat, overwrites=ow, topic=sujet, position=pos,
                                                    reason="Salons AvisFoot")
                    log("  salon créé :", nom)
                else:
                    await c.edit(category=cat, overwrites=ow, topic=sujet, position=pos)
            salons[nom] = c

    # 3) messages d'accueil (une seule fois ; mis à jour s'ils existent déjà)
    msgs = etat.setdefault("messages", {})
    lien = lambda t: t.replace("<#règlement>", salons["📜・règlement"].mention) \
        .replace("<#choisir-ses-rôles>", salons["🔔・choisir-ses-rôles"].mention) \
        .replace("<#pronos-du-jour>", salons["🎯・pronos-du-jour"].mention)
    contenus = {k: (lien(v), None) for k, v in MESSAGES.items()}
    contenus["🔔・choisir-ses-rôles"] = (
        "## 🔔 Tes notifications\n\nAppuie sur un bouton pour recevoir (ou ne plus recevoir) une mention :\n"
        "🔔 **Notif pronos** : quand les pronos du jour sont publiés\n"
        "📊 **Notif résultats** : quand les résultats tombent\n\nRe-appuie pour enlever le rôle.", BoutonsRoles())
    for nom, (texte, vue) in contenus.items():
        c = salons[nom]
        m = None
        if msgs.get(nom):
            try:
                m = await c.fetch_message(msgs[nom])
                await m.edit(content=texte, view=vue)
            except discord.HTTPException:
                m = None
        if not m:
            m = await c.send(texte, view=vue, suppress_embeds=True)
            log("  message publié dans", nom)
        msgs[nom] = m.id
    etat["construit"] = True
    etat["serveur"] = g.id
    etat["salons"] = {k: v.id for k, v in salons.items()}
    sauver_etat(etat)
    log("Serveur prêt ✅")
    try:
        await salons["🤖・logs-bot"].send(f"✅ Serveur vérifié et mis à jour ({datetime.now():%d/%m %H:%M}).")
    except discord.HTTPException:
        pass


class Bot(discord.Client):
    def __init__(self):
        it = discord.Intents.default()
        it.members = False
        super().__init__(intents=it)
        self.fait = False

    async def setup_hook(self):
        self.add_view(BoutonsRoles())

    async def on_ready(self):
        log(f"Connecté : {self.user} — serveurs : {[g.name for g in self.guilds]}")
        if self.fait:
            return
        self.fait = True
        voulu = os.environ.get("DISCORD_SERVEUR", "").strip()
        gs = [g for g in self.guilds if not voulu or str(g.id) == voulu]
        if len(gs) != 1:
            log("⚠️ Invite le bot sur UN serveur (ou mets DISCORD_SERVEUR=<id>). Serveurs vus :",
                [(g.name, g.id) for g in self.guilds])
            return
        try:
            await construire(gs[0], charger_etat())
        except discord.Forbidden as ex:
            log("❌ Il manque des droits au bot (réinvite-le avec le droit Administrateur) :", ex)
        except Exception as ex:
            log("❌ Construction interrompue :", repr(ex))

    async def on_guild_join(self, g):
        log("Ajouté au serveur", g.name)
        self.fait = False
        await self.on_ready()


if __name__ == "__main__":
    t = lire_token()
    if not t:
        raise SystemExit("token_discord.txt manquant")
    Bot().run(t, log_handler=None)
