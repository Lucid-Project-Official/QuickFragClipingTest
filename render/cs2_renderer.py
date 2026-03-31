# ============================================================
#  render/cs2_renderer.py
#  Lance CS2 en mode headless pour chaque ClipJob,
#  surveille la progression et gère les timeouts.
# ============================================================

import logging
import subprocess
import time
import os
import sys
from pathlib import Path
from typing import Callable, Optional

from scripts.cfg_generator import ClipJob
import config

log = logging.getLogger(__name__)

# Timeout global par clip (secondes) — ajuster selon longueur
RENDER_TIMEOUT_SEC = 600   # 10 min max par clip


def render_clip(
    job:           ClipJob,
    cs2_exe:       Path = config.CS2_EXE,
    on_progress:   Optional[Callable[[str, int], None]] = None,
) -> bool:
    """
    Lance CS2 pour rendre un seul clip.

    Args:
        job:         ClipJob avec toutes les infos nécessaires
        cs2_exe:     chemin vers cs2.exe
        on_progress: callback(job_id, frames_count) pour suivi

    Returns:
        True si rendu réussi, False sinon
    """
    if not cs2_exe.exists():
        log.error(f"CS2 introuvable : {cs2_exe}")
        return False

    # Copier le .cfg dans le dossier cfg de CS2
    cs2_cfg_dir = cs2_exe.parent.parent.parent / "csgo" / "cfg"
    cs2_cfg_dir.mkdir(parents=True, exist_ok=True)
    dest_cfg = cs2_cfg_dir / job.cfg_path.name
    dest_cfg.write_text(job.cfg_path.read_text(encoding="utf-8"), encoding="utf-8")

    log.info(f"[{job.job_id}] Lancement CS2...")
    log.info(f"[{job.job_id}] CFG : {dest_cfg}")
    log.info(f"[{job.job_id}] Frames → {job.frames_dir}")

    cmd = _build_cs2_command(cs2_exe, job.cfg_path.stem, job.dem_path)
    log.debug(f"Commande : {' '.join(str(c) for c in cmd)}")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout = subprocess.PIPE,
            stderr = subprocess.STDOUT,
            text   = True,
        )

        success = _monitor_render(proc, job, on_progress)

        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

        if success:
            frame_count = _count_frames(job.frames_dir)
            log.info(f"[{job.job_id}] Rendu terminé — {frame_count} frames")
        else:
            log.error(f"[{job.job_id}] Rendu échoué ou timeout")

        return success

    except Exception as e:
        log.exception(f"[{job.job_id}] Erreur lors du rendu : {e}")
        return False


def render_all_sequential(
    jobs:         list[ClipJob],
    cs2_exe:      Path = config.CS2_EXE,
    on_progress:  Optional[Callable[[str, int], None]] = None,
) -> dict[str, bool]:
    """
    Rend tous les clips séquentiellement sur une seule VM.
    Retourne un dict job_id → succès.
    """
    results: dict[str, bool] = {}
    total = len(jobs)

    for i, job in enumerate(jobs, 1):
        log.info(f"── Clip {i}/{total} : {job.job_id} ──")
        ok = render_clip(job, cs2_exe, on_progress)
        results[job.job_id] = ok

        if not ok:
            log.warning(f"Clip {job.job_id} échoué, poursuite avec le suivant")

        # Petite pause entre deux lancements CS2
        if i < total:
            time.sleep(3)

    success_count = sum(1 for v in results.values() if v)
    log.info(f"Rendu terminé : {success_count}/{total} clips réussis")
    return results


# ── Helpers privés ───────────────────────────────────────────

def _build_cs2_command(cs2_exe: Path, cfg_name: str, dem_path: Path) -> list:
    """
    Construit la commande de lancement CS2 en mode démo headless.

    Notes importantes :
    - +playdemo en ARG DE LANCEMENT (pas dans le cfg) : CS2 commence
      à charger la démo immédiatement, AVANT que le cfg s'exécute.
      Sans ça, les commandes `wait N` dans le cfg s'exécutent en
      mode "console tick" (instantané) plutôt qu'en frames rendues,
      et toute la séquence se termine en millisecondes sans rien produire.
    - -novid : skip intro vidéo
    - -insecure : permet les commandes console avancées (requis pour startmovie)
    - +exec : charge notre cfg dès que la console est prête
    - -sw / -w/-h : résolution (nécessite un display même virtuel)
    """
    dem_str = str(dem_path).replace("\\", "/")
    return [
        str(cs2_exe),
        "-novid",
        "-insecure",
        "-console",
        "-nojoy",
        "-fullscreen", "0",
        "-sw",
        "-w", str(config.RENDER_WIDTH),
        "-h", str(config.RENDER_HEIGHT),
        "+playdemo", dem_str,   # ← charge la démo AU DÉMARRAGE (critique)
        "+exec", cfg_name,
    ]


def _monitor_render(
    proc:        subprocess.Popen,
    job:         ClipJob,
    on_progress: Optional[Callable[[str, int], None]],
) -> bool:
    """
    Surveille le processus CS2 jusqu'à completion ou timeout.
    Détecte la fin en comptant les frames produites.
    """
    start_time   = time.time()
    last_frame_count = 0
    stall_since  = None
    STALL_TIMEOUT = 60   # secondes sans nouvelle frame = erreur

    log.info(f"[{job.job_id}] Attente boot CS2 ({config.CS2_BOOT_DELAY}s)...")
    time.sleep(config.CS2_BOOT_DELAY)

    while True:
        elapsed = time.time() - start_time

        # Timeout global
        if elapsed > RENDER_TIMEOUT_SEC:
            log.error(f"[{job.job_id}] Timeout ({RENDER_TIMEOUT_SEC}s)")
            return False

        # CS2 s'est arrêté tout seul (quit dans le cfg)
        if proc.poll() is not None:
            frame_count = _count_frames(job.frames_dir)
            return frame_count > 0

        # Compter les frames produites
        frame_count = _count_frames(job.frames_dir)

        if on_progress:
            on_progress(job.job_id, frame_count)

        if frame_count > last_frame_count:
            last_frame_count = frame_count
            stall_since      = None
        elif frame_count > 0:
            # Des frames ont été produites mais plus rien depuis un moment
            if stall_since is None:
                stall_since = time.time()
            elif time.time() - stall_since > STALL_TIMEOUT:
                log.warning(f"[{job.job_id}] Plus de nouvelles frames depuis {STALL_TIMEOUT}s")
                return frame_count > 0

        if frame_count > 0 and frame_count % 600 == 0:
            log.info(f"[{job.job_id}] Progression : {frame_count} frames ({elapsed:.0f}s)")

        time.sleep(2)


def _count_frames(frames_dir: Path) -> int:
    """Compte les fichiers .tga dans le dossier de frames."""
    if not frames_dir.exists():
        return 0
    return sum(1 for f in frames_dir.iterdir() if f.suffix.lower() == ".tga")
