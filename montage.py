#!/usr/bin/env python3
"""
Montage Reel v3 : une vraie vidéo, image par image (Pillow + numpy), encodée par ffmpeg.

Ce qui change par rapport aux diaporamas :
  • le produit est détouré (rembg) et « vit » : il arrive en coup de zoom, flotte, tourne légèrement,
    reflet de lumière, ombre portée, halo et particules sur un fond animé aux couleurs du produit ;
  • les photos d'ambiance ont un effet de profondeur (le produit bouge devant le décor : parallaxe) ;
  • une coupe toutes les ~1 s, calée sur le tempo de la musique, avec transitions (balayage flouté,
    zoom, flash) et petits tremblements caméra sur les temps forts ;
  • sous-titres mot à mot (le mot dit s'allume en jaune, petit rebond), accroche en bulle native ;
  • musique originale générée (musique.py), baissée automatiquement quand la voix parle, bruitages
    (impact, whoosh, ding du prix, montée) ; voix traitée (présence, compression).

  fabriquer(spec) -> chemin du mp4     spec : {"sortie", "nom", "prix", "photos": [...], "lignes": [...],
                                               "style": "pop|lofi|trap" (optionnel), "voix": "piper|clone"}
"""
import math
import random
import time
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import musique
import tts

W, H, FPS = 1080, 1920, 30
ICI = Path(__file__).resolve().parent
POLICES = [ICI / "polices" / "Montserrat-Black.ttf", Path("/usr/share/fonts/truetype/montserrat/Montserrat-Black.ttf"),
           Path("/usr/share/fonts/opentype/montserrat/Montserrat-Black.otf"),
           Path("/usr/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf"),
           Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")]
POLICE = str(next((p for p in POLICES if p.exists()), ""))
JAUNE = (255, 212, 59)
COMPTE = "@pepites.drop"
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
_polices = {}


def police(taille: int):
    if taille not in _polices:
        _polices[taille] = ImageFont.truetype(POLICE, taille) if POLICE else ImageFont.load_default()
    return _polices[taille]


def ease_out_back(p, s=1.9):
    p = min(1.0, max(0.0, p)) - 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2


def ease_out(p):
    p = min(1.0, max(0.0, p))
    return 1 - (1 - p) ** 3


def ease_in_out(p):
    p = min(1.0, max(0.0, p))
    return 3 * p * p - 2 * p * p * p


# ------------------------------------------------------------------ préparation des photos
class Photo:
    """Une photo + (si possible) le produit détouré, le décor sans le produit, sa couleur dominante."""

    def __init__(self, chemin: str, session=None, idx=0, ocr=None):
        self.idx = idx
        self.textes = 0              # nombre de zones de texte (visuels publicitaires en anglais…)
        self.peau = 0.0
        im = Image.open(chemin).convert("RGB")
        im.thumbnail((1500, 1500))
        self.im = im
        self.cut = None          # RGBA recadré sur le produit
        self.decor = None        # RGB : photo dont le produit a été effacé (pour la parallaxe)
        self.boite = None        # bbox du produit dans la photo
        self.note_cut = 0.0
        self.vivacite = 0.0
        self.couleur = self._couleur(np.asarray(im))
        self.blanc = float((np.asarray(im.convert("L").resize((64, 64))) > 232).mean())
        if ocr is not None:
            try:
                boites, _ = ocr(np.asarray(im)[:, :, ::-1], use_cls=False, use_rec=False)
                self.textes = len(boites or [])
            except Exception:
                pass
        if self._mosaique(np.asarray(im.convert("L"))):
            self.textes += 6         # planche de plusieurs photos : jamais en plein écran
        if session is not None:
            try:
                self._detourer(session)
            except Exception as e:                       # le détourage est un bonus, jamais bloquant
                print("détourage impossible :", e)

    @staticmethod
    def _mosaique(g) -> bool:
        """Bande blanche (ou noire) étroite qui traverse toute l'image, avec du contenu des deux côtés."""
        for m in (g, g.T):
            n = m.shape[1]
            uni = ((m > 236).mean(0) > 0.96) | ((m < 8).mean(0) > 0.985)
            a = None
            for x in range(int(n * 0.12), int(n * 0.88)):
                if uni[x]:
                    a = x if a is None else a
                elif a is not None:
                    larg = x - a
                    cote = lambda i, j: m[:, max(0, i):j].std() if j > i else 0
                    if 2 <= larg < n * 0.08 and cote(a - n // 10, a) > 22 and cote(x, x + n // 10) > 22:
                        return True
                    a = None
        return False

    @staticmethod
    def _couleur(a):
        a = a.reshape(-1, 3).astype(float)
        sat = a.max(1) - a.min(1)
        bons = a[(sat > 40) & (a.max(1) > 60)]
        if len(bons) < 50:
            return (90, 70, 160)
        c = np.median(bons, 0)
        return tuple(int(x) for x in c)

    def _detourer(self, session):
        from rembg import remove
        rgba = remove(self.im, session=session)
        a = np.asarray(rgba)[:, :, 3]
        m = a > 128
        frac = m.mean()
        if frac < 0.03:
            return
        import cv2
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype("uint8"), 8)
        if n < 2:
            return
        plus = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        part = stats[plus, cv2.CC_STAT_AREA] / max(1, m.sum())
        x, y, w, h = stats[plus, :4]
        hH, wW = m.shape
        bords = (x <= 2) + (y <= 2) + (x + w >= wW - 2) + (y + h >= hH - 2)
        # un bon détourage : un seul gros objet, ni minuscule ni toute l'image, peu collé aux bords
        self.note_cut = (part * 2 + (1 if 0.08 < frac < 0.65 else 0) - 0.6 * bords - (1 if frac > 0.8 else 0))
        alpha = np.where(lab == plus, a, 0).astype("uint8")
        alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
        rgba = np.dstack([np.asarray(self.im), alpha])
        self.boite = (int(x), int(y), int(x + w), int(y + h))
        self.cut = Image.fromarray(rgba, "RGBA").crop(self.boite)
        prod = np.asarray(self.im)[alpha > 128]
        if len(prod) > 100:
            self.couleur = self._couleur(prod)
            p = prod.astype(float)
            self.vivacite = float(np.clip(((p.max(1) - p.min(1)) / 255).mean() * 4, 0, 1.5))
            r, g, b = p[:, 0], p[:, 1], p[:, 2]
            self.peau = float(((r > 95) & (g > 40) & (b > 20) & (r > g) & (r > b) & (r - g > 15) & (r - b > 30)).mean())
        # décor : on efface le produit (inpainting rapide à basse résolution) pour la parallaxe
        petit = 520 / max(self.im.size)
        sm = cv2.resize(np.asarray(self.im), None, fx=petit, fy=petit, interpolation=cv2.INTER_AREA)
        mm = cv2.resize((alpha > 40).astype("uint8") * 255, (sm.shape[1], sm.shape[0]), interpolation=cv2.INTER_NEAREST)
        mm = cv2.dilate(mm, np.ones((9, 9), np.uint8))
        rep = cv2.inpaint(sm, mm, 7, cv2.INPAINT_TELEA)
        rep = cv2.GaussianBlur(rep, (0, 0), 2.2)
        self.decor = Image.fromarray(rep).resize(self.im.size, Image.BICUBIC)

    @property
    def note_vedette(self):
        """Le produit vedette : d'abord la photo principale de la fiche, détourage propre et coloré,
        pas une personne (peau), pas un visuel plein de texte."""
        return (self.note_cut + self.vivacite + (1.3 if self.idx == 0 else 0.5 if self.idx == 1 else 0)
                - 1.2 * max(0, self.peau - 0.15) * 4 - 0.12 * self.textes)

    @property
    def bon_cut(self):
        return self.cut is not None and self.note_cut >= 1.4


def preparer(photos: list[str]) -> list[Photo]:
    session = None
    try:
        from rembg import new_session
        session = new_session("isnet-general-use")
    except Exception as e:
        print("rembg indisponible, montage sans détourage :", e)
    ocr = None
    try:
        from rapidocr_onnxruntime import RapidOCR
        ocr = RapidOCR()
    except Exception as e:
        print("détection de texte indisponible :", e)
    out = []
    for k, p in enumerate(photos):
        try:
            out.append(Photo(p, session, k, ocr))
        except Exception as e:
            print("photo illisible", p, e)
    # notices / visuels blancs et visuels pleins de texte à la fin
    out.sort(key=lambda ph: (ph.blanc > 0.5 or ph.textes >= 6, ph.idx))
    return out


# ------------------------------------------------------------------ fonds et effets
def _cadrer(im: Image.Image, zoom=1.0, cx=0.5, cy=0.5, w=W, h=H) -> Image.Image:
    """Recadre im pour remplir w×h, avec un zoom et un centre (fractions de l'image)."""
    iw, ih = im.size
    s = max(w / iw, h / ih) * zoom
    cw, ch = w / s, h / s
    x0 = min(max(0, cx * iw - cw / 2), iw - cw)
    y0 = min(max(0, cy * ih - ch / 2), ih - ch)
    return im.resize((w, h), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))


