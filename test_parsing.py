#!/usr/bin/env python3
# ============================================================
#  test_parsing.py
#  Script de test RAPIDE : valide le parsing + détection
#  sans avoir besoin de CS2 ni ffmpeg.
#
#  Usage :
#    python test_parsing.py
#    python test_parsing.py "C:\chemin\vers\demo.dem"
# ============================================================

import sys
import json
import logging
from pathlib import Path

logging.basicConfig(
    level  = logging.INFO,
    format = "%(asctime)s [%(levelname)s] %(message)s",
    stream = sys.stdout,
)
log = logging.getLogger(__name__)

# Chemin de démo par défaut (adapter si besoin)
DEFAULT_DEM = (
    r"C:\Users\Kestas\Documents\test demo clipping"
    r"\blast-premier-spring-final-2024-spirit-vs-natus-vincere-bo5-gH3-PNkvLAQfRzQ4vYfvHF"
    r"\spirit-vs-natus-vincere-m1-ancient.dem"
)


def main():
    dem_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(DEFAULT_DEM)

    if not dem_path.exists():
        log.error(f"Démo introuvable : {dem_path}")
        log.info("Usage : python test_parsing.py <chemin/vers/demo.dem>")
        return 1

    log.info(f"Test sur : {dem_path.name}")
    log.info("─" * 50)

    # ── Test 1 : Parsing ─────────────────────────────────────
    log.info("TEST 1 — Parsing de la démo")
    from parse.demo_parser import parse_demo
    data = parse_demo(dem_path)

    log.info(f"  Map        : {data.map_name}")
    log.info(f"  Tickrate   : {data.tickrate}")
    log.info(f"  Kills      : {len(data.kills)}")
    log.info(f"  Rounds     : {len(data.rounds)}")
    log.info(f"  Bombe evts : {len(data.bomb_events)}")
    log.info(f"  Clutch states : {len(data.clutch_states)}")
    log.info(f"  Joueurs ({len(data.player_names)}) :")
    for p in data.player_names:
        kills_count  = sum(1 for k in data.kills if k.get("attacker_name") == p)
        clutch_count = sum(1 for s in data.clutch_states if s.get("attacker") == p and s.get("is_clutch_moment"))
        log.info(f"    {p:<25} {kills_count:>3} kills  {clutch_count:>2} moments clutch")

    # ── Test 2 : Détection ───────────────────────────────────
    log.info("─" * 50)
    log.info("TEST 2 — Détection des moments")
    from detect.moment_detector import detect_all_moments
    detection = detect_all_moments(data)

    for player, moments in detection.per_player.items():
        if not moments:
            log.info(f"  {player:<25} — aucun moment")
            continue
        best = max(moments, key=lambda m: m.score)
        log.info(f"  {player:<25} {len(moments):>2} moments | "
                 f"meilleur: {best.description:<35} score={best.score}")

    log.info(f"  {'[GLOBAL]':<25} {len(detection.global_moments):>2} moments globaux")

    # ── Test 3 : Génération CFGs ─────────────────────────────
    log.info("─" * 50)
    log.info("TEST 3 — Génération des .cfg")
    from scripts.cfg_generator import generate_all_cfgs

    out_dir    = Path("output_test")
    frames_dir = out_dir / "frames"
    cfg_dir    = out_dir / "cfgs"

    jobs = generate_all_cfgs(
        dem_path       = dem_path,
        per_player     = detection.per_player,
        global_moments = detection.global_moments,
        output_dir     = out_dir / "clips",
        frames_base    = frames_dir,
        cfg_dir        = cfg_dir,
    )

    log.info(f"  {len(jobs)} CFGs générés dans {cfg_dir}")
    for job in jobs:
        log.info(f"    [{job.job_id}] ticks {job.start_tick}→{job.end_tick} "
                 f"({(job.end_tick-job.start_tick)/data.tickrate:.1f}s)")

    # ── Afficher un exemple de CFG ───────────────────────────
    if jobs:
        log.info("─" * 50)
        log.info(f"Exemple de CFG généré ({jobs[0].cfg_path.name}) :")
        print(jobs[0].cfg_path.read_text(encoding="utf-8"))

    # ── Sauvegarder le rapport JSON ──────────────────────────
    report_path = out_dir / "test_report.json"
    report = {
        "dem": dem_path.name,
        "map": data.map_name,
        "players": data.player_names,
        "clutch_states_total": len(data.clutch_states),
        "per_player_moments": {
            p: [
                {
                    "start":     m.start_tick,
                    "end":       m.end_tick,
                    "type":      m.moment_type,
                    "kills":     m.kills,
                    "score":     m.score,
                    "desc":      m.description,
                    "clutch_vs": m.clutch_vs,
                }
                for m in moments
            ]
            for p, moments in detection.per_player.items()
        },
        "jobs": [
            {
                "id":    j.job_id,
                "start": j.start_tick,
                "end":   j.end_tick,
                "type":  j.moment_type,
            }
            for j in jobs
        ],
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    log.info(f"Rapport JSON sauvegardé : {report_path}")

    log.info("─" * 50)
    log.info("Tous les tests passés. Prêt pour le rendu CS2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
