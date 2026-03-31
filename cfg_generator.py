# ============================================================
#  scripts/cfg_generator.py
#  Génère les fichiers .cfg CS2 pour chaque clip à rendre.
#  Un .cfg = une instance CS2 = un clip.
# ============================================================

import logging
from pathlib import Path
from dataclasses import dataclass

from detect.moment_detector import Moment
import config

log = logging.getLogger(__name__)


@dataclass
class ClipJob:
    """Décrit un clip à rendre : qui, quoi, où."""
    job_id:       str      # ex: "donk_clip_01"
    player:       str      # "" pour le clip global
    dem_path:     Path
    start_tick:   int
    end_tick:     int
    frames_dir:   Path     # où dumper les TGA
    cfg_path:     Path     # chemin du .cfg généré
    output_path:  Path     # clip MP4 final
    moment_type:  str = "kills"
    description:  str = ""
    score:        float = 0.0


def generate_all_cfgs(
    dem_path:       Path,
    per_player:     dict[str, list[Moment]],
    global_moments: list[Moment],
    output_dir:     Path,
    frames_base:    Path,
    cfg_dir:        Path,
) -> list[ClipJob]:
    """
    Génère tous les .cfg et retourne la liste des ClipJobs.

    Args:
        dem_path:       chemin vers le .dem
        per_player:     moments par joueur
        global_moments: moments pour le clip global
        output_dir:     dossier des clips MP4 finaux
        frames_base:    dossier racine pour les frames TGA
        cfg_dir:        dossier de sortie des .cfg

    Returns:
        liste de ClipJob prêts à être rendus
    """
    cfg_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    jobs: list[ClipJob] = []

    # ── Clips par joueur (10 clips) ──────────────────────────
    for player, moments in per_player.items():
        if not moments:
            log.warning(f"Aucun moment pour {player}, clip ignoré")
            continue

        player_slug = _slugify(player)
        job_id      = f"{player_slug}_highlights"
        frames_dir  = frames_base / job_id
        cfg_path    = cfg_dir / f"{job_id}.cfg"
        output_path = output_dir / f"{job_id}.mp4"

        frames_dir.mkdir(parents=True, exist_ok=True)

        # Pour un joueur : on prend tous ses moments → on génère
        # un CFG qui enchaîne les aller-retour dans la démo.
        # CS2 ne supporte pas plusieurs startmovie/stopmovie en
        # boucle de façon fiable → on clip le moment le plus fort
        # par défaut, puis on assemble avec ffmpeg concat.
        best = max(moments, key=lambda m: m.score)

        _write_cfg(cfg_path, dem_path, best.start_tick, best.end_tick,
                   frames_dir, player_slug, spec_player=player)

        job = ClipJob(
            job_id      = job_id,
            player      = player,
            dem_path    = dem_path,
            start_tick  = best.start_tick,
            end_tick    = best.end_tick,
            frames_dir  = frames_dir,
            cfg_path    = cfg_path,
            output_path = output_path,
            moment_type = best.moment_type,
            description = best.description,
            score       = best.score,
        )
        jobs.append(job)
        log.info(f"CFG généré : {cfg_path.name} ({best.description})")

    # ── Clip global (#11) ────────────────────────────────────
    if global_moments:
        job_id     = "highlights_global"
        frames_dir = frames_base / job_id
        cfg_path   = cfg_dir / f"{job_id}.cfg"
        output_path = output_dir / f"{job_id}.mp4"
        frames_dir.mkdir(parents=True, exist_ok=True)

        # Prendre la fenêtre englobant tous les top moments
        start = min(m.start_tick for m in global_moments)
        end   = max(m.end_tick   for m in global_moments)

        # Pour le clip global on ne follow pas de joueur spécifique
        _write_cfg(cfg_path, dem_path, start, end,
                   frames_dir, "global", spec_player=None)

        job = ClipJob(
            job_id      = job_id,
            player      = "",
            dem_path    = dem_path,
            start_tick  = start,
            end_tick    = end,
            frames_dir  = frames_dir,
            cfg_path    = cfg_path,
            output_path = output_path,
            moment_type = "global",
            description = f"Top {len(global_moments)} moments de la partie",
        )
        jobs.append(job)
        log.info(f"CFG global généré : {cfg_path.name}")

    return jobs


# ── Écriture du fichier .cfg ─────────────────────────────────

def _write_cfg(
    cfg_path:    Path,
    dem_path:    Path,
    start_tick:  int,
    end_tick:    int,
    frames_dir:  Path,
    clip_name:   str,
    spec_player: str | None,
) -> None:
    """
    Écrit un fichier .cfg CS2 qui :
      1. charge la démo
      2. saute au bon tick
      3. configure la caméra (spectateur)
      4. démarre le dump de frames
      5. joue jusqu'au end_tick
      6. stoppe et quitte
    """
    # CS2 requiert des chemins avec slashes normaux dans les CFGs
    dem_str = str(dem_path).replace("\\", "/")
    frames_str = str(frames_dir).replace("\\", "/")

    lines = [
        "// ── CS2 Clipper — auto-generated cfg ──────────────────",
        f"// Clip    : {clip_name}",
        f"// Ticks   : {start_tick} → {end_tick}",
        f"// Player  : {spec_player or 'global'}",
        "",
        "// Paramètres de rendu",
        f"host_framerate {config.RENDER_FPS}",
        "mat_queue_mode 0",
        "demo_timescale 1",
        "",
        "// Charger la démo",
        f'playdemo "{dem_str}"',
        "",
        "// Attendre le chargement (délai conservateur)",
        "wait 300",
        "",
        f"// Sauter au tick de début",
        f"demo_gototick {start_tick}",
        "wait 30",
        "",
    ]

    # Spectateur sur un joueur précis
    if spec_player:
        lines += [
            f"// Suivre le joueur : {spec_player}",
            f'spec_player_by_name "{spec_player}"',
            "spec_mode 4",   # 4 = free cam, 1 = first person
            "wait 10",
            "",
        ]
    else:
        lines += [
            "// Mode spectateur libre (clip global)",
            "spec_mode 4",
            "wait 10",
            "",
        ]

    lines += [
        "// Démarrer le dump de frames",
        f'startmovie "{frames_str}/{clip_name}" tga',
        "",
        "// Reprendre la lecture",
        "demo_resume",
        "",
        f"// Lire jusqu'au tick de fin ({end_tick})",
        f"demo_gototick {end_tick}",
        "wait 30",
        "",
        "// Arrêter le dump",
        "stopmovie",
        "wait 30",
        "",
        "// Quitter proprement",
        "quit",
    ]

    cfg_path.write_text("\n".join(lines), encoding="utf-8")


# ── Utilitaires ──────────────────────────────────────────────

def _slugify(name: str) -> str:
    """Transforme un nom de joueur en slug safe pour les chemins."""
    import re
    s = name.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[\s_-]+", "_", s)
    return s
