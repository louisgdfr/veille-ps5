#!/usr/bin/env python3
"""
Reel vertical 1080x1920 façon « créateur TikTok », gratuit (ffmpeg + voix Piper hors ligne).

La voix off rythme tout : chaque phrase = un plan, coupé pile à la fin de la phrase.
  • accroche dans une bulle blanche « texte natif TikTok » en haut
  • sous-titres 2-3 mots à la fois, gros, blancs contour noir (mots clés en jaune)
  • photo qui bouge comme filmée à la main (léger tremblé, petit coup de zoom à chaque coupe),
    alternance photo « carte » sur fond flou et photo plein écran qui défile
  • grain, vignettage, couleurs chaudes ; petit « whoosh » à chaque coupe, ambiance de pièce
  • prix en gros, puis appel à l'action

Usage : python3 reel.py spec.json      (spec : {"sortie", "nom", "prix", "photos": [...], "lignes": [...]})
        python3 reel.py sortie.mp4 "Nom" "Accroche" "Atout1|Atout2" "24,90 €" [photos...]   (ancien format)
Une ligne : {"voix": "texte dit", "role": "accroche|demo|prix|cta", "titre": "texte en haut (optionnel)"}
"""
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import tts

W, H, FPS = 1080, 1920, 30
POLICES = ["/usr/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf",
           "/usr/share/fonts/opentype/montserrat/Montserrat-ExtraBold.otf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf"]
POLICE = next((p for p in POLICES if Path(p).exists()), "")
JAUNE = "0xFFD43B"
COMPTE = "@pepites.drop"
CLES = re.compile(r"(\d|€|euros?|prix|gratuit|personne|tout le monde|incroyable|hypnoti|magique|pépite)", re.I)


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg (code {r.returncode}) : {r.stderr[-1500:]}")
    return r


def _fichier(d: Path, texte: str) -> str:
    f = d / f"t{random.getrandbits(40):x}.txt"
    f.write_text(texte)
    return str(f)


def _morceaux(texte: str) -> list[str]:
    """Découpe une phrase en groupes de 2-3 mots pour les sous-titres."""
    mots = texte.replace("…", "...").split()
    out, cur = [], []
    for m in mots:
        cur.append(m)
        if len(cur) == 3 or (len(cur) >= 2 and re.search(r"[,.!?:]$", m)) or len(" ".join(cur)) > 16:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def _texte(d, t, taille, y, couleur="white", debut=0.0, fin=99.0, bulle=False, pop=True):
    """Un drawtext ; bulle = fond blanc texte noir (style texte natif TikTok)."""
    f = _fichier(d, t)
    style = (f":fontcolor=black:box=1:boxcolor=white@0.96:boxborderw=26" if bulle else
             f":fontcolor={couleur}:borderw=9:bordercolor=black:shadowx=0:shadowy=5:shadowcolor=black@0.5")
    # apparition : fondu rapide + petit glissé vers le haut (la taille animée fait planter ffmpeg 8.0)
    anim = (f":alpha='min(1\\,max(0\\,(t-{debut:.3f})*10))'" if pop else "")
    yy = f"{y}-text_h/2+22*max(0\\,1-(t-{debut:.3f})*8)" if pop else f"{y}-text_h/2"
    return (f"drawtext=fontfile='{POLICE}':textfile='{f}':expansion=none:fontsize={taille}{style}{anim}"
            f":x=(w-text_w)/2:y={yy}:enable='between(t\\,{debut:.3f}\\,{fin:.3f})'")


def _bulle(d, t, taille, y) -> str:
    """Texte natif TikTok : bulle blanche, texte noir, sur plusieurs lignes si besoin."""
    import textwrap
    lignes = textwrap.wrap(t, max(10, int(1500 / taille))) or [t]
    pas = int(taille * 1.55)
    return ",".join(_texte(d, l, taille, y + k * pas, bulle=True, pop=False) for k, l in enumerate(lignes[:3]))


