#!/usr/bin/env python3
"""
Fabrique un Reel vertical (1080x1920, ~12 s, sans musique : le son tendance s'ajoute dans Instagram)
à partir de 0 à 3 photos du produit, avec ffmpeg.

Plans : accroche (2,5 s) → démonstration photo par photo avec zoom lent → prix → appel à l'action.
Sans photo : fond dégradé animé et texte seul.

Usage : python3 reel.py sortie.mp4 "Nom" "Accroche" "Atout 1|Atout 2" "24,90 €" [photo1 photo2 photo3]
"""
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

W, H, FPS = 1080, 1920, 30
POLICES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf"]
POLICE = next((p for p in POLICES if Path(p).exists()), "")
OR = "0xE8B44A"
COMPTE = "@pepites.drop"


def _txt(dossier: Path, nom: str, texte: str, largeur: int) -> str:
    f = dossier / f"{nom}.txt"
    f.write_text("\n".join(textwrap.wrap(texte, largeur)) or " ")
    return str(f)


def _draw(fichier: str, taille: int, y: str, couleur="white", debut=0.0, fond=False) -> str:
    boite = ":box=1:boxcolor=black@0.55:boxborderw=24" if fond else ""
    return (f"drawtext=fontfile='{POLICE}':textfile='{fichier}':fontsize={taille}:fontcolor={couleur}"
            f":borderw=5:bordercolor=black@0.8:line_spacing=12:x=(w-text_w)/2:y={y}{boite}"
            f":alpha='if(lt(t,{debut}),0,min(1,(t-{debut})*4))'")


def _plan(dossier: Path, i: int, duree: float, image: str | None, textes: list[str]) -> Path:
    sortie = dossier / f"plan{i}.mp4"
    n = int(duree * FPS)
    if image:
        entree = ["-loop", "1", "-t", str(duree), "-i", image]
        fond = (f"[0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=40:2,"
                f"eq=brightness=-0.25[bg];"
                f"[0]scale=960:960:force_original_aspect_ratio=decrease,pad=960:960:(ow-iw)/2:(oh-ih)/2:color=white,"
                f"zoompan=z='1+0.12*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s=960x960:fps={FPS}[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2+60")
    else:
        entree = ["-f", "lavfi", "-t", str(duree), "-i",
                  f"gradients=s={W}x{H}:c0=0x141414:c1=0x3a2a10:x0=0:y0=0:x1={W}:y1={H}:speed=0.02:r={FPS}"]
        fond = "[0]null"
    filtre = fond + ("," + ",".join(textes) if textes else "") + f",format=yuv420p[v]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *entree, "-filter_complex", filtre, "-map", "[v]",
                    "-r", str(FPS), "-t", str(duree), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    str(sortie)], check=True)
    return sortie


def fabriquer(sortie: str, nom: str, accroche: str, atouts: list[str], prix: str, photos: list[str]) -> str:
    d = Path(tempfile.mkdtemp())
    try:
        photos = [p for p in photos if p and Path(p).exists()][:3]
        p0 = photos[0] if photos else None
        plans = [_plan(d, 0, 2.6, p0, [_draw(_txt(d, "acc", accroche, 16), 92, "260", fond=True),
                                        _draw(_txt(d, "cpt", COMPTE, 30), 44, "h-220", OR)])]
        demo = photos or [None]
        par = max(2.2, 5.2 / len(demo))
        for k, ph in enumerate(demo):
            at = atouts[k % len(atouts)] if atouts else nom
            plans.append(_plan(d, k + 1, par, ph, [_draw(_txt(d, f"nom{k}", nom, 20), 70, "200", OR, fond=True),
                                                   _draw(_txt(d, f"at{k}", at, 22), 62, "h-420", debut=0.3, fond=True)]))
        pl = photos[-1] if photos else None
        plans.append(_plan(d, 8, 2.6, pl, [_draw(_txt(d, "p1", "Prix pépite", 30), 64, "300", fond=True),
                                           _draw(_txt(d, "p2", prix, 12), 170, "h-560", OR, debut=0.25, fond=True)]))
        plans.append(_plan(d, 9, 2.4, None, [_draw(_txt(d, "c1", "Écris PÉPITE en DM", 14), 96, "(h-text_h)/2-160"),
                                             _draw(_txt(d, "c2", "Envoi partout en France", 26), 54, "(h-text_h)/2+140", OR, 0.3),
                                             _draw(_txt(d, "c3", COMPTE, 30), 50, "h-260")]))
        liste = d / "liste.txt"
        liste.write_text("".join(f"file '{p}'\n" for p in plans))
        duree = sum(float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                          "csv=p=0", str(p)], capture_output=True, text=True).stdout or 0)
                    for p in plans)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(liste),
                        "-f", "lavfi", "-t", f"{duree:.2f}", "-i", "anullsrc=r=44100:cl=stereo",
                        "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart", sortie], check=True)
        return sortie
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    fabriquer(a[0], a[1], a[2], [x for x in a[3].split("|") if x], a[4], a[5:])
    print("Reel écrit :", a[0])
