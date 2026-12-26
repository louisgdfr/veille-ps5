"""Essai de bout en bout SANS publication : trouve les photos, monte le Reel, l'envoie sur le bot Pépites."""
import json, time
import ps5_watcher as base
import pepites_agent as pa
cfg = base.load_config()
cands = json.load(open("pepites_candidats.json"))
c = next(x for x in cands if x["q"] == "lampe sablier projection")
etat = {"produits": {"essai": {"q": c["q"], "statut": "fabrication", "photos": [], "t": time.time(), "c": c, "prix": "29,90 €"}}}
pa.ETAT = base.BASE / "essai_etat.json"
pa.envoyer(cfg, "🧪 Essai n°2 du nouveau Reel (NON publié ; le n°1 avait pris le mauvais produit, c'est corrigé) : photos trouvées seules, voix off, sous-titres. Dis-moi ce que tu en penses !")
t0 = time.time()
pa.fabriquer_reel(cfg, etat, "essai", False)
print(f"Total : {time.time() - t0:.0f} s", etat["produits"]["essai"].get("ali"))
