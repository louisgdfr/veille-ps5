"""
Musique de fond originale, générée par programme (numpy) : aucun droit d'auteur, aucun téléchargement,
et le tempo est connu à l'avance, ce qui permet de caler les coupes du montage sur les temps.

  composer("sortie.wav", duree=20, style="pop", graine=3) -> {"bpm": 112, "temps": [0.0, 0.536, ...]}
Styles : pop (énergique), lofi (doux, chaleureux), trap (moderne, basse lourde).
"""
import random
import wave

import numpy as np

SR = 44100
# équilibre pensé pour les haut-parleurs de téléphone (le grave y disparaît : on met le médium en avant)
MIX = {"kick": 0.8, "caisse": 1.5, "charley": 3.5, "accords": 1.8, "pluck": 2.2, "basse": 0.7}
NOTES = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
# progressions en degrés (demi-tons depuis la tonique, accord = fondamentale + intervalles)
PROGRESSIONS = [
    [(9, "m"), (5, "M"), (0, "M"), (7, "M")],        # vi IV I V
    [(0, "M"), (7, "M"), (9, "m"), (5, "M")],        # I V vi IV
    [(5, "M7"), (4, "m7"), (2, "m7"), (0, "M7")],    # IVmaj7 iii7 ii7 Imaj7 (lofi)
    [(9, "m7"), (2, "m7"), (7, "7"), (0, "M7")],     # vi ii V I
]
INTERVALLES = {"M": [0, 4, 7], "m": [0, 3, 7], "M7": [0, 4, 7, 11], "m7": [0, 3, 7, 10], "7": [0, 4, 7, 10]}


def _f(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _env(n, a=0.005, d=0.3, s=0.0, r=0.05, dur=None):
    """Enveloppe ADSR simple sur n échantillons."""
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(a, 1e-4))
    dec = s + (1 - s) * np.exp(-(t - a).clip(0) / max(d, 1e-4))
    e = np.where(t < a, e, dec)
    if dur is not None:
        e *= np.clip(1 - (t - dur) / max(r, 1e-4), 0, 1)
    return e


def _passe_bas(x, fc):
    """Filtre passe-bas à un pôle (fc peut être un tableau : balayage)."""
    fc = np.broadcast_to(np.asarray(fc, dtype=float), x.shape)
    a = np.exp(-2 * np.pi * fc / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):          # boucle courte : utilisée seulement sur de petits sons
        acc = (1 - a[i]) * x[i] + a[i] * acc
        y[i] = acc
    return y


