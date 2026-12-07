"""App settings. Everything you may want to tweak lives here."""

# --- Hotkeys (Windows virtual key codes: F8=0x77, F9=0x78) ---
HOTKEY_ANALYZE = 0x77   # F8 — analyze
HOTKEY_HIDE = 0x78      # F9 — hide the overlay
# Ctrl+Shift+F8 — quit the app

# --- Google Maps ---
# F8 works in any window. If the window title contains one of these words,
# the browser address bar and the Maps UI (address card, minimap) are also blacked out.
WINDOW_TITLE_KEYWORDS = ["Google Maps", "Google Карты", "Карты Google", "Google Mapy"]

# --- Stage 1: country from metas ---
MODEL = "sonnet"   # "sonnet" is fast; "opus" takes the same time on low but uses limits faster
EFFORT = "low"

# --- Stage 2: the spot on the map (it has priority: the country shown = where the dot is) ---
LOCATE_MODEL = "sonnet"
LOCATE_EFFORT = "low"   # "medium" — more accurate, a couple of seconds slower

# Run both stages at the same time. Faster (~2.9s vs ~3.8s median), but the map stage then
# gets no meta hint: on the eval it dropped country accuracy from 75% to 65%.
PARALLEL_STAGES = False

# --- What to capture ---
# "monitor" — the whole screen the active window is on; "window" — the active window only.
CAPTURE_MODE = "monitor"

# --- What to black out so the AI cannot read the address / coordinates ---
# Pixels at 100% scaling, multiplied by the Windows scale (125%, 150%...).
# Browser fullscreen (F11) is detected automatically — then the bar is not blacked out.
BROWSER_BAR = 125  # tabs + address bar (the URL contains coordinates!)
# Areas are measured from the corners of the Google Maps page (below the browser bar):
# (corner, x offset, y offset, width, height); width None = full width
MASKS = [
    ("top-left", 0, 0, 460, 160),       # Street View address card
    ("bottom-left", 0, 0, 360, 260),    # minimap
    ("bottom-right", 0, 0, 120, 340),   # compass, zoom, buttons
    ("bottom-left", 0, 0, None, 32),    # bottom strip: capture date, copyright
]

# --- Overlay ---
OVERLAY_SECONDS = 25        # hide the result after this many seconds
OVERLAY_ALPHA = 0.97        # lower = more see-through
SAVE_LAST_SHOT = True       # save data/last_shot.jpg — exactly what the AI sees
