"""Where everything lives: bundled files in app/, your own files next to it."""
import os

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
DATA = os.path.join(APP, "data")                        # names and tables made from the game's files
ICONS = os.path.join(APP, "icons")
HISTORY = os.path.join(ROOT, "history")                 # one JSON file per fight
USER = os.path.join(ROOT, "user")                       # settings, learned key, log
SETTINGS = os.path.join(USER, "settings.json")
KEY_CACHE = os.path.join(USER, "key_table.bin")         # the key last learned from the traffic
KEY_SEED = os.path.join(DATA, "key_table.bin")          # shipped key: the first start decodes at once
LOG = os.path.join(USER, "rekkfy.log")
