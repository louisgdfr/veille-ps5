"""Essai (sans rien envoyer) : découverte AliExpress + vérification des meilleures idées."""
import pepites_agent as pa
etat = {"produits": {}, "decouvertes": []}
pa.decouvrir_ali(etat, n_themes=3)
for d in etat["decouvertes"]:
    print("DÉCOUVERTE", d["score"], d["q"], d["prix_achat"], d["pourquoi"][:60])
pa.enrichir(etat, n=8)
for c in pa.candidats(etat)[:15]:
    a = etat["ali"].get(pa._id(c["q"]))
    print(f"{c.get('score')} -> {pa.score_reel(c, a)}", c["q"], a and (a.get("prix"), a.get("vendus")))