def _sous_titres(d, phrase: str, debut: float, duree: float, y=1430) -> list[str]:
    morceaux = _morceaux(phrase)
    poids = [len(m) + 3 for m in morceaux]
    tot, t, out = sum(poids), debut, []
    for m, p in zip(morceaux, poids):
        dt = duree * p / tot
        txt = m.upper() if len(m) < 14 else m
        taille = min(84, int(960 / (0.66 * max(1, len(txt)) * (1.12 if txt.isupper() else 1))))
        out.append(_texte(d, txt, taille, y, JAUNE if CLES.search(m) else "white", t, t + dt))
        t += dt
    return out


def _plan(d: Path, i: int, duree: float, image: str | None, mode: str, textes: list[str], voix: str | None) -> Path:
    sortie = d / f"plan{i:02d}.mp4"
    n = duree
    ph = random.uniform(0, 6)
    tremble = f"7*sin(t*2.3+{ph:.2f})+4*sin(t*5.7+{ph:.2f})"
    tremble_y = f"6*cos(t*1.9+{ph:.2f})+3*sin(t*4.3)"
    coup = "0.10*max(0,1-t*6)"            # petit coup de zoom à la coupe
    if image and mode == "plein":
        # photo plein écran qui défile doucement (comme un plan filmé)
        sens = random.choice([1, -1])
        fond = (f"[0]scale=-2:{int(H * 1.08)},crop={W}:{H}:x='(iw-ow)/2+{sens}*(iw-ow)/2*(2*t/{n:.2f}-1)*0.9+{tremble}'"
                f":y='(ih-oh)/2+{tremble_y}',scale=w='{W}*(1+{coup})':h='{H}*(1+{coup})':eval=frame,"
                f"crop={W}:{H}")
    elif image and mode == "flou":
        fond = (f"[0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=36:2,"
                f"eq=brightness=-0.32:saturation=1.3,scale=w='trunc({W}*(1.04+0.04*t/{n:.2f})/2)*2':h=-2:eval=frame,"
                f"crop={W}:{H}")
    elif image:
        z = f"(1+0.07*t/{n:.2f}+{coup})"
        fond = (f"[0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:2,"
                f"eq=brightness=-0.16:saturation=1.25[bg];"
                f"[0]scale=980:980:force_original_aspect_ratio=decrease,format=rgba,"
                f"scale=w='trunc(iw*{z}/2)*2':h='trunc(ih*{z}/2)*2':eval=frame[fg];"
                f"[bg][fg]overlay=x='(W-w)/2+{tremble}':y='(H-h)/2-110+{tremble_y}':eval=frame")
    else:
        fond = (f"[0]null")
    filtre = (fond + ",noise=alls=6:allf=t,vignette=angle=PI/5,eq=contrast=1.05:saturation=1.08:gamma_r=1.03,"
              + (",".join(textes) + "," if textes else "") + f"scale={W}:{H},setsar=1,format=yuv420p[v]")
    if image:
        entree = ["-loop", "1", "-framerate", str(FPS), "-t", f"{duree:.3f}", "-i", image]
    else:
        entree = ["-f", "lavfi", "-t", f"{duree:.3f}", "-i",
                  f"gradients=s={W}x{H}:c0=0x1a1410:c1=0x4a3418:x0=0:y0=0:x1={W}:y1={H}:speed=0.03:r={FPS}"]
    # son du plan : voix (si présente) + whoosh de coupe + ambiance de pièce
    audio = ["-f", "lavfi", "-t", f"{duree:.3f}", "-i", "anoisesrc=color=pink:amplitude=0.012:r=44100",
             "-f", "lavfi", "-t", "0.35", "-i", "anoisesrc=color=white:amplitude=0.25:r=44100"]
    if voix:
        audio += ["-i", voix]
    af = ("[1]lowpass=f=900[amb];[2]highpass=f=1200,lowpass=f=6000,afade=t=in:d=0.12,afade=t=out:st=0.12:d=0.23,"
          "volume=0.35[wh];")
    if voix:
        af += ("[3]aresample=44100,highpass=f=90,equalizer=f=3200:t=q:w=1.2:g=3,acompressor=threshold=0.1:ratio=3:"
               "attack=5:release=80,adelay=120|120,volume=1.6[vx];[amb][wh][vx]amix=inputs=3:normalize=0:duration=first")
    else:
        af += "[amb][wh]amix=inputs=2:normalize=0:duration=first"
    af += f",apad,atrim=0:{duree:.3f},aformat=channel_layouts=stereo[a]"
    _run(["ffmpeg", "-y", "-loglevel", "warning", *entree, *audio, "-filter_complex", filtre + ";" + af,
          "-map", "[v]", "-map", "[a]", "-r", str(FPS), "-t", f"{duree:.3f}", "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "17", "-maxrate", "20M", "-bufsize", "40M", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", str(sortie)])
    return sortie


