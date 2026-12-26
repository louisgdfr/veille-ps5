"""Outil ponctuel : état des comptes Zernio + lien pour relier Instagram @pepites.drop.
Le lien d'autorisation est envoyé sur le bot Pépites (jamais dans les journaux GitHub, qui sont publics)."""
import tiktok, pepites_agent as pa
import ps5_watcher as base
cfg = base.load_config()
comptes = tiktok._req("/accounts")
liste = comptes.get("accounts") or comptes.get("data") or []
print("COMPTES", [(c.get("platform"), c.get("username"), c.get("status")) for c in liste])
if any(c.get("platform") == "instagram" for c in liste):
    pa.envoyer(cfg, "✅ Instagram est déjà relié à Zernio : les réponses automatiques aux DM sont actives.")
else:
    prof = tiktok._req("/profiles")
    profils = prof.get("profiles") or prof.get("data") or []
    pid = (profils[0].get("_id") or profils[0].get("id")) if profils else None
    r = tiktok._req("/connections", {"platform": "instagram", "profileId": pid, "loginMethod": "instagram_login"})
    url = r.get("authUrl") or (r.get("data") or {}).get("authUrl")
    print("LIEN", "obtenu" if url else f"absent : {str(r)[:200]}")
    if url:
        pa.envoyer(cfg, "🔗 Pour relier Instagram @pepites.drop à Zernio (réponses auto aux DM) : ouvre ce lien, "
                        "connecte-toi avec @pepites.drop (pas un autre compte !) et accepte.\n\n" + url)
