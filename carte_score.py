"""
Carte du score (image PNG) jointe aux annonces de résultat du canal.
Utilise Pillow (installé par serveur/installer.sh via requirements.txt) et la police Inter (dossier polices/,
licence OFL). Sans Pillow, carte() renvoie None et le bot envoie le texte seul.
"""
import io
import os
import urllib.request

try:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
except Exception:  # pragma: no cover
    Image = None

ICI = os.path.dirname(os.path.abspath(__file__))
L, H = 1200, 675
FOND, FOND2 = (13, 19, 33), (24, 33, 54)
TEXTE, GRIS = (241, 245, 249), (148, 163, 184)
VERT, ROUGE, ORANGE = (34, 197, 94), (239, 68, 68), (245, 158, 11)
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def _police(nom, taille):
    try:
        return ImageFont.truetype(os.path.join(ICI, "polices", f"Inter-{nom}.otf"), taille)
    except Exception:
        return ImageFont.load_default(size=taille)


def _logo(url, cote):
    """Logo de l'équipe (ESPN), ou None."""
    if not url:
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=8) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGBA")
        im.thumbnail((cote, cote), Image.LANCZOS)
        return im
    except Exception:
        return None


def _ajuster(d, texte, nom, taille, largeur_max, mini=22):
    """Police la plus grande possible pour que le texte tienne dans largeur_max."""
    while taille > mini:
        f = _police(nom, taille)
        if d.textlength(texte, font=f) <= largeur_max:
            return f
        taille -= 2
    return _police(nom, mini)


def _initiales(nom):
    mots = [m for m in nom.replace("-", " ").split() if m[:1].isalnum()]
    return "".join(m[0] for m in mots[:3]).upper() or "?"


def carte(ligue, dom, ext, score, pari, resultat, cote=None, logos=(None, None)):
    """
    PNG (bytes) : compétition, deux équipes avec logos, score final, pari et verdict.
    resultat : "gagne", "perdu" ou "rembourse".
    """
    if Image is None:
        return None
    im = Image.new("RGB", (L, H), FOND)
    d = ImageDraw.Draw(im)
    # fond : dégradé vertical léger
    for y in range(H):
        t = y / H
        d.line([(0, y), (L, y)], fill=tuple(int(FOND[i] + (FOND2[i] - FOND[i]) * t) for i in range(3)))
    couleur = {"gagne": VERT, "perdu": ROUGE}.get(resultat, ORANGE)
    # halo de couleur derrière le score
    halo = Image.new("RGBA", (L, H), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse([L / 2 - 260, 120, L / 2 + 260, 420], fill=couleur + (70,))
    im.paste(halo.filter(ImageFilter.GaussianBlur(90)), (0, 0), halo.filter(ImageFilter.GaussianBlur(90)))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, L, 8], fill=couleur)

    # en-tête : compétition + « FIN DU MATCH »
    f = _police("Bold", 26)
    d.text((60, 44), (ligue or "Football").upper(), font=f, fill=GRIS)
    t = "FIN DU MATCH"
    d.text((L - 60 - d.textlength(t, font=f), 44), t, font=f, fill=GRIS)

    # équipes
    cx = {"dom": 250, "ext": L - 250}
    for cote_eq, nom, logo_url in (("dom", dom, logos[0]), ("ext", ext, logos[1])):
        x = cx[cote_eq]
        d.ellipse([x - 92, 120, x + 92, 304], fill=(255, 255, 255))
        lg = _logo(logo_url, 130)
        if lg:
            im.paste(lg, (int(x - lg.width / 2), int(212 - lg.height / 2)), lg)
        else:
            fi = _police("ExtraBold", 56)
            ini = _initiales(nom)
            d.text((x - d.textlength(ini, font=fi) / 2, 176), ini, font=fi, fill=FOND)
        fn = _ajuster(d, nom, "Bold", 38, 400)
        d.text((x - d.textlength(nom, font=fn) / 2, 326), nom, font=fn, fill=TEXTE)

    # score
    fs = _police("ExtraBold", 150)
    s = f"{score[0]} - {score[1]}"
    d.text((L / 2 - d.textlength(s, font=fs) / 2, 120), s, font=fs, fill=TEXTE)

    # bandeau du pari
    y0 = 420
    d.rounded_rectangle([60, y0, L - 60, y0 + 150], radius=28, fill=(255, 255, 255))
    d.rounded_rectangle([60, y0, L - 60, y0 + 150], radius=28, outline=couleur, width=5)
    im2 = ImageDraw.Draw(im)
    fl = _police("Bold", 24)
    im2.text((100, y0 + 24), "NOTRE PRONO", font=fl, fill=(100, 116, 139))
    libelle = pari + (f"  ·  cote {cote:.2f}" if cote else "")
    fp = _ajuster(im2, libelle, "ExtraBold", 46, L - 120 - 100 - 330)
    im2.text((100, y0 + 62), libelle, font=fp, fill=FOND)
    # pastille du verdict
    mot = {"gagne": "GAGNÉ", "perdu": "PERDU"}.get(resultat, "REMBOURSÉ")
    fv = _police("ExtraBold", 40)
    lv = im2.textlength(mot, font=fv) + 70 + 40
    x1, x0 = L - 90, L - 90 - lv
    im2.rounded_rectangle([x0, y0 + 40, x1, y0 + 110], radius=35, fill=couleur)
    # coche ou croix dessinée (les polices n'ont pas toujours ces symboles)
    ix, iy = x0 + 42, y0 + 75
    if resultat == "gagne":
        im2.line([(ix - 14, iy), (ix - 3, iy + 12), (ix + 16, iy - 13)], fill=(255, 255, 255), width=8, joint="curve")
    elif resultat == "perdu":
        im2.line([(ix - 12, iy - 12), (ix + 12, iy + 12)], fill=(255, 255, 255), width=8)
        im2.line([(ix - 12, iy + 12), (ix + 12, iy - 12)], fill=(255, 255, 255), width=8)
    else:
        im2.arc([ix - 14, iy - 14, ix + 14, iy + 14], 200, 520, fill=(255, 255, 255), width=7)
    im2.text((x0 + 72, y0 + 50), mot, font=fv, fill=(255, 255, 255))

    # pied
    fpd = _police("Medium", 22)
    im2.text((60, H - 56), "AvisFoot", font=_police("ExtraBold", 26), fill=TEXTE)
    t = "Aucun pari n'est sûr · Jouez avec modération · 18+"
    im2.text((L - 60 - im2.textlength(t, font=fpd), H - 52), t, font=fpd, fill=GRIS)

    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()
