import json
import os
from pathlib import Path

HOME = Path(__file__).resolve().parent
DATA = Path(os.getenv("CABINET_DATA_DIR", HOME)).resolve()


def config(home=HOME, sim=False):
    path = home / ("config.example.json" if sim else "config.json")
    cfg = (
        json.loads(path.read_text(encoding="utf-8-sig"))
        if path.is_file()
        else {"patients": {}}
    )
    if not sim and os.getenv("WHATSAPP_PHONE_NUMBER_ID"):
        cfg["doctor"] = os.environ["WHATSAPP_PHONE_NUMBER_ID"]
    cfg.setdefault("doctor", None)
    for p in cfg["patients"].values():
        p["path"] = str(home / p["path"])
    return cfg
