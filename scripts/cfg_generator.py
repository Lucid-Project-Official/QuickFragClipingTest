# ============================================================
#  scripts/cfg_generator.py
#  Génère les fichiers .cfg CS2 pour chaque clip à rendre.
#  Un .cfg = une instance CS2 = un clip.
#
#  IMPORTANT — Séquence de recording correcte :
#    demo_gototick {start} → positionne la démo
#    startmovie            → démarre la capture TGA
#    demo_resume           → lance la lecture
#    wait {N_frames}       → ATTEND que CS2 rende les N frames
#                            (N = durée_sec × RENDER_FPS + buffer)
#    stopmovie + quit      → arrête la capture et CS2
#
#  ⚠️  Ne jamais utiliser demo_gototick {end_tick} après startmovie :
#      demo_gototick est un saut INSTANTANÉ — CS2 ne rendrait qu'une
#      seule frame avant stopmovie, produisant un clip quasi-vide.
#      La commande wait {N} force CS2 à rendre exactement N frames
#      avant de continuer l'exécution du cfg.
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

        # Pour un joueur : on prend son moment le plus fort.
        # Chaque .cfg représente exactement un segment de démo
        # à rendre en first-person sur ce joueur.
        best = max(moments, key=lambda m: m.score)

        _write_cfg(cfg_path, best.start_tick, best.end_tick,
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

        # Pour le clip global, pas de joueur spécifique à suivre :
        # spec_mode 4 (free cam / GOTV auto-director) couvre plusieurs joueurs
        _write_cfg(cfg_path, start, end,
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
    start_tick:  int,
    end_tick:    int,
    frames_dir:  Path,
    clip_name:   str,
    spec_player: str | None,
) -> None:
    """
    Écrit un fichier .cfg CS2 qui :
      1. Attend le chargement de la map (la démo est déjà lancée via
         +playdemo dans les args de cs2_renderer.py)
      2. Configure host_framerate pour le recording déterministe
      3. Saute au tick de début (demo_gototick)
      4. Configure la caméra spectateur (first-person si joueur)
      5. Démarre le dump TGA (startmovie)
      6. Reprend la lecture (demo_resume)
      7. Attend N frames via wait {N} (N = durée × FPS + buffer)
      8. Stoppe le dump et quitte CS2

    Pourquoi +playdemo en arg de lancement et non playdemo dans le cfg ?
    ─────────────────────────────────────────────────────────────────────
    Quand CS2 démarre avec +exec cfg, le cfg s'exécute dès que la console
    est prête — AVANT que le moteur de rendu soit actif. Dans cet état,
    les commandes wait N s'exécutent en "console ticks" (instantanément),
    pas en frames rendues. Toute la séquence (playdemo → wait → gototick
    → startmovie → wait → quit) se termine en millisecondes, produisant
    zéro frame. En passant +playdemo comme arg de lancement, CS2 charge
    la démo dès le démarrage et le moteur est actif quand le cfg s'exécute.

    Pourquoi wait {N} et non demo_gototick {end_tick} après startmovie ?
    ─────────────────────────────────────────────────────────────────────
    demo_gototick est un seek INSTANTANÉ dans la timeline de la démo.
    Si on l'appelle après startmovie, CS2 saute immédiatement à end_tick
    sans avoir rendu les frames intermédiaires → clip quasi-vide.

    wait {N} force CS2 à rendre exactement N frames (1 wait = 1 frame
    rendue quand host_framerate est défini) avant de passer à la commande
    suivante → recording complet et synchronisé au frame près.

    Calcul : N = ceil((end_tick - start_tick) / tickrate × render_fps) + buffer
    """
    # Calcul du nombre de frames à attendre
    duration_sec   = (end_tick - start_tick) / config.TICKRATE
    frames_to_wait = int(duration_sec * config.RENDER_FPS) + 120  # 2s de buffer

    # CS2 requiert des chemins avec slashes normaux dans les CFGs
    frames_str = str(frames_dir).replace("\\", "/")

    lines = [
        "// ── CS2 Clipper — auto-generated cfg ──────────────────",
        f"// Clip      : {clip_name}",
        f"// Ticks     : {start_tick} → {end_tick}",
        f"// Durée     : {duration_sec:.1f}s",
        f"// Frames    : {frames_to_wait} (à {config.RENDER_FPS}fps)",
        f"// Spectateur: {spec_player or 'global (free cam)'}",
        "",
        "// ── NOTE : la démo est chargée via +playdemo dans les args ─",
        "// ── de lancement CS2 (cs2_renderer.py). Ne pas appeler    ─",
        "// ── playdemo ici — les wait N seraient instantanés.        ─",
        "",
        "// ── Paramètres de rendu déterministe ───────────────────",
        f"host_framerate {config.RENDER_FPS}",
        "mat_queue_mode 0",       # mode synchrone, évite les artefacts
        "demo_timescale 1",       # vitesse normale
        "",
        "// ── Attendre le chargement complet de la map (30s à 60fps) ─",
        "// ── wait compte des frames rendues — fonctionne car       ─",
        "// ── +playdemo a déjà démarré le moteur de rendu.          ─",
        "wait 1800",
        "",
        "// ── Pause pour stabiliser avant le seek ───────────────────",
        "demo_pause",
        "wait 60",
        "",
        "// ── Saut au tick de début ──────────────────────────────",
        f"demo_gototick {start_tick}",
        "wait 60",   # laisser le moteur stabiliser la scène après le seek
        "",
    ]

    # Spectateur : first-person sur le joueur (spec_mode 1)
    # ou free cam GOTV pour le clip global (spec_mode 4)
    if spec_player:
        lines += [
            "// ── Suivre le joueur en first-person ──────────────────",
            f'spec_player_by_name "{spec_player}"',
            "spec_mode 1",   # 1 = first-person (yeux du joueur)
            "wait 30",       # laisser la caméra se positionner
            "",
        ]
    else:
        lines += [
            "// ── Mode spectateur GOTV auto-director (clip global) ───",
            "spec_mode 4",   # 4 = free cam / GOTV auto-director
            "wait 30",
            "",
        ]

    lines += [
        "// ── Démarrer le dump de frames TGA ────────────────────",
        f'startmovie "{frames_str}/{clip_name}" tga',
        "",
        "// ── Lancer la lecture de la démo ───────────────────────",
        "demo_resume",
        "",
        f"// ── Attendre {frames_to_wait} frames (= {duration_sec:.1f}s × {config.RENDER_FPS}fps + 2s buffer)",
        f"// ── NE PAS utiliser demo_gototick ici (saut instantané) ─",
        f"wait {frames_to_wait}",
        "",
        "// ── Arrêter le dump et quitter CS2 ────────────────────",
        "stopmovie",
        "wait 30",    # laisser stopmovie finaliser l'écriture disque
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