def _saturer(c, s=1.8, v=0.85):
    """Couleur plus franche (les produits blancs/gris donnent sinon un fond terne)."""
    import colorsys
    h, sa, va = colorsys.rgb_to_hsv(*[x / 255 for x in c])
    if sa < 0.12:
        h, sa = 0.62, 0.45                   # produit blanc/gris : bleu nuit élégant
    r, g, b = colorsys.hsv_to_rgb(h, min(1, max(0.45, sa * s)), max(v, va))
    return (int(r * 255), int(g * 255), int(b * 255))


def _degrade(c, taille=(W, H)):
    """Fond studio : dégradé radial sombre aux couleurs du produit."""
    w, h = taille
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((x - w / 2) / w) ** 2 + ((y - h * 0.45) / h) ** 2 * 0.7)
    c = np.array(_saturer(c), np.float32)
    clair = np.clip(c * 0.95 + 55, 0, 255)
    sombre = c * 0.12
    k = np.clip(d / 0.62, 0, 1)[..., None] ** 1.2
    a = clair * (1 - k) + sombre * k
    return Image.fromarray(a.astype("uint8"))


def _rayons(c, n=14):
    """Rayons de lumière qui tournent derrière le produit (calque RGBA)."""
    t = 1500
    im = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for k in range(n):
        a0 = 2 * math.pi * k / n
        a1 = a0 + math.pi / n * 0.55
        pts = [(t / 2, t / 2), (t / 2 + t * math.cos(a0), t / 2 + t * math.sin(a0)),
               (t / 2 + t * math.cos(a1), t / 2 + t * math.sin(a1))]
        d.polygon(pts, fill=tuple(int(min(255, x * 0.6 + 110)) for x in _saturer(c)) + (46,))
    masque = Image.new("L", (t, t), 0)
    ImageDraw.Draw(masque).ellipse((t * 0.1, t * 0.1, t * 0.9, t * 0.9), fill=255)
    masque = masque.filter(ImageFilter.GaussianBlur(160))
    im.putalpha(Image.fromarray((np.asarray(im)[:, :, 3].astype(float) * np.asarray(masque) / 255).astype("uint8")))
    return im.filter(ImageFilter.GaussianBlur(6))