def _pb_rapide(x, fc):
    """Passe-bas à fréquence fixe, vectorisé par FFT (pour les longues pistes)."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X *= 1 / np.sqrt(1 + (f / fc) ** 4)
    return np.fft.irfft(X, len(x))


def _ph_rapide(x, fc):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X *= 1 / np.sqrt(1 + (fc / np.maximum(f, 1)) ** 4)
    return np.fft.irfft(X, len(x))


def kick(dur=0.45, grave=1.0):
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 42 + 110 * np.exp(-t / 0.035)
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(ph) * np.exp(-t / (0.22 * grave))
    x[:220] += np.random.uniform(-1, 1, 220) * np.linspace(0.5, 0, 220)   # attaque
    return np.tanh(x * 1.6) * 0.9


def caisse(dur=0.25, claque=False):
    n = int(SR * dur)
    t = np.arange(n) / SR
    bruit = _ph_rapide(np.random.uniform(-1, 1, n), 1200) * np.exp(-t / (0.06 if claque else 0.09))
    if claque:                                   # clap : 3 petites rafales
        for k in (0.0, 0.011, 0.022):
            i = int(k * SR)
            bruit[i:i + 300] *= 1.8
    ton = np.sin(2 * np.pi * 185 * t) * np.exp(-t / 0.05) * (0.2 if claque else 0.5)
    return (bruit * 0.7 + ton) * 0.6


def charley(dur=0.06, ouvert=False):
    n = int(SR * (0.25 if ouvert else dur))
    t = np.arange(n) / SR
    return _ph_rapide(np.random.uniform(-1, 1, n), 7000) * np.exp(-t / (0.09 if ouvert else 0.018)) * 0.35


def piano(midi, dur, vel=0.5):
    """Piano électrique (FM douce) : chaleureux, idéal lofi/pop."""
    n = int(SR * (dur + 0.6))
    t = np.arange(n) / SR
    f = _f(midi)
    mod = np.sin(2 * np.pi * f * 2 * t) * 1.2 * np.exp(-t / 0.4)
    x = np.sin(2 * np.pi * f * t + mod) * _env(n, 0.004, 0.9, 0.25, 0.35, dur)
    x += 0.25 * np.sin(2 * np.pi * f * 2.001 * t) * np.exp(-t / 0.25)
    return x * vel


def nappe(midi, dur, vel=0.35):
    """Nappe de cordes synthétiques (scies désaccordées filtrées)."""
    n = int(SR * (dur + 0.5))
    t = np.arange(n) / SR
    x = sum(((t * _f(midi) * (1 + d)) % 1 * 2 - 1) for d in (-0.006, 0.0, 0.0071))
    x = _pb_rapide(x, 1800) * _env(n, 0.25, 1.0, 0.8, 0.4, dur)
    return x * vel / 3


def pluck(midi, dur=0.22, vel=0.4):
    n = int(SR * (dur + 0.25))
    t = np.arange(n) / SR
    x = ((t * _f(midi)) % 1 * 2 - 1) + 0.5 * np.sign(np.sin(2 * np.pi * _f(midi) * 1.002 * t))
    x = _pb_rapide(x, 2600) * np.exp(-t / 0.12)
    return x * vel * 0.5


def basse(midi, dur, vel=0.6, sub=False):
    n = int(SR * (dur + 0.05))
    t = np.arange(n) / SR
    f = _f(midi)
    if sub:                                     # 808 : sinus grave qui glisse légèrement
        x = np.sin(2 * np.pi * np.cumsum(f * (1 + 0.5 * np.exp(-t / 0.03))) / SR)
        x = np.tanh(x * 2.2) * _env(n, 0.003, dur * 0.9, 0.6, 0.05, dur)
    else:
        x = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t) + 0.12 * ((t * f) % 1 * 2 - 1)
        x *= _env(n, 0.006, 0.35, 0.55, 0.06, dur)
    return x * vel


def _poser(piste, son, t, gain=1.0, pan=0.0):
    i = int(t * SR)
    if i >= piste.shape[1]:
        return
    son = son[: piste.shape[1] - i]
    g = gain * np.array([np.sqrt(0.5 * (1 - pan)), np.sqrt(0.5 * (1 + pan))]) * np.sqrt(2)
    piste[:, i:i + len(son)] += g[:, None] * son[None, :]


def _reverbe(x, duree=1.8, mix=0.18):
    n = int(SR * duree)
    ir = np.random.randn(2, n) * np.exp(-np.arange(n) / SR / (duree / 6))[None, :]
    ir[:, : int(0.012 * SR)] = 0
    L = x.shape[1] + n
    taille = 1 << (L - 1).bit_length()
    out = np.empty((2, x.shape[1]))
    for c in range(2):
        y = np.fft.irfft(np.fft.rfft(x[c], taille) * np.fft.rfft(ir[c], taille), taille)[: x.shape[1]]
        out[c] = y / (np.abs(y).max() + 1e-9)
    return x + mix * out * np.abs(x).max()


def composer(sortie: str, duree: float = 20.0, style: str = "pop", graine: int | None = None) -> dict:
    rnd = random.Random(graine)
    np.random.seed(rnd.randrange(1 << 30))
    bpm = {"pop": rnd.choice([108, 112, 116, 120]), "lofi": rnd.choice([78, 82, 86]), "trap": rnd.choice([136, 140, 144])}[style]
    tonique = 48 + NOTES[rnd.choice(["C", "D", "E", "F", "G", "A"])]
    prog = rnd.choice(PROGRESSIONS[2:] if style == "lofi" else PROGRESSIONS)
    temps = 60.0 / bpm
    n_mes = int(np.ceil(duree / (temps * 4))) + 1
    piste = np.zeros((2, int(SR * (n_mes * 4 * temps + 2))))
    swing = 0.06 if style == "lofi" else 0.0
    K = kick(grave=1.4 if style == "trap" else 1.0) * MIX["kick"]
    for mes in range(n_mes):
        racine, qual = prog[mes % len(prog)]
        accord = [tonique + racine + i for i in INTERVALLES[qual]]
        t0 = mes * 4 * temps
        intro = mes == 0
        # --- batterie
        if style == "trap":
            kicks = [0, 1.5, 2.75] if mes % 2 == 0 else [0, 0.75, 2.5]
            for b in kicks:
                _poser(piste, K, t0 + b * temps, 0.95)
            for b in (1, 3):
                _poser(piste, caisse(claque=True), t0 + b * temps, 0.7 * MIX["caisse"])
            pas = [k * 0.25 for k in range(16)]
            if mes % 2 == 1:                                    # roulement de charley typique
                pas += [3 + k / 6 for k in range(6)]
            for b in pas:
                _poser(piste, charley(), t0 + b * temps, 0.5 * rnd.uniform(0.6, 1) * MIX["charley"], pan=0.3)
        else:
            for b in (0, 1, 2, 3) if style == "pop" else (0, 2.5):
                if not (intro and b > 0):
                    _poser(piste, K, t0 + b * temps, 0.9 if style == "pop" else 0.75)
            for b in (1, 3):
                if not intro:
                    _poser(piste, caisse(claque=style == "pop"), t0 + b * temps, (0.55 if style == "pop" else 0.4) * MIX["caisse"])
            for k in range(8):
                b = k * 0.5 + (swing / temps if k % 2 else 0)
                _poser(piste, charley(ouvert=(style == "pop" and k % 2 == 1)), t0 + b * temps,
                       (0.32 if k % 2 else 0.22) * rnd.uniform(0.7, 1.0) * MIX["charley"], pan=0.35)
        # --- harmonie
        if style == "lofi":
            for i, m in enumerate(accord):
                _poser(piste, piano(m + 12, 4 * temps * 0.95, 0.22), t0 + i * 0.012, MIX["accords"], pan=-0.2 + 0.13 * i)
        else:
            for i, m in enumerate(accord):
                _poser(piste, nappe(m + 12, 4 * temps, 0.28), t0, MIX["accords"], pan=-0.4 + 0.4 * i)
        if style == "pop" and not intro:                      # arpège pluck en doubles croches
            motif = [0, 1, 2, 1, 2, 0, 1, 2]
            for k in range(16):
                m = accord[motif[k % 8] % len(accord)] + 24
                _poser(piste, pluck(m), t0 + k * 0.25 * temps, 0.5 * (1 if k % 4 == 0 else 0.7) * MIX["pluck"], pan=0.25 if k % 2 else -0.25)
        # --- basse
        if style == "trap":
            _poser(piste, basse(tonique + racine - 12, 3.5 * temps, 0.75, sub=True), t0, MIX["basse"] * 0.5)
        elif style == "lofi":
            _poser(piste, basse(tonique + racine - 12, 2 * temps, 0.5), t0, MIX["basse"])
            _poser(piste, basse(tonique + racine - 12 + 7, 1.5 * temps, 0.4), t0 + 2.5 * temps, MIX["basse"])
        elif not intro:
            for b in (0, 1.5, 2, 3.5):
                _poser(piste, basse(tonique + racine - 12, 0.45 * temps, 0.55), t0 + b * temps, MIX["basse"])
    # pompe de sidechain : tout (sauf le kick lui-même, déjà posé) respire avec les temps
    t = np.arange(piste.shape[1]) / SR
    phase = (t % temps) / temps
    pompe = 1 - (0.35 if style != "lofi" else 0.15) * np.exp(-phase * 7)
    piste *= pompe[None, :]
    if style == "lofi":                                         # craquements de vinyle + chaleur
        crac = np.zeros(piste.shape[1])
        idx = np.random.randint(0, len(crac), int(duree * 25))
        crac[idx] = np.random.uniform(-0.3, 0.3, len(idx))
        piste += crac[None, :] * 0.15
        piste = np.stack([_pb_rapide(piste[c], 5500) for c in range(2)])
    piste = _reverbe(piste, 1.6 if style == "lofi" else 1.2, 0.12)
    n = int(SR * duree)
    piste = piste[:, :n]
    fondu = int(SR * 1.2)
    piste[:, -fondu:] *= np.linspace(1, 0, fondu)[None, :]
    piste = np.tanh(piste / (np.abs(piste).max() + 1e-9) * 1.3)
    piste = piste / (np.abs(piste).max() + 1e-9) * 0.89
    with wave.open(sortie, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((piste.T * 32767).astype("<i2").tobytes())
    return {"bpm": bpm, "temps": [round(k * temps, 4) for k in range(int(duree / temps) + 1)], "style": style}


# ---------- bruitages (coupes, apparitions, prix)
def bruitage(nom: str) -> np.ndarray:
    if nom == "whoosh":                     # souffle qui balaye du grave vers l'aigu
        n = int(SR * 0.42)
        t = np.arange(n) / SR
        bruit = np.random.uniform(-1, 1, n)
        fc = 300 + 5000 * (t / t[-1]) ** 1.5
        x = _passe_bas(bruit, fc) * np.sin(np.pi * t / t[-1]) ** 2
        return x / (np.abs(x).max() + 1e-9) * 0.5
    if nom == "pop":                        # petite bulle (apparition de texte)
        n = int(SR * 0.09)
        t = np.arange(n) / SR
        return np.sin(2 * np.pi * np.cumsum(500 + 900 * t / t[-1]) / SR) * np.exp(-t / 0.025) * 0.45
    if nom == "ding":                       # clochette pour le prix
        n = int(SR * 1.2)
        t = np.arange(n) / SR
        x = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t / d) for f, a, d in
                [(1318.5, 0.6, 0.5), (1975.5, 0.35, 0.35), (2637, 0.2, 0.2), (3951, 0.1, 0.1)])
        return x * 0.5
    if nom == "boum":                       # impact grave (accroche, révélation)
        x = kick(0.7, 1.8)
        n = len(x)
        x += np.random.uniform(-1, 1, n) * np.exp(-np.arange(n) / SR / 0.04) * 0.3
        return x * 0.8
    if nom == "montee":                     # riser avant le prix
        n = int(SR * 1.0)
        t = np.arange(n) / SR
        x = _passe_bas(np.random.uniform(-1, 1, n), 400 + 7000 * (t / t[-1]) ** 2) * (t / t[-1]) ** 2
        x += 0.3 * np.sin(2 * np.pi * np.cumsum(200 + 900 * (t / t[-1]) ** 2) / SR) * (t / t[-1])
        return x / (np.abs(x).max() + 1e-9) * 0.4
    if nom == "clic":
        n = int(SR * 0.03)
        return np.random.uniform(-1, 1, n) * np.exp(-np.arange(n) / SR / 0.004) * 0.5
    raise ValueError(nom)


if __name__ == "__main__":
    import sys
    st = sys.argv[1] if len(sys.argv) > 1 else "pop"
    print(composer(f"musique_{st}.wav", 20, st, int(sys.argv[2]) if len(sys.argv) > 2 else 1))
