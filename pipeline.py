# ============================================================
#  orchestrate/pipeline.py
#  Chef d'orchestre : enchaîne parsing → détection →
#  génération CFG → rendu → encodage pour une démo complète.
# ============================================================

import logging
import json
import time
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import Optional

from parse.demo_parser      import parse_demo, RawDemoData
from detect.moment_detector import detect_all_moments, DetectionResult
from scripts.cfg_generator  import generate_all_cfgs, ClipJob
from render.cs2_renderer    import render_all_sequential
from encode.ffmpeg_encoder  import encode_all, check_ffmpeg
import config

log = logging.getLogger(__name__)


@dataclass
class PipelineResult:
    dem_path:      str
    map_name:      str
    players:       list[str]
    total_moments: int
    jobs_total:    int
    jobs_rendered: int
    jobs_encoded:  int
    clips:         list[dict]    # [{job_id, output_path, player, type, score}]
    duration_sec:  float
    success:       bool


def run_pipeline(
    dem_path:       str | Path,
    output_dir:     Optional[Path] = None,
    cs2_exe:        Optional[Path] = None,
    dry_run:        bool = False,     # True = parse/detect seulement, pas de rendu
    skip_render:    bool = False,     # True = suppose frames déjà dumpées
) -> PipelineResult:
    """
    Pipeline complet pour une démo CS2.

    Args:
        dem_path:    chemin vers le fichier .dem
        output_dir:  dossier de sortie (défaut: config.OUTPUT_DIR)
        cs2_exe:     chemin vers cs2.exe (défaut: config.CS2_EXE)
        dry_run:     si True, s'arrête après la détection (debug)
        skip_render: si True, saute le rendu (frames déjà présentes)

    Returns:
        PipelineResult avec le statut de chaque étape
    """
    start_time = time.time()
    dem_path   = Path(dem_path)
    output_dir = output_dir or config.OUTPUT_DIR
    cs2_exe    = cs2_exe    or config.CS2_EXE

    # Sous-dossiers basés sur le nom de la démo
    dem_slug    = dem_path.stem[:40]   # tronquer pour éviter les chemins trop longs
    run_dir     = output_dir / dem_slug
    frames_base = run_dir / "frames"
    cfg_dir     = run_dir / "cfgs"
    clips_dir   = run_dir / "clips"

    run_dir.mkdir(parents=True, exist_ok=True)
    log.info(f"═══ Pipeline démarré : {dem_path.name} ═══")

    # ── Étape 1 : Parsing ────────────────────────────────────
    log.info("ÉTAPE 1/4 — Parsing de la démo")
    data: RawDemoData = parse_demo(dem_path)
    _save_json(run_dir / "raw_events.json", {
        "map":     data.map_name,
        "players": data.player_names,
        "kills_count": len(data.kills),
        "rounds_count": len(data.rounds),
        "bomb_events_count": len(data.bomb_events),
    })

    # ── Étape 2 : Détection des moments ─────────────────────
    log.info("ÉTAPE 2/4 — Détection des moments")
    detection: DetectionResult = detect_all_moments(data)
    _save_moments_report(run_dir / "moments.json", detection)
    _print_moments_summary(detection)

    if dry_run:
        log.info("Dry run : pipeline arrêté après détection")
        return PipelineResult(
            dem_path=str(dem_path), map_name=data.map_name,
            players=data.player_names,
            total_moments=sum(len(v) for v in detection.per_player.values()),
            jobs_total=0, jobs_rendered=0, jobs_encoded=0,
            clips=[], duration_sec=time.time()-start_time, success=True,
        )

    # ── Étape 3 : Génération des CFGs ────────────────────────
    log.info("ÉTAPE 3/4 — Génération des fichiers .cfg")
    jobs: list[ClipJob] = generate_all_cfgs(
        dem_path       = dem_path,
        per_player     = detection.per_player,
        global_moments = detection.global_moments,
        output_dir     = clips_dir,
        frames_base    = frames_base,
        cfg_dir        = cfg_dir,
    )
    log.info(f"{len(jobs)} CFGs générés")
    _save_jobs_manifest(run_dir / "jobs.json", jobs)

    # ── Étape 4a : Rendu CS2 ─────────────────────────────────
    render_results: dict[str, bool] = {}
    if not skip_render:
        log.info("ÉTAPE 4a/4 — Rendu CS2 (séquentiel)")
        if not cs2_exe.exists():
            log.error(f"CS2 introuvable : {cs2_exe}")
            log.error("Vérifier config.CS2_EXE ou la variable d'env CS2_EXE")
            return _fail_result(dem_path, data, detection, jobs, start_time)

        render_results = render_all_sequential(
            jobs, cs2_exe,
            on_progress=lambda jid, n: log.debug(f"  {jid}: {n} frames"),
        )
    else:
        log.info("Rendu ignoré (skip_render=True)")
        render_results = {j.job_id: True for j in jobs}

    # ── Étape 4b : Encodage ffmpeg ───────────────────────────
    log.info("ÉTAPE 4b/4 — Encodage ffmpeg")
    if not check_ffmpeg():
        log.error("ffmpeg introuvable — installer ffmpeg et l'ajouter au PATH")
        return _fail_result(dem_path, data, detection, jobs, start_time)

    # N'encoder que les jobs dont le rendu a réussi
    jobs_to_encode = [j for j in jobs if render_results.get(j.job_id, False)]
    encode_results  = encode_all(jobs_to_encode, delete_frames=True)

    # ── Résumé ───────────────────────────────────────────────
    duration = time.time() - start_time
    clips_info = [
        {
            "job_id":      j.job_id,
            "player":      j.player,
            "type":        j.moment_type,
            "score":       j.score,
            "description": j.description,
            "output":      str(j.output_path),
            "rendered":    render_results.get(j.job_id, False),
            "encoded":     encode_results.get(j.job_id, False),
        }
        for j in jobs
    ]

    jobs_rendered = sum(1 for v in render_results.values() if v)
    jobs_encoded  = sum(1 for v in encode_results.values()  if v)
    success       = jobs_encoded > 0

    result = PipelineResult(
        dem_path       = str(dem_path),
        map_name       = data.map_name,
        players        = data.player_names,
        total_moments  = sum(len(v) for v in detection.per_player.values()),
        jobs_total     = len(jobs),
        jobs_rendered  = jobs_rendered,
        jobs_encoded   = jobs_encoded,
        clips          = clips_info,
        duration_sec   = duration,
        success        = success,
    )

    _save_json(run_dir / "pipeline_result.json", asdict(result))
    _print_final_summary(result)
    return result