def _halo(c, taille=900):
    im = Image.new("RGBA", (taille, taille), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((taille * 0.2, taille * 0.2, taille * 0.8, taille * 0.8),
                               fill=tuple(int(min(255, x + 90)) for x in _saturer(c)) + (170,))
    return im.filter(ImageFilter.GaussianBlur(taille // 7))


def _ombre(cut: Image.Image):
    a = cut.getchannel("A")
    w, h = cut.size
    o = Image.new("L", (int(w * 1.2), max(40, int(h * 0.16))), 0)
    ImageDraw.Draw(o).ellipse((w * 0.1, 0, w * 1.1, o.size[1]), fill=150)
    o = o.filter(ImageFilter.GaussianBlur(max(8, w // 22)))
    noir = Image.new("RGBA", o.size, (0, 0, 0, 0))
    noir.putalpha(o)
    return noir


class Particules:
    def __init__(self, n=26, graine=0, c=(255, 255, 255)):
        r = random.Random(graine)
        self.p = [(r.uniform(0, W), r.uniform(0, H), r.uniform(3, 11), r.uniform(-35, -110), r.uniform(0, 6.28)) for _ in range(n)]
        self.c = tuple(int(min(255, x + 120)) for x in c)

    def dessiner(self, img: Image.Image, t: float):
        calque = Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(calque)
        for x, y, r, v, ph in self.p:
            yy = (y + v * t) % H
            xx = x + 18 * math.sin(t * 1.3 + ph)
            a = int(110 + 90 * math.sin(t * 3 + ph))
            d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=self.c + (max(0, a),))
        calque = calque.filter(ImageFilter.GaussianBlur(2))
        img.alpha_composite(calque)


# ------------------------------------------------------------------ textes
def _texte_img(txt: str, taille: int, couleur=(255, 255, 255), contour=10, ombre=True, mots_couleurs=None):
    """Rend un texte (gras, contour noir, ombre) en RGBA ; mots_couleurs : couleur par mot."""
    f = police(taille)
    mots = txt.split(" ")
    esp = f.getlength(" ") + contour * 1.2
    largeurs = [f.getlength(m) for m in mots]
    lw = int(sum(largeurs) + esp * (len(mots) - 1)) + contour * 2 + 20
    asc, desc = f.getmetrics()
    lh = asc + desc + contour * 2 + 24
    im = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = contour + 10
    for k, m in enumerate(mots):
        col = (mots_couleurs or {}).get(k, couleur)
        if ombre:
            d.text((x, contour + 12 + 6), m, font=f, fill=(0, 0, 0, 120), stroke_width=contour, stroke_fill=(0, 0, 0, 120))
        d.text((x, contour + 12), m, font=f, fill=col, stroke_width=contour, stroke_fill=(0, 0, 0))
        x += largeurs[k] + esp
    return im


def _titre_img(txt: str) -> Image.Image:
    """Accroche en haut de l'écran, sur 1 à 3 lignes, comme le texte natif d'Instagram / TikTok."""
    lignes, cour = [], ""
    for m in txt.split():
        if cour and len(cour) + len(m) + 1 > 20:
            lignes.append(cour)
            cour = m
        else:
            cour = (cour + " " + m).strip()
    ims = [_texte_img(x, 74, contour=8) for x in (lignes + [cour])[:4]]
    pas = 92
    img = Image.new("RGBA", (max(i.width for i in ims), pas * (len(ims) - 1) + ims[-1].height), (0, 0, 0, 0))
    for k, i in enumerate(ims):
        img.alpha_composite(i, ((img.width - i.width) // 2, k * pas))
    return img if img.width <= 1000 else img.resize((1000, int(img.height * 1000 / img.width)), Image.LANCZOS)


def _bulle_img(txt: str, taille=58, largeur_max=900):
    """Texte natif TikTok/Instagram : bulle blanche arrondie, texte noir, plusieurs lignes."""
    f = police(taille)
    mots, lignes, cur = txt.split(), [], ""
    for m in mots:
        essai = (cur + " " + m).strip()
        if f.getlength(essai) > largeur_max and cur:
            lignes.append(cur)
            cur = m
        else:
            cur = essai
    if cur:
        lignes.append(cur)
    lignes = lignes[:3]
    pas = int(taille * 1.25)
    bw = int(max(f.getlength(l) for l in lignes)) + 64
    bh = pas * len(lignes) + 40
    im = Image.new("RGBA", (bw + 20, bh + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 14, bw + 10, bh + 14), 34, fill=(0, 0, 0, 70))
    d.rounded_rectangle((10, 8, bw + 10, bh + 8), 34, fill=(255, 255, 255, 250))
    for k, l in enumerate(lignes):
        lw = f.getlength(l)
        d.text((10 + (bw - lw) / 2, 8 + 20 + k * pas), l, font=f, fill=(15, 15, 15))
    return im


def _coller_centre(img: Image.Image, calque: Image.Image, cx: float, cy: float, echelle=1.0, angle=0.0, alpha=1.0):
    if echelle <= 0.01 or alpha <= 0.01:
        return
    c = calque
    if abs(echelle - 1) > 0.005:
        c = c.resize((max(1, int(c.width * echelle)), max(1, int(c.height * echelle))), Image.BILINEAR)
    if abs(angle) > 0.05:
        c = c.rotate(angle, Image.BILINEAR, expand=True)
    if alpha < 0.999:
        a = c.getchannel("A").point(lambda v: int(v * alpha))
        c = c.copy()
        c.putalpha(a)
    img.alpha_composite(c, (int(cx - c.width / 2), int(cy - c.height / 2)))


def morceaux_mots(texte: str) -> list[list[str]]:
    """Groupes de 1-3 mots pour les sous-titres (coupés sur la ponctuation)."""
    mots = texte.replace("…", "...").split()
    out, cur = [], []
    for m in mots:
        cur.append(m)
        if len(cur) == 3 or len(" ".join(cur)) > 15 or (m[-1] in ",.!?:" and len(cur) >= 1):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


class SousTitres:
    """Mot à mot : le groupe de mots s'affiche, le mot prononcé passe en jaune."""

    def __init__(self, phrase: str, debut: float, duree: float):
        groupes = morceaux_mots(phrase)
        poids = [[len(m) + 2 for m in g] for g in groupes]
        tot = sum(sum(p) for p in poids) or 1
        self.items = []          # (t0, t1, groupe, [t des mots])
        t = debut
        for g, p in zip(groupes, poids):
            ts = []
            for q in p:
                ts.append(t)
                t += duree * q / tot
            self.items.append((ts[0], t, g, ts))
        self.cache = {}

    def dessiner(self, img, t, y=1330):
        for t0, t1, g, ts in self.items:
            if t0 <= t < t1:
                actif = max(k for k, tk in enumerate(ts) if tk <= t)
                cle = (t0, actif)
                if cle not in self.cache:
                    txt = " ".join(g).upper()
                    taille = 92 if len(txt) <= 12 else 80 if len(txt) <= 16 else 68
                    self.cache[cle] = _texte_img(txt, taille, mots_couleurs={actif: JAUNE})
                p = (t - t0) / 0.11
                ech = 0.78 + 0.22 * ease_out_back(p, 2.6) if p < 1 else 1.0
                _coller_centre(img, self.cache[cle], W / 2, y, ech, alpha=min(1, 0.3 + p))
                return


# ------------------------------------------------------------------ plans
class Plan:
    """Un plan vidéo : rendu(t_local) -> Image RGBA W×H."""

    def __init__(self, kind: str, duree: float, photo: Photo | None, autres=None, graine=0):
        self.kind, self.duree, self.ph, self.autres = kind, duree, photo, autres or []
        r = random.Random(graine)
        self.sens = r.choice([-1, 1])
        self.cx, self.cy = r.uniform(0.45, 0.55), r.uniform(0.42, 0.55)
        self.phase = r.uniform(0, 6.28)
        c = getattr(photo, "couleur", None) or (90, 70, 160)
        if kind in ("hero", "prix", "spin"):
            # fond : le décor réel du produit, flouté et assombri (plus de rayons ni de particules)
            base_ = _cadrer(photo.decor or photo.im, 1.1, w=270, h=480).filter(ImageFilter.GaussianBlur(14))
            if np.asarray(base_.convert("L")).mean() > 170:            # photo sur fond blanc : dégradé sobre à la couleur du produit
                base_ = _degrade(c, (270, 480)).convert("RGB")
            self.fond = Image.eval(base_.resize((int(W * 1.1), int(H * 1.1)), Image.BICUBIC), lambda v: int(v * 0.6))
            self.halo = _halo(c)
            cut = photo.cut
            ech = min(860 / cut.width, 900 / cut.height) * (0.82 if kind == "prix" else 1)
            self.cut = cut.resize((max(1, int(cut.width * ech)), max(1, int(cut.height * ech))), Image.LANCZOS)
            self.ombre = _ombre(self.cut)
            self.reflet = self._reflet()
        elif kind == "parallaxe":
            self.decor = photo.decor
            self.fond_flou = None
        elif kind == "ugc":
            self.clip = photo                                  # ici : objet Clip (images de la vidéo IA)
        elif kind in ("video", "cta_video", "ambiance"):
            self.src, self.t0, self.vit = photo                # (Source, début, vitesse)
            self.ph = None
            self.plein = self.src.ratio <= 1.05 or kind == "ambiance"   # verticale ou carrée : recadrée en plein écran
            self.derive = r.choice([-1, 1]) * r.uniform(0.01, 0.03)
            self.zoom0 = r.uniform(1.04, 1.09)
        elif kind == "cta":
            self.flou = _cadrer(photo.im if photo else Image.new("RGB", (W, H), c)).filter(ImageFilter.GaussianBlur(30))
            self.flou = Image.eval(self.flou, lambda v: int(v * 0.45))

    def _reflet(self):
        """Bande de lumière diagonale qui balaie le produit (dans la silhouette seulement)."""
        w, h = self.cut.size
        b = Image.new("L", (w * 3, h), 0)
        ImageDraw.Draw(b).polygon([(w * 1.3, 0), (w * 1.55, 0), (w * 1.35, h), (w * 1.1, h)], fill=150)
        return b.filter(ImageFilter.GaussianBlur(max(4, w // 30)))

    def _produit(self, img, t, cx, cy, entree=True):
        p_in = t / 0.32
        ech = (0.35 + 0.65 * ease_out_back(p_in, 1.7)) if (entree and p_in < 1) else 1.0
        ech *= 1 + 0.035 * t / max(1, self.duree)                      # lente poussée
        ang = 3.2 * math.sin(t * 1.6 + self.phase)
        flot = 14 * math.sin(t * 2.1 + self.phase)
        # halo + ombre
        _coller_centre(img, self.halo, cx, cy, 1.15 + 0.05 * math.sin(t * 2.5))
        _coller_centre(img, self.ombre, cx, cy + self.cut.height * 0.5 * ech + 30, ech * (1 - flot / 400), alpha=0.8)
        prod = self.cut
        # reflet qui balaie toutes les ~1,6 s
        w, h = prod.size
        px = int(((t * 0.62 + 0.15) % 1.0) * 2 * w)
        bande = self.reflet.crop((px, 0, px + w, h))
        bande = Image.fromarray((np.asarray(bande, np.float32) * np.asarray(prod.getchannel("A"), np.float32) / 255).astype("uint8"))
        blanc = Image.new("RGBA", prod.size, (255, 255, 255, 0))
        blanc.putalpha(bande)
        prod = prod.copy()
        prod.alpha_composite(blanc)
        _coller_centre(img, prod, cx, cy + flot, ech, ang)

    def rendu(self, t: float) -> Image.Image:
        k = self.kind
        if k in ("hero", "prix", "spin"):
            dx = 30 * math.sin(t * 0.8 + self.phase)
            img = self.fond.crop((int(W * 0.05 + dx), int(H * 0.05), int(W * 1.05 + dx), int(H * 1.05))).convert("RGBA")
            self._produit(img, t, W / 2, H * (0.40 if k == "prix" else 0.45), entree=k != "spin")
            return img
        if k in ("video", "cta_video", "ambiance"):
            p = t / max(0.1, self.duree)
            im = self.src.image(self.t0 + t * self.vit)
            if not self.plein:                                  # paysage : image large en 4:5, fond sombre discret
                petit = im.copy()
                petit.thumbnail((240, 240))
                fond = _cadrer(petit, 1.3, 0.5, 0.5, 270, 480).filter(ImageFilter.GaussianBlur(12)).resize((W, H), Image.BILINEAR)
                img = Image.eval(fond, lambda v: int(v * 0.35)).convert("RGBA")
                img.paste(_cadrer(im, 1.02 + 0.05 * p, 0.5 + self.derive * (p - 0.5), 0.5, W, 1350), (0, (H - 1350) // 2 - 60))
                return img
            z = self.zoom0 + 0.04 * p                           # légère poussée (cache aussi les logos dans les coins)
            return _cadrer(im, z, 0.5 + self.derive * (p - 0.5), 0.5).convert("RGBA")
        if k == "ugc":                                     # main qui montre le produit (vidéo IA, ancrée sur la photo)
            im = self.clip.image(t)
            z = 1.0 + 0.03 * t / max(1, self.duree)
            return _cadrer(im, z, 0.5, 0.5).convert("RGBA")
        if k == "parallaxe":
            p = t / self.duree
            z = 1.06 + 0.06 * p
            ox = self.sens * 0.03 * (p - 0.5)
            img = _cadrer(self.decor, z, self.cx + ox * 0.5, self.cy).convert("RGBA")
            # le produit, devant, bouge plus vite que le décor -> profondeur
            ph = self.ph
            iw, ih = ph.im.size
            s = max(W / iw, H / ih) * (z * 1.06)
            cut = ph.cut.resize((max(1, int(ph.cut.width * s)), max(1, int(ph.cut.height * s))), Image.BILINEAR)
            bx = (ph.boite[0] + ph.boite[2]) / 2 / iw
            by = (ph.boite[1] + ph.boite[3]) / 2 / ih
            cx = W / 2 + (bx - (self.cx + ox * 2.2)) * iw * s
            cy = H / 2 + (by - self.cy) * ih * s
            _coller_centre(img, cut, cx, cy)
            return img
        if k == "plein":                                   # photo plein cadre, poussée + glissé
            p = t / self.duree
            ph = self.ph
            if ph.boite:
                iw, ih = ph.im.size
                bx = (ph.boite[0] + ph.boite[2]) / 2 / iw
                by = (ph.boite[1] + ph.boite[3]) / 2 / ih
            else:
                bx, by = self.cx, self.cy
            z = 1.04 + 0.12 * ease_in_out(p)
            return _cadrer(ph.im, z, bx + self.sens * 0.05 * (p - 0.5), by).convert("RGBA")
        if k == "detail":                                  # gros plan qui balaie le produit
            p = t / self.duree
            ph = self.ph
            bx0, by0 = 0.5, 0.5
            if ph.boite:
                iw, ih = ph.im.size
                bx0 = (ph.boite[0] + ph.boite[2]) / 2 / iw
                by0 = (ph.boite[1] + ph.boite[3]) / 2 / ih
            return _cadrer(ph.im, 1.9 - 0.25 * p, bx0 + self.sens * 0.12 * (p - 0.5), by0 - 0.06 + 0.12 * p).convert("RGBA")
        if k == "duo":                                     # deux photos empilées qui glissent
            a, b = self.ph, (self.autres[0] if self.autres else self.ph)
            img = Image.new("RGBA", (W, H), (12, 12, 12, 255))
            p = ease_out(t / 0.35)
            haut = _cadrer(a.im, 1.05 + 0.04 * t, w=W, h=H // 2 - 6).convert("RGBA")
            bas = _cadrer(b.im, 1.05 + 0.04 * t, w=W, h=H // 2 - 6).convert("RGBA")
            img.alpha_composite(haut, (int(-W * (1 - p)), 0))
            img.alpha_composite(bas, (int(W * (1 - p)), H // 2 + 6))
            return img
        if k == "cta":
            img = self.flou.convert("RGBA")
            if self.ph and self.ph.bon_cut:
                cut = self.ph.cut
                e = min(560 / cut.width, 520 / cut.height)
                _coller_centre(img, cut, W / 2, 520 + 10 * math.sin(t * 2), e * (0.6 + 0.4 * ease_out_back(t / 0.3)))
            return img
        return Image.new("RGBA", (W, H), (20, 20, 20, 255))


class Clip:
    """Vidéo courte chargée en mémoire (720x1280), lue à n'importe quel instant (fondu entre 2 images)."""

    def __init__(self, chemin: str, w=720, h=1280):
        r = subprocess.run([FFMPEG, "-v", "error", "-i", chemin, "-vf",
                            f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},unsharp=5:5:0.6",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        self.img = np.frombuffer(r, np.uint8).reshape(-1, h, w, 3)
        self.fps = 16.0
        try:
            info = subprocess.run([FFMPEG, "-i", chemin], capture_output=True, text=True).stderr
            import re as _re
            m = _re.search(r"(\d+(?:\.\d+)?) fps", info)
            if m:
                self.fps = float(m.group(1))
        except Exception:
            pass
        self.duree = len(self.img) / self.fps

    def image(self, t: float) -> Image.Image:
        x = min(max(0.0, t * self.fps), len(self.img) - 1.001)
        i = int(x)
        a = x - i
        f = self.img[i] if a < 0.05 or i + 1 >= len(self.img) else (
            self.img[i].astype(np.float32) * (1 - a) + self.img[i + 1].astype(np.float32) * a).astype(np.uint8)
        return Image.fromarray(f)


class Source:
    """Vraie vidéo du produit (fiche AliExpress, vidéo envoyée sur Telegram…), décodée à 15 i/s.
    On repère les passages propres : ni intro/fin (logos), ni gros textes incrustés, ni écran noir."""

    FPS_S = 15.0

    def __init__(self, chemin: str, ocr=None, max_s=45):
        info = subprocess.run([FFMPEG, "-i", chemin], capture_output=True, text=True).stderr
        import re as _re
        m = _re.search(r", (\d{2,5})x(\d{2,5})", info)
        if not m:
            raise RuntimeError("vidéo illisible")
        w0, h0 = int(m.group(1)), int(m.group(2))
        e = min(720 / w0, 1280 / h0, 1.0) if w0 / h0 < 0.7 else min(1080 / w0, 1080 / h0, 1.0)
        self.w, self.h = max(2, int(w0 * e) // 2 * 2), max(2, int(h0 * e) // 2 * 2)
        r = subprocess.run([FFMPEG, "-v", "error", "-t", str(max_s), "-i", chemin, "-vf",
                            f"fps={self.FPS_S},scale={self.w}:{self.h}:flags=lanczos", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           capture_output=True, check=True).stdout
        self.img = np.frombuffer(r, np.uint8).reshape(-1, self.h, self.w, 3)
        self.duree = len(self.img) / self.FPS_S
        if self.duree < 1.5:
            raise RuntimeError("vidéo trop courte")
        self.ratio = self.w / self.h
        # qualité de chaque demi-seconde
        pas = int(self.FPS_S / 2)
        propre = []
        for i in range(0, len(self.img), pas):
            f = self.img[i]
            g = f.mean()
            ok = 18 < g < 245 and f.std() > 12                 # ni noir, ni blanc uni
            if ok and ocr is not None:
                try:
                    petit = np.asarray(Image.fromarray(f).resize((self.w // 2, self.h // 2)))
                    boites, _ = ocr(petit[:, :, ::-1], use_cls=False, use_rec=False)
                    # surface de texte incrusté par le fournisseur : au-delà de 1 % de l'image, passage écarté
                    aire = sum((max(p[0] for p in b) - min(p[0] for p in b)) * (max(p[1] for p in b) - min(p[1] for p in b))
                               for b in (boites or []))
                    ok = len(boites or []) < 3 and aire < 0.01 * petit.shape[0] * petit.shape[1]
                except Exception:
                    pass
            propre.append(ok)
        n = len(propre)
        debut, fin = 1 if n > 8 else 0, n - (2 if n > 10 else 0)          # pas l'intro ni le carton de fin
        self.segments, a = [], None
        for k in range(debut, fin + 1):
            if k < fin and propre[k]:
                a = k if a is None else a
            elif a is not None:
                if (k - a) * 0.5 >= 1.0:
                    self.segments.append((a * 0.5, k * 0.5))
                a = None
        if not self.segments:                               # tout est « sale » : on prend quand même le milieu
            self.segments = [(min(0.5, self.duree / 4), self.duree - min(0.8, self.duree / 4))]
        self.propres = sum(b - a for a, b in self.segments)
        # couleur dominante (pour les fonds)
        self.couleur = Photo._couleur(self.img[len(self.img) // 2][::8, ::8])

    def image(self, t: float) -> Image.Image:
        x = min(max(0.0, t * self.FPS_S), len(self.img) - 1.001)
        i, a = int(x), x - int(x)
        f = self.img[i] if a < 0.1 or i + 1 >= len(self.img) else (
            self.img[i].astype(np.float32) * (1 - a) + self.img[i + 1].astype(np.float32) * a).astype(np.uint8)
        return Image.fromarray(f)


class Bobine:
    """Distribue les passages propres des vidéos, dans l'ordre (la démo du fournisseur se suit)."""

    def __init__(self, sources: list):
        self.morceaux = [(s, a, b) for s in sources for a, b in s.segments]
        self.morceaux.sort(key=lambda m: (m[1], sources.index(m[0])))   # alterne les vidéos au fil du temps
        self.k, self.pos = 0, None

    def prendre(self, duree: float):
        for _ in range(len(self.morceaux) * 2 + 1):
            s, a, b = self.morceaux[self.k % len(self.morceaux)]
            pos = a if self.pos is None else self.pos
            reste = b - pos
            if reste >= duree * 0.75:
                vitesse = min(1.0, reste / duree)
                self.pos = pos + duree * vitesse
                if b - self.pos < 0.6:
                    self.k, self.pos = self.k + 1, None
                return s, pos, vitesse
            self.k, self.pos = self.k + 1, None
        s, a, b = self.morceaux[self.k % len(self.morceaux)]   # passages trop courts : ralenti
        self.k += 1
        return s, a, max(0.35, (b - a) / duree)


def _arrondi(im: Image.Image, r=38) -> Image.Image:
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r, fill=255)
    out = im.convert("RGBA")
    out.putalpha(m)
    return out


def plans_ia(photos: list, nom: str, d: Path, n: int = 2, log=print) -> list:
    """1-2 plans « main qui montre le produit » générés depuis les meilleures photos d'ambiance."""
    try:
        import ugc
    except Exception as e:
        log(f"Plans IA indisponibles : {e!r}")
        return []
    scenes = sorted([p for p in photos if p.blanc < 0.5 and p.textes < 3 and p.peau < 0.3],
                    key=lambda p: (not p.bon_cut, p.idx))
    clips, debut = [], time.time()
    for k, ph in enumerate(scenes[: n + 1]):
        if len(clips) >= n or time.time() - debut > 420:
            break
        bx, by = 0.5, 0.5
        if ph.boite:
            iw, ih = ph.im.size
            bx, by = (ph.boite[0] + ph.boite[2]) / 2 / iw, (ph.boite[1] + ph.boite[3]) / 2 / ih
        entree = str(d / f"ia_in{k}.jpg")
        _cadrer(ph.im, 1.0, bx, by, 544, 960).save(entree, quality=95)
        v = ugc.generer(entree, nom, str(d), geste=k, log=log, delai=max(60, 420 - (time.time() - debut)))
        if v:
            try:
                clips.append((Clip(v), ph))
            except Exception as e:
                log(f"Plan IA illisible : {e!r}")
    return clips


# ------------------------------------------------------------------ transitions
def _flou_mouvement(img: Image.Image, dx: int) -> Image.Image:
    """Flou de bougé horizontal (moyenne de copies décalées)."""
    if abs(dx) < 4:
        return img
    a = np.asarray(img, np.float32)
    acc = np.zeros_like(a)
    n = 6
    for k in range(n):
        acc += np.roll(a, int(dx * k / n), axis=1)
    return Image.fromarray((acc / n).astype("uint8"), img.mode)


def _flou_zoom(img: Image.Image, force: float) -> Image.Image:
    if force < 0.01:
        return img
    base = img
    for k in (1, 2, 3):
        z = 1 + force * k / 3
        c = base.resize((int(W * z), int(H * z)), Image.BILINEAR).crop(
            (int((W * z - W) / 2), int((H * z - H) / 2), int((W * z - W) / 2) + W, int((H * z - H) / 2) + H))
        img = Image.blend(img, c, 0.35)
    return img


# ------------------------------------------------------------------ audio
def _lire_wav(chemin: str) -> tuple[np.ndarray, int]:
    with wave.open(chemin) as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        x = np.frombuffer(w.readframes(n), "<i2").astype(np.float32) / 32768
    if ch == 2:
        x = x.reshape(-1, 2).mean(1)
    return x, sr


def _vers_44k(x, sr):
    if sr == 44100:
        return x
    n = int(len(x) * 44100 / sr)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def _ecrire_wav(chemin, x):
    x = np.clip(x, -1, 1)
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    with wave.open(chemin, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes((x * 32767).astype("<i2").tobytes())


# ------------------------------------------------------------------ montage complet
def _part_blanche(cut: Image.Image) -> float:
    """Part de blanc pur dans la silhouette : élevée quand le détourage a gardé un disque ou un cadre blanc."""
    a = np.asarray(cut.convert("RGBA").resize((96, 96)))
    dedans = a[..., 3] > 128
    return float((a[..., :3].min(-1)[dedans] > 236).mean()) if dedans.any() else 1.0


def _voile() -> Image.Image:
    """Dégradé sombre en haut et en bas : le texte reste lisible sans masquer le produit."""
    y = np.linspace(0, 1, H, dtype=np.float32)
    a = np.clip((0.24 - y) / 0.24, 0, 1) * 120 + np.clip((y - 0.58) / 0.42, 0, 1) ** 0.8 * 165
    m = np.zeros((H, W, 4), np.uint8)
    m[..., 3] = a[:, None]
    return Image.fromarray(m, "RGBA")


def _choisir_style(spec) -> str:
    if spec.get("style"):
        return spec["style"]
    n = (spec.get("nom") or "").lower()
    if any(m in n for m in ("veilleuse", "lampe", "galax", "projecteur", "sable", "sablier", "étoile", "etoile", "aquarium", "humidificateur")):
        return random.choice(["lofi", "pop"])
    return random.choice(["pop", "pop", "trap"])


def fabriquer(spec: dict) -> str:
    rnd = random.Random(spec.get("graine"))
    d = Path(tempfile.mkdtemp())
    try:
        sources = []
        if spec.get("videos"):
            try:
                from rapidocr_onnxruntime import RapidOCR
                ocr = RapidOCR()
            except Exception:
                ocr = None
            for v in spec["videos"]:
                try:
                    sources.append(Source(v, ocr))
                except Exception as e:
                    print("vidéo écartée :", v, e)
            sources = [s for s in sources if s.propres >= 2.0] or sources
            print("vidéos :", [(round(s.duree, 1), round(s.propres, 1), s.w, s.h) for s in sources])
        photos = preparer([p for p in spec.get("photos", []) if p and Path(p).exists()]) if not sources else []
        if not photos and not sources:
            raise RuntimeError("aucune photo exploitable")
        bobine = Bobine(sources) if sources else None
        amb = []
        for v in spec.get("ambiances", []) if not sources else []:
            try:
                amb.append(Source(v, max_s=12))
            except Exception as e:
                print("ambiance écartée :", v, e)
        amb_bobine = Bobine(amb) if amb else None
        clips = plans_ia(photos, spec.get("nom", ""), d) if spec.get("ia", True) and not sources else []
        if clips:
            Path(spec["sortie"] + ".ia").write_text("1")        # pour déclarer le contenu IA à TikTok
        cuts = sorted([p for p in photos if p.bon_cut and p.peau < 0.3 and _part_blanche(p.cut) < 0.35], key=lambda p: -p.note_vedette)
        print("photos :", [(p.idx, round(p.note_vedette, 2), p.textes, round(p.peau, 2)) for p in photos])
        lignes = spec["lignes"]
        # 1) la voix, phrase par phrase
        voix = []
        for wav, dv in tts.dire_tout([l["voix"] for l in lignes], str(d), spec.get("voix", "naturelle"),
                                     hauteur=spec.get("hauteur", 0.0), genre=spec.get("genre", "homme")):
            x, sr = _lire_wav(wav)
            voix.append((_vers_44k(x, sr), dv))
        # 2) la musique (tempo connu) et le calage des phrases sur les demi-temps
        style = _choisir_style(spec)
        tot_voix = sum(dv for _, dv in voix) + 0.2 * len(voix) + 1.4
        info = musique.composer(str(d / "musique.wav"), tot_voix + 2, style, rnd.randrange(1 << 20))
        demi = 30.0 / info["bpm"]
        debuts, t = [], 0.18
        for k, (_, dv) in enumerate(voix):
            debuts.append(t)
            fin = t + dv + (0.05 if k < len(voix) - 1 else 0)
            t = math.ceil((fin + 0.03) / demi) * demi              # phrase suivante sur un demi-temps
        duree = debuts[-1] + voix[-1][1] + 0.7
        # 3) découpage en plans (une coupe ~ chaque seconde, sur les temps)
        plans = []                                            # (t0, t1, Plan, transition, ligne)
        k_demo = 0
        defile = [p for p in photos if p.blanc < 0.5 and p.textes < 6]
        if len(defile) < 3:
            defile = [p for p in photos if p.blanc < 0.5] or photos
        nettes = [p for p in defile if p.textes < 3]
        if len(nettes) >= 2:                                   # assez de photos sans texte : on ne montre que celles-là
            defile = nettes
        if cuts and cuts[0].textes >= 3 and nettes:
            cuts = [p for p in cuts if p.textes < 3]           # vue éclatée, bandeau promo : jamais en vedette
        for i, l in enumerate(lignes):
            role = l.get("role", "demo")
            t0 = debuts[i] if i else 0.0
            t1 = debuts[i + 1] if i + 1 < len(lignes) else duree
            if bobine:                                         # vraie vidéo : coupes calées sur les temps
                if role == "cta":
                    kinds = [("cta_video", None)]
                else:
                    n = 1 if t1 - t0 < 2.0 else 2 if t1 - t0 < 3.6 else 3
                    kinds = [("video", None)] * n
            elif role == "accroche" and clips:
                kinds = [("ugc", clips[0][0])]                 # ouverture : la main qui montre le produit
            elif role == "accroche":
                if cuts:
                    kinds = [("hero", cuts[0])]
                else:
                    kinds = [("plein", defile[0] if defile else None)]
                if t1 - t0 > 1.9 and len(defile) > 1:
                    ph2 = defile[1 % len(defile)]
                    kinds.append(("detail" if ph2.textes >= 3 else "plein", ph2))
                if amb_bobine:                                 # ouverture filmée, puis le produit aussitôt
                    kinds = [("ambiance", None), kinds[0]]
            elif role == "prix":
                kinds = [("prix", cuts[0])] if cuts else [("plein", defile[-1] if defile else None)]
            elif role == "cta":
                kinds = [("plein", defile[0])] if defile and defile[0].textes < 3 else [("cta", cuts[0] if cuts else (photos[0] if photos else None))]
            elif k_demo == 0 and len(clips) > 1:
                kinds = [("ugc", clips[1][0])]
                if t1 - t0 > 3.0 and cuts:
                    kinds.append(("hero", cuts[0]))
                k_demo += 1
            else:
                n = 1 if t1 - t0 < 1.7 else 2 if t1 - t0 < 3.2 else 3
                kinds = []
                for _ in range(n):
                    ph = defile[(k_demo + 1) % len(defile)] if defile else None
                    menu = ["plein", "detail"]
                    if ph and ph.bon_cut and ph.decor is not None:
                        menu += ["parallaxe", "parallaxe"]
                    if len(defile) > 2:
                        menu.append("duo")
                    if cuts and k_demo % 4 == 3:
                        menu = ["spin"]
                        ph = cuts[(k_demo // 4) % len(cuts)]
                    if ph and ph.textes >= 3 and not (cuts and k_demo % 4 == 3):
                        menu = ["detail"]                  # visuel publicitaire : gros plan sur le produit, texte hors cadre
                    kind = rnd.choice(menu) if ph else "vide"
                    if kinds and kinds[-1][0] == kind and len(menu) > 1:
                        kind = rnd.choice([m for m in menu if m != kind])
                    kinds.append((kind, ph))
                    k_demo += 1
            if amb_bobine and role == "demo" and i % 2 == 0 and len(kinds) > 1:
                kinds[-1] = ("ambiance", None)                 # une respiration filmée, une phrase sur deux
            # sous-coupes calées sur les temps
            bornes = [t0]
            for j in range(1, len(kinds)):
                cible = t0 + (t1 - t0) * j / len(kinds)
                bornes.append(round(cible / (2 * demi)) * 2 * demi if t1 - t0 > 2 * demi * 2 else cible)
            bornes.append(t1)
            for j, (kind, ph) in enumerate(kinds):
                a, b = bornes[j], bornes[j + 1]
                if b - a < 0.25:
                    continue
                if kind in ("video", "cta_video"):
                    ph = bobine.prendre(b - a)
                elif kind == "ambiance":
                    ph = amb_bobine.prendre(b - a)
                    amb_bobine.k, amb_bobine.pos = amb_bobine.k + 1, None      # jamais deux fois de suite la même séquence
                autres = [x for x in defile if x is not ph][:1]
                # coupes franches sur le temps, comme un montage fait main ; un seul effet, à l'arrivée du prix
                trans = "zoom" if plans and role == "prix" and j == 0 else "coupe"
                plans.append((a, b, Plan(kind, b - a, ph, autres, rnd.randrange(1 << 20)), trans, i))
        # 4) textes
        sous = [SousTitres(l["voix"], debuts[i], voix[i][1])
                for i, l in enumerate(lignes) if l.get("role") not in ("cta", "prix") and not (l.get("role") == "accroche" and l.get("titre") == l["voix"])]
        acc = next((l for l in lignes if l.get("role") == "accroche"), None)
        bulle = _titre_img(acc.get("titre") or acc["voix"]) if acc else None
        fin_acc = debuts[1] if len(debuts) > 1 else 2.0
        i_prix = next((i for i, l in enumerate(lignes) if l.get("role") == "prix"), None)
        i_cta = next((i for i, l in enumerate(lignes) if l.get("role") == "cta"), None)
        prix_img = _texte_img(spec["prix"], 170, contour=10)
        voile = _voile()
        def _borne(im, lmax=1000):
            return im if im.width <= lmax else im.resize((lmax, int(im.height * lmax / im.width)), Image.LANCZOS)
        cta1 = _borne(_texte_img(spec.get("cta1") or "ÉCRIS-MOI EN DM", 72, contour=8))
        cta_mot = _borne(_texte_img(spec["cta_mot"], 118, JAUNE, contour=9)) if spec.get("cta_mot") else None
        cta2 = _borne(_texte_img(spec.get("cta2") or "Envoi partout en France", 54, contour=7))
        illus = _texte_img("Images d'illustration", 30, contour=4, ombre=False)
        compte = _texte_img(COMPTE, 44, contour=6, ombre=False)
        vign = _vignette()
        grains = [np.repeat(np.repeat(np.random.normal(0, 3.5, (H // 2, W // 2)).clip(-14, 14).astype(np.int16), 2, 0), 2, 1)[..., None]
                  for _ in range(6)]
        # 5) rendu image par image -> ffmpeg
        video = str(d / "video.mp4")
        proc = subprocess.Popen([FFMPEG, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                                 "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "9M", "-bufsize", "18M",
                                 "-pix_fmt", "yuv420p", video], stdin=subprocess.PIPE)
        n_img = int(duree * FPS)
        cache_prec = {}
        effets = []                                           # (t, nom) bruitages
        for j, (a, b, p, trans, i) in enumerate(plans):
            if j and trans in ("balayage",):
                effets.append((a - 0.12, "whoosh"))
            elif j and trans == "zoom":
                effets.append((a - 0.05, "whoosh"))
        if i_prix is not None:
            effets.append((debuts[i_prix] + voix[i_prix][1] * 0.45, "ding"))
        if i_cta is not None:
            effets.append((debuts[i_cta] + 0.05, "pop"))
        for f in range(n_img):
            t = f / FPS
            j = max(k for k, pl in enumerate(plans) if pl[0] <= t + 1e-6)
            a, b, p, trans, i = plans[j]
            tl = t - a
            img = p.rendu(tl)
            # transitions d'entrée
            dt = tl
            if j and trans == "balayage" and dt < 0.16:
                q = dt / 0.16
                sens = 1 if j % 2 else -1
                if q < 0.5:                                    # fin du plan précédent qui part
                    pa, pb, pp = plans[j - 1][0], plans[j - 1][1], plans[j - 1][2]
                    prec = pp.rendu(min(pb - pa, t - pa))
                    dx = int(-sens * W * 0.5 * (q / 0.5) ** 2)
                    img = _flou_mouvement(prec.transform(prec.size, Image.AFFINE, (1, 0, -dx, 0, 1, 0)), sens * 160)
                else:
                    dx = int(sens * W * 0.5 * ((1 - q) / 0.5) ** 2)
                    img = _flou_mouvement(img.transform(img.size, Image.AFFINE, (1, 0, -dx, 0, 1, 0)), sens * 160)
            elif j and trans == "zoom" and dt < 0.2:
                q = dt / 0.2
                z = 1 + 0.22 * (1 - ease_out(q))
                img = img.resize((int(W * z), int(H * z)), Image.BILINEAR).crop(
                    (int((W * z - W) / 2), int((H * z - H) / 2), int((W * z - W) / 2) + W, int((H * z - H) / 2) + H))
                img = _flou_zoom(img, 0.08 * (1 - q))
            # tremblement caméra sur le temps fort qui suit une coupe
            choc = max(0.0, 1 - tl / 0.18)
            if choc > 0 and (j == 0 or trans in ("flash", "zoom")):
                ox = int(10 * choc * math.sin(f * 2.7))
                oy = int(8 * choc * math.cos(f * 3.1))
                img = img.transform(img.size, Image.AFFINE, (1, 0, ox, 0, 1, oy))
            # textes
            img.alpha_composite(voile)
            if bulle is not None and t < fin_acc:
                pb_ = t / 0.25
                _coller_centre(img, bulle, W / 2, 250 + bulle.height / 2, 0.94 + 0.06 * ease_out(min(1, pb_)), alpha=min(1, pb_ * 2 + 0.4))
            for s in sous:
                s.dessiner(img, t)
            if i_prix is not None and debuts[i_prix] <= t < (debuts[i_cta] if i_cta is not None else duree):
                tp = t - debuts[i_prix]
                ta = tp - voix[i_prix][1] * 0.45
                if ta > 0:
                    _coller_centre(img, prix_img, W / 2, 1340, 0.7 + 0.3 * ease_out_back(ta / 0.25, 1.6), alpha=min(1, ta * 8))
            if i_cta is not None and t >= debuts[i_cta]:
                tc = t - debuts[i_cta]
                _coller_centre(img, cta1, W / 2, 1215, alpha=min(1, tc * 6))
                if cta_mot is not None:
                    _coller_centre(img, cta_mot, W / 2, 1335, 0.8 + 0.2 * ease_out_back(tc / 0.3), alpha=min(1, tc * 6))
                if tc > 0.3:
                    _coller_centre(img, cta2, W / 2, 1450, alpha=min(1, (tc - 0.3) * 5))
            if t < fin_acc or (i_cta is not None and t >= debuts[i_cta]):
                _coller_centre(img, compte, W / 2, H - 370, alpha=0.8)
            if p.kind == "ambiance":
                _coller_centre(img, illus, W / 2, H - 300, alpha=0.7)
            # flash blanc
            if j and trans == "flash" and tl < 0.12:
                blanc = Image.new("RGBA", (W, H), (255, 255, 255, int(255 * (1 - tl / 0.12) * 0.85)))
                img.alpha_composite(blanc)
            if t < 0.07:
                img.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(200 * (1 - t / 0.07)))))
            # étalonnage : vignettage + grain
            rgb = img.convert("RGB")
            rgb = Image.composite(rgb, Image.new("RGB", (W, H), (0, 0, 0)), vign)
            arr = np.asarray(rgb, np.int16) + grains[f % len(grains)]
            proc.stdin.write(arr.clip(0, 255).astype("uint8").tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("ffmpeg : échec de l'encodage vidéo")
        # 6) audio : voix + musique baissée sous la voix + bruitages
        n = int(duree * 44100)
        pv = np.zeros(n, np.float32)
        for (x, _), t0 in zip(voix, debuts):
            i0 = int(t0 * 44100)
            pv[i0:i0 + len(x)] += x[: n - i0]
        fx = np.zeros(n, np.float32)
        for t0, nom in effets:
            s = musique.bruitage(nom).astype(np.float32)
            i0 = max(0, int(t0 * 44100))
            fx[i0:i0 + len(s)] += s[: n - i0] * (0.55 if nom in ("whoosh", "pop") else 0.7)
        _ecrire_wav(str(d / "voix.wav"), pv)
        _ecrire_wav(str(d / "fx.wav"), fx)
        sortie = spec["sortie"]
        filtre = ("[1:a]highpass=f=85,equalizer=f=200:t=q:w=1:g=-2,equalizer=f=3500:t=q:w=1.4:g=4,"
                  "acompressor=threshold=0.08:ratio=4:attack=4:release=90:makeup=2,volume=1.5,asplit=2[vx][cle];"
                  "[2:a]volume=0.32[mu];[mu][cle]sidechaincompress=threshold=0.02:ratio=7:attack=8:release=320[mud];"
                  "[3:a]volume=0.9[fx];[vx][mud][fx]amix=inputs=3:normalize=0:duration=first,"
                  "loudnorm=I=-14:TP=-1.5:LRA=9[a]")
        r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", video, "-i", str(d / "voix.wav"),
                            "-i", str(d / "musique.wav"), "-i", str(d / "fx.wav"), "-filter_complex", filtre,
                            "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                            "-shortest", "-movflags", "+faststart", sortie], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("ffmpeg audio : " + r.stderr[-800:])
        return sortie
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _vignette():
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((x - W / 2) / W) ** 2 + ((y - H / 2) / H) ** 2)
    v = np.clip(1 - (d - 0.32) * 1.1, 0.55, 1.0)
    return Image.fromarray((v * 255).astype("uint8"), "L")


if __name__ == "__main__":
    import json
    import sys
    print("Reel écrit :", fabriquer(json.loads(Path(sys.argv[1]).read_text())))
