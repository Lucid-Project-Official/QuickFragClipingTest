# ============================================================
#  encode/ffmpeg_encoder.py
#  Convertit les frames TGA d'un clip en MP4 via ffmpeg.
#  Gère aussi la concaténation multi-moments par joueur.
# ============================================================

import logging
import subprocess
import shutil
from pathlib import Path
from typing import Optional

from scripts.cfg_generator import ClipJob
import config

log = logging.getLogger(__name__)


def encode_clip(job: ClipJob, delete_frames: bool = True) -> bool:
    """
    Encode les frames TGA d'un ClipJob en MP4.

    Args:
        job:            ClipJob avec frames_dir et output_path
        delete_frames:  supprime les TGA après encode (économie disque)

    Returns:
        True si encodage réussi
    """
    frames_dir  = job.frames_dir
    output_path = job.output_path

    # Vérifier qu'il y a bien des frames
    tga_files = sorted(frames_dir.glob("*.tga"))
    if not tga_files:
        log.error(f"[{job.job_id}] Aucune frame TGA trouvée dans {frames_dir}")
        return False

    log.info(f"[{job.job_id}] Encodage : {len(tga_files)} frames → {output_path.name}")

    # Détecter le pattern de nommage (ex: clip_0001.tga)
    pattern = _detect_pattern(frames_dir, tga_files[0])
    if pattern is None:
        log.error(f"[{job.job_id}] Pattern de frames non reconnu")
        return False

    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = _build_ffmpeg_cmd(frames_dir / pattern, output_path)
    log.debug(f"ffmpeg : {' '.join(str(c) for c in cmd)}")

    try:
        result = subprocess.run(
            cmd,
            capture_output = True,
            text           = True,
            timeout        = 300,
        )

        if result.returncode != 0:
            log.error(f"[{job.job_id}] ffmpeg erreur :\n{result.stderr[-2000:]}")
            return False

        size_mb = output_path.stat().st_size / 1_048_576
        log.info(f"[{job.job_id}] Clip créé : {output_path.name} ({size_mb:.1f} MB)")

        if delete_frames:
            shutil.rmtree(frames_dir, ignore_errors=True)
            log.debug(f"[{job.job_id}] Frames TGA supprimées")

        return True

    except subprocess.TimeoutExpired:
        log.error(f"[{job.job_id}] ffmpeg timeout")
        return False
    except FileNotFoundError:
        log.error("ffmpeg introuvable — installer ffmpeg et l'ajouter au PATH")
        return False


def encode_all(jobs: list[ClipJob], delete_frames: bool = True) -> dict[str, bool]:
    """
    Encode tous les clips séquentiellement.
    Retourne un dict job_id → succès.
    """
    results: dict[str, bool] = {}
    for job in jobs:
        results[job.job_id] = encode_clip(job, delete_frames)
    success = sum(1 for v in results.values() if v)
    log.info(f"Encodage terminé : {success}/{len(jobs)} clips")
    return results


def concatenate_moments(
    moment_clips: list[Path],
    output_path:  Path,
    add_fade:     bool = True,
) -> bool:
    """
    Concatène plusieurs clips MP4 en un seul (pour joueur avec N moments).

    Args:
        moment_clips: liste ordonnée de fichiers MP4
        output_path:  fichier de sortie
        add_fade:     ajoute un fondu enchaîné entre les clips

    Returns:
        True si succès
    """
    if not moment_clips:
        return False

    if len(moment_clips) == 1:
        shutil.copy2(moment_clips[0], output_path)
        return True

    # Créer un fichier de liste pour ffmpeg concat demuxer
    concat_list = output_path.parent / f"{output_path.stem}_concat.txt"
    with concat_list.open("w", encoding="utf-8") as f:
        for clip in moment_clips:
            f.write(f"file '{str(clip).replace(chr(39), '')}'\n")

    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
        "-c:v", config.VIDEO_CODEC,
        "-crf", str(config.VIDEO_CRF),
        "-preset", config.VIDEO_PRESET,
        "-pix_fmt", config.PIXEL_FORMAT,
        str(output_path),
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        concat_list.unlink(missing_ok=True)

        if result.returncode != 0:
            log.error(f"Concat échouée : {result.stderr[-1000:]}")
            return False

        log.info(f"Clips concaténés → {output_path.name}")
        return True

    except Exception as e:
        log.error(f"Erreur concat : {e}")
        concat_list.unlink(missing_ok=True)
        return False


def check_ffmpeg() -> bool:
    """Vérifie que ffmpeg est disponible."""
    try:
        r = subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=10)
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


# ── Helpers privés ───────────────────────────────────────────

def _build_ffmpeg_cmd(input_pattern: Path, output: Path) -> list:
    """Construit la commande ffmpeg pour TGA → MP4."""
    return [
        "ffmpeg", "-y",
        "-framerate", str(config.RENDER_FPS),
        "-i",         str(input_pattern),
        "-c:v",       config.VIDEO_CODEC,
        "-crf",       str(config.VIDEO_CRF),
        "-preset",    config.VIDEO_PRESET,
        "-pix_fmt",   config.PIXEL_FORMAT,
        "-movflags",  "+faststart",   # streaming-friendly
        str(output),
    ]


def _detect_pattern(frames_dir: Path, first_file: Path) -> Optional[str]:
    """
    Déduit le pattern printf de nommage des frames.
    Ex: clip_0001.tga → clip_%04d.tga
    """
    import re
    name = first_file.stem   # ex: "global_0001"
    # Trouver le suffixe numérique
    m = re.match(r"^(.*?)(\d+)$", name)
    if not m:
        log.warning(f"Nom de frame inattendu : {first_file.name}")
        return None
    prefix    = m.group(1)
    num_len   = len(m.group(2))
    pattern   = f"{prefix}%0{num_len}d.tga"
    return pattern