# ── Helpers ──────────────────────────────────────────────────

def _print_moments_summary(detection: DetectionResult) -> None:
    log.info("┌─ Moments détectés ─────────────────────────────")
    for player, moments in detection.per_player.items():
        if moments:
            best = max(moments, key=lambda m: m.score)
            log.info(f"│  {player:<20} {len(moments):>2} moments  "
                     f"(meilleur: {best.description} score={best.score})")
    log.info(f"│  {'[GLOBAL]':<20} {len(detection.global_moments):>2} moments")
    log.info("└────────────────────────────────────────────────")


def _print_final_summary(result: PipelineResult) -> None:
    mins = result.duration_sec / 60
    log.info("┌─ Pipeline terminé ─────────────────────────────")
    log.info(f"│  Map         : {result.map_name}")
    log.info(f"│  Jobs        : {result.jobs_total}")
    log.info(f"│  Rendus      : {result.jobs_rendered}/{result.jobs_total}")
    log.info(f"│  Encodés     : {result.jobs_encoded}/{result.jobs_total}")
    log.info(f"│  Durée       : {mins:.1f} min")
    log.info(f"│  Statut      : {'OK' if result.success else 'ERREUR'}")
    log.info("└────────────────────────────────────────────────")


def _save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _save_moments_report(path: Path, detection: DetectionResult) -> None:
    report = {
        "tickrate": detection.tickrate,
        "per_player": {
            player: [
                {
                    "start_tick":  m.start_tick,
                    "end_tick":    m.end_tick,
                    "duration_sec": round(m.duration_sec(detection.tickrate), 1),
                    "type":        m.moment_type,
                    "kills":       m.kills,
                    "headshots":   m.headshots,
                    "score":       m.score,
                    "description": m.description,
                    "round":       m.round_num,
                }
                for m in moments
            ]
            for player, moments in detection.per_player.items()
        },
        "global_moments": [
            {
                "start_tick": m.start_tick,
                "end_tick":   m.end_tick,
                "score":      m.score,
                "description": m.description,
            }
            for m in detection.global_moments
        ],
    }
    _save_json(path, report)


def _save_jobs_manifest(path: Path, jobs: list[ClipJob]) -> None:
    manifest = [
        {
            "job_id":      j.job_id,
            "player":      j.player,
            "start_tick":  j.start_tick,
            "end_tick":    j.end_tick,
            "type":        j.moment_type,
            "score":       j.score,
            "description": j.description,
            "cfg_path":    str(j.cfg_path),
            "frames_dir":  str(j.frames_dir),
            "output_path": str(j.output_path),
        }
        for j in jobs
    ]
    _save_json(path, manifest)


def _fail_result(dem_path, data, detection, jobs, start_time) -> PipelineResult:
    return PipelineResult(
        dem_path=str(dem_path), map_name=data.map_name,
        players=data.player_names,
        total_moments=sum(len(v) for v in detection.per_player.values()),
        jobs_total=len(jobs), jobs_rendered=0, jobs_encoded=0,
        clips=[], duration_sec=time.time()-start_time, success=False,
    )