def _part_blanc(image: str) -> float:
    """Part de pixels presque blancs : élevée pour les notices / visuels texte sur fond blanc."""
    try:
        px = subprocess.run(["ffmpeg", "-v", "error", "-i", image, "-vf", "scale=48:48,format=gray", "-frames:v", "1",
                             "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return sum(b > 232 for b in px) / max(1, len(px))
    except Exception:
        return 0.5


def trier_photos(photos: list[str]) -> list[str]:
    """Photos d'ambiance d'abord ; les visuels très blancs (notices, schémas) écartés s'il en reste assez."""
    notes = sorted(((_part_blanc(p), k, p) for k, p in enumerate(photos)))
    bonnes = [p for b, k, p in notes if b < 0.45]
    return (bonnes if len(bonnes) >= 2 else [p for _, _, p in notes])[:5]


def fabriquer_spec(spec: dict) -> str:
    d = Path(tempfile.mkdtemp())
    try:
        photos = trier_photos([p for p in spec.get("photos", []) if p and Path(p).exists()])
        lignes = spec["lignes"]
        plans, k_demo = [], 0
        for i, l in enumerate(lignes):
            role = l.get("role", "demo")
            wav = str(d / f"v{i}.wav")
            dv = tts.dire(l["voix"], wav)
            duree = max(1.6, dv + 0.12 + 0.18)
            textes = []
            if role == "accroche":
                image, mode = (photos[0] if photos else None), "carte"
                textes.append(_bulle(d, l.get("titre") or l["voix"], 60, 230))
                textes.append(_texte(d, COMPTE, 38, H - 300, "white", pop=False))
            elif role == "prix":
                image, mode = (photos[min(1, len(photos) - 1)] if photos else None), "carte"
                textes.append(_bulle(d, "PRIX PÉPITE", 60, 230))
                textes.append(_texte(d, spec["prix"], 170, 1450, JAUNE, 0.12 + dv * 0.45, 99))
            elif role == "cta":
                image, mode = (photos[0] if photos else None), "flou"
                textes += [_texte(d, "Écris « PÉPITE »", 96, 760, "white", 0.1, 99),
                           _texte(d, "en DM 💌".replace(" 💌", ""), 96, 880, "white", 0.25, 99),
                           _texte(d, "Envoi partout en France", 56, 1060, JAUNE, 0.5, 99, pop=False),
                           _texte(d, COMPTE, 46, H - 330, "white", pop=False)]
            else:
                image = photos[(k_demo + 1) % len(photos)] if photos else None
                mode = "plein" if k_demo % 2 == 0 and len(photos) > 1 else "carte"
                k_demo += 1
            if role not in ("cta", "prix"):
                textes += _sous_titres(d, l["voix"], 0.12, dv)
            plans.append(_plan(d, i, duree, image, mode, textes, wav))
        norm = "".join(f"[{k}:v]setsar=1[n{k}];" for k in range(len(plans)))
        liste = norm + "".join(f"[n{k}][{k}:a]" for k in range(len(plans)))
        entrees = [x for p in plans for x in ("-i", str(p))]
        _run(["ffmpeg", "-y", "-loglevel", "warning", *entrees, "-filter_complex",
              f"{liste}concat=n={len(plans)}:v=1:a=1[v][a0];[a0]loudnorm=I=-14:TP=-1.5:LRA=9[a]",
              "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-maxrate", "7M", "-bufsize", "14M",
              "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
              "-movflags", "+faststart", spec["sortie"]])
        return spec["sortie"]
    finally:
        shutil.rmtree(d, ignore_errors=True)


ACCENTS = {"arreter": "arrêter", "prenom": "prénom", "idee": "idée", "ecran": "écran", "tres": "très",
           "deja": "déjà", "decor": "décor", "deco": "déco", "eclaire": "éclaire", "lumiere": "lumière",
           "cle": "clé", "cles": "clés", "personnalise": "personnalisé", "a besoin": "a besoin", "ete": "été",
           "cafe": "café", "bebe": "bébé", "generation": "génération", "noel": "Noël", "elegant": "élégant",
           "precis": "précis", "reve": "rêve", "fenetre": "fenêtre", "tete": "tête", "fete": "fête",
           "detente": "détente", "magnetique": "magnétique", "anti-stress": "anti-stress", "etoile": "étoile",
           "etoiles": "étoiles", "creer": "créer", "cree": "crée", "melange": "mélange", "pres": "près"}


def accents(t: str) -> str:
    """Remet les accents des mots courants (les textes de la liste de recherche n'en ont pas)."""
    return re.sub(r"\b(\w+)\b", lambda m: (lambda r: r.capitalize() if m.group(1)[0].isupper() else r)(
        ACCENTS.get(m.group(1).lower(), m.group(1))) if m.group(1).lower() in ACCENTS else m.group(1), t)


# Caractéristiques reconnues dans un titre de fiche produit -> phrase parlée naturelle
TRAITS = [
    (r"\b(16|256) ?(couleurs|colors|rgb|rvb)|\brgb\b|\brvb\b|multicolore", "Ça change de couleur comme tu veux."),
    (r"\b(\d{1,2}) ?(couleurs|colors)\b", "{0} couleurs au choix, selon ton humeur."),
    (r"telecommande|remote", "Tu contrôles tout depuis ton canapé."),
    (r"bluetooth", "Ça se connecte à ton téléphone en Bluetooth."),
    (r"tactile", "Et tout se fait du bout des doigts."),
    (r"rechargeable|batterie|sans fil|usb.?c", "Sans fil, ça se recharge en USB."),
    (r"minuterie|timer|arret automatique", "Ça s'éteint tout seul, parfait pour s'endormir."),
    (r"magnetique|aimant", "Ça tient tout seul grâce aux aimants."),
    (r"levitation|flottant|antigravit", "Ça flotte littéralement dans les airs."),
    (r"projection|projecteur|projette", "Et ça projette tout sur ton plafond."),
    (r"musique|haut.?parleur|enceinte|speaker", "Et en plus, ça fait enceinte pour ta musique."),
    (r"pliable|portable|poche|mini\b", "Tout petit, ça tient partout."),
    (r"personnalis", "Et c'est personnalisable à ton nom."),
    (r"humidificateur|brume|diffuseur", "Ça diffuse une brume douce, l'ambiance est folle."),
]


def atouts_du_titre(titre: str) -> list[str]:
    """« Lampe LED 16 couleurs télécommande rechargeable » -> 2-3 phrases d'atouts concrets."""
    import unicodedata
    t = unicodedata.normalize("NFKD", titre or "").encode("ascii", "ignore").decode().lower()
    out = []
    audio = re.search(r"enceinte|platine|tourne.?disque|casque|ecouteur|haut.?parleur", t)
    for motif, phrase in TRAITS:
        m = re.search(motif, t)
        if m and audio and ("enceinte" in phrase or "projette" in phrase):
            continue                                       # « en plus ça fait enceinte » n'a pas de sens pour une enceinte
        if m:
            try:
                p = phrase.format(*[g for g in m.groups() if g])
            except (IndexError, KeyError):
                p = phrase
            if p not in out and not (out and "couleur" in p and any("couleur" in x for x in out)):
                out.append(p)
    return out[:3]


ACCROCHES = [
    (r"platine|vinyl|tourne.?disque|enceinte|casque|ecouteur|speaker", [
        "Monte le son, et regarde ça.", "Ta chambre mérite un vrai coin musique.", "Le petit coin musique dont tu rêves."]),
    (r"lamp|lumi|veilleuse|projecteur|galax|etoile|néon|neon|led|aurore|lune", [
        "Regarde ce que ça donne quand tu éteins la lumière.", "Ta chambre va plus jamais être la même.",
        "Le genre de lumière qui calme direct.", "Éteins la lumière, et regarde."]),
    (r"anti.?stress|fidget|squish|sable|sablier|slime|satisf|magn", [
        "Je te préviens, c'est hyper satisfaisant.", "Impossible de lâcher ce truc.", "Ça, c'est hypnotisant."]),
    (r"cuisine|cafe|café|tasse|mug|verre|bouteille|gourde", [
        "Petit truc de cuisine que je connaissais pas.", "Ça, ça va servir tous les jours."]),
    (r"bureau|clavier|souris|telephone|téléphone|chargeur|ecran|écran", [
        "Ton bureau mérite ça.", "Petit upgrade pour ton bureau."]),
]
ACCROCHES_TOUS = ["Je savais même pas que ça existait.", "Ok, je comprends pourquoi tout le monde en parle.",
                  "Petite trouvaille de la semaine, regarde.", "Si tu cherches une idée cadeau, regarde ça.",
                  "Attends, t'as déjà vu ce truc ?"]
PRESENTATIONS = ["Regarde-moi ça : {nom}.", "Je te présente : {nom}.", "{Nom}.", "Le truc en question : {nom}."]
AVIS = ["Franchement, pour le prix, c'est cadeau.", "Parfait en cadeau, ou juste pour toi.",
        "Le genre de truc qu'on montre à tout le monde.", "Simple, mais ça fait son effet."]


def script(nom: str, accroche: str, atouts: list[str], prix: str) -> list[dict]:
    """Script parlé façon créateur, ton naturel (pas de fausses promesses, pas de « tout le monde
    me demande ») : accroche adaptée au produit, présentation, 1-2 atouts concrets, avis, prix, DM."""
    import unicodedata
    nom_c = accents(nom.strip().rstrip("."))
    acc = accents((accroche or "").strip().rstrip("."))
    atouts = [accents(a) for a in atouts]
    brut = unicodedata.normalize("NFKD", nom_c.lower()).encode("ascii", "ignore").decode()
    choix = next((h for motif, h in ACCROCHES if re.search(motif, brut)), None) or ACCROCHES_TOUS
    if random.random() < 0.3:
        choix = ACCROCHES_TOUS
    phrase = random.choice(choix)
    lignes = [{"role": "accroche", "voix": phrase, "titre": acc or phrase}]   # sans accroche rédigée : on lit ce qui est écrit
    pres = random.choice(PRESENTATIONS)
    lignes.append({"role": "demo", "voix": pres.format(nom=nom_c.lower(), Nom=nom_c[:1].upper() + nom_c[1:].lower())})
    bons = [x for x in atouts if x and not re.search(r"[%+]|\d{3,}|\bpost\b", x) and len(x) < 90]
    for a in bons[:2]:
        a = a.strip().rstrip(".")
        lignes.append({"role": "demo", "voix": a[0].upper() + a[1:] + "."})
    m = re.match(r"\s*(\d+)", prix or "")
    cher = bool(m) and int(m.group(1)) >= 40                 # « c'est cadeau » seulement pour un petit prix
    lignes.append({"role": "demo", "voix": random.choice([a for a in AVIS if not (cher and "pour le prix" in a)])})
    pv = prix_parle(prix)
    lignes.append({"role": "prix", "voix": random.choice([f"Et c'est {pv}.", f"Le prix ? {pv}.", f"Tout ça pour {pv}."])})
    mot = mot_cle(nom_c).lower()
    lignes.append({"role": "cta", "voix": random.choice([
        f"Commente « {mot} », je t'envoie moins dix pour cent.",
        f"Tu le veux ? Commente « {mot} »."])})
    return lignes


def prix_parle(prix: str) -> str:
    """« 19,90 € » -> « 19 euros 90 » (sinon les voix lisent « 19 euros et 90 centimes d'euros »)."""
    m = re.match(r"\s*(\d+)(?:[,.](\d{1,2}))?", prix or "")
    if not m:
        return prix
    e, c = m.group(1), (m.group(2) or "").ljust(2, "0") if m.group(2) else ""
    return f"{e} euros {int(c)}" if c and int(c) else f"{e} euros"


GENERIQUES = {"mini", "petit", "petite", "set", "kit", "lot", "porte", "bag", "led", "new", "super", "smart", "pack",
              "3d", "home", "retro", "vintage", "bluetooth", "portable", "original", "sans", "tourne", "table", "le", "la", "les", "un", "une", "de", "du", "des", "en", "a", "pour", "avec", "et"}


OBJETS = {"lampe", "enceinte", "platine", "vinyle", "projecteur", "veilleuse", "casque", "montre", "miroir", "tasse", "mug", "gourde",
          "sac", "clavier", "manette", "console", "horloge", "réveil", "diffuseur", "humidificateur", "parfum", "bague", "collier",
          "bracelet", "guirlande", "néon", "aquarium", "sablier", "tableau", "chargeur", "support", "coussin", "plaid", "figurine",
          "brosse", "lunette", "appareil", "caméra", "drone", "robot", "ventilateur", "cafetière", "mixeur", "blender", "jeu", "puzzle"}


def mot_cle(nom: str) -> str:
    """Le mot à commenter (« LAMPE », « PROJECTEUR »…) : premier mot parlant du nom du produit."""
    mots = re.findall(r"[A-Za-zÀ-ÿ'’-]+", nom or "")
    for m in mots:                                         # d'abord un vrai nom d'objet
        if re.sub(r"s$", "", accents(m).lower()) in OBJETS:
            return re.sub(r"[sS]$", "", accents(m)).upper()
    for m in mots:
        if len(m) >= 4 and m.lower() not in GENERIQUES:
            return m.upper()
    return (mots[0] if mots else "PÉPITE").upper()


def fabriquer(sortie, nom, accroche, atouts, prix, photos, voix="naturelle", hauteur=0.0, videos=None, genre="homme", ambiances=None) -> str:
    """Montage v3 (vraie vidéo : détourage, parallaxe, transitions, musique) ; ancien montage en secours.
    voix : « piper » (synthèse) ou « clone » (ta voix, depuis ton message vocal)."""
    if not [p for p in photos or [] if p and Path(p).exists()] and not videos:
        raise RuntimeError("aucune image du produit : pas de Reel vide")
    spec = {"sortie": sortie, "nom": nom, "prix": prix, "photos": photos, "lignes": script(nom, accroche, atouts, prix),
            "voix": voix, "hauteur": hauteur, "videos": videos or [], "genre": genre,
            "ambiances": ambiances or [], "cta1": "COMMENTE", "cta_mot": f"« {mot_cle(nom)} »", "cta2": "-10 % pour toi en DM"}
    try:
        import montage
        return montage.fabriquer(spec)
    except Exception as e:
        import traceback
        traceback.print_exc()
        print("montage v3 en échec, ancien montage :", e)
        return fabriquer_spec(spec)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 1 and a[0].endswith(".json"):
        print("Reel écrit :", fabriquer_spec(json.loads(Path(a[0]).read_text())))
    else:
        fabriquer(a[0], a[1], a[2], [x for x in a[3].split("|") if x], a[4], a[5:])
        print("Reel écrit :", a[0])
