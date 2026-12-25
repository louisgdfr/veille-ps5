"""
Boîte de réception partagée du bot Revente.

Telegram ne délivre chaque message qu'une fois (getUpdates + offset) : un seul lecteur
doit donc le lire, puis répartir. Les messages non encore traités sont gardés dans
telegram_boite.json, que chaque agent consulte pour prendre les siens.
"""
import json
import time

import ps5_watcher as base

FICHIER = base.BASE / "telegram_boite.json"


def _bot(cfg: dict) -> tuple[str | None, str]:
    rv = cfg.get("telegram_revente") or {}
    return rv.get("token"), str(rv.get("chat_id", ""))


def _charger() -> list:
    return base.load_json(FICHIER, [])


def _sauver(items: list):
    FICHIER.write_text(json.dumps(items[-200:], ensure_ascii=False))


def relever(cfg: dict) -> list:
    """Lit les nouveaux messages et boutons du propriétaire et les ajoute à la boîte."""
    token, owner = _bot(cfg)
    if not (token and owner):
        return _charger()
    items = _charger()
    try:
        ups = base._telegram(token, "getUpdates", {"timeout": 0,
                                                   "allowed_updates": '["message","callback_query"]'})["result"]
    except Exception as e:
        base.log(f"Boîte Telegram : lecture impossible : {e!r}")
        return items
    if not ups:
        return items
    base._telegram(token, "getUpdates", {"offset": ups[-1]["update_id"] + 1, "timeout": 0})
    for u in ups:
        if "callback_query" in u:
            cq = u["callback_query"]
            if str(cq.get("from", {}).get("id", "")) != owner and str(
                    (cq.get("message") or {}).get("chat", {}).get("id", "")) != owner:
                continue
            items.append({"type": "bouton", "data": cq.get("data", ""), "cq_id": cq.get("id"), "t": time.time()})
            try:
                base._telegram(token, "answerCallbackQuery", {"callback_query_id": cq.get("id"), "text": "Reçu ✅"})
            except Exception:
                pass
        else:
            m = u.get("message") or {}
            if str(m.get("chat", {}).get("id", "")) != owner:
                continue
            photo = (m.get("photo") or [{}])[-1].get("file_id")
            items.append({"type": "photo" if photo else "texte", "texte": (m.get("text") or m.get("caption") or "").strip(),
                          "file_id": photo, "t": time.time()})
    _sauver(items)
    return items


def prendre(cfg: dict, filtre) -> list:
    """Relève puis retire de la boîte les éléments pour lesquels filtre(item) est vrai."""
    items = relever(cfg)
    pris = [i for i in items if filtre(i)]
    if pris:
        _sauver([i for i in items if not filtre(i)])
    return pris


def purger(age_max: float = 2 * 86400):
    _sauver([i for i in _charger() if time.time() - i.get("t", 0) < age_max])
