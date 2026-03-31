# ============================================================
#  cs2-clipper — config.py
#  Tous les paramètres du projet en un seul endroit.
# ============================================================

import os
from pathlib import Path

# ── Chemins ─────────────────────────────────────────────────
BASE_DIR    = Path(__file__).parent
DEMOS_DIR   = BASE_DIR / "demos"          # .dem à traiter
OUTPUT_DIR  = BASE_DIR / "output"         # clips MP4 finaux
FRAMES_DIR  = BASE_DIR / "frames"         # dump TGA temporaire (créé dynamiquement)
LOGS_DIR    = BASE_DIR / "logs"

# ── CS2 / Steam ─────────────────────────────────────────────
# Adapter le chemin selon l'installation sur la VM Paperspace
CS2_EXE = Path(os.environ.get(
    "CS2_EXE",
    r"C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe"
))

# ── Tickrate ─────────────────────────────────────────────────
TICKRATE = 128          # démos compétitives FACEIT/Pro

# ── Marges de clip (en ticks) ────────────────────────────────
PRE_MARGIN   = 384      # ~3 s avant le premier événement
POST_MARGIN  = 512      # ~4 s après le dernier événement
MERGE_WINDOW = 1280     # ~10 s : deux events dans cette fenêtre → même clip

# ── Détection d'événements ───────────────────────────────────
MIN_KILLS_FOR_MOMENT  = 1       # kills minimum pour créer un clip
ACE_THRESHOLD         = 5       # kills dans un round = ACE
CLUTCH_MAX_ENEMIES    = 5       # 1vX avec X ≤ CLUTCH_MAX_ENEMIES

# ── Score de pertinence (clip global) ────────────────────────
# Pondération pour le clip "highlights globaux" (11e clip)
SCORE_WEIGHTS = {
    "kill":           1.0,
    "headshot_bonus": 0.5,   # bonus par headshot
    "ace":            5.0,
    "clutch":         4.0,
    "bomb_plant":     1.5,
    "bomb_defuse":    2.0,
    "opening_kill":   2.0,
}
GLOBAL_TOP_N_MOMENTS = 15   # garder les N meilleurs moments pour le clip global

# ── Rendu CS2 ────────────────────────────────────────────────
RENDER_FPS      = 60
RENDER_WIDTH    = 1920
RENDER_HEIGHT   = 1080
CS2_BOOT_DELAY  = 10        # secondes d'attente après lancement CS2

# ── Encodage ffmpeg ──────────────────────────────────────────
VIDEO_CODEC   = "libx264"
VIDEO_CRF     = 18          # qualité (0=lossless, 23=défaut, 18=quasi-lossless)
VIDEO_PRESET  = "fast"
PIXEL_FORMAT  = "yuv420p"
AUDIO_CODEC   = "aac"

# ── Parallélisme ─────────────────────────────────────────────
MAX_PARALLEL_VMS = 11       # pour orchestration multi-VM future

# ── Logging ──────────────────────────────────────────────────
LOG_LEVEL = "INFO"
