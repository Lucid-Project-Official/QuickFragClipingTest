#!/usr/bin/env python3
# ============================================================
#  main.py — point d'entrée CLI du cs2-clipper
#
#  Usage :
#    python main.py <demo.dem>              # pipeline complet
#    python main.py <demo.dem> --dry-run    # parse + détect seulement
#    python main.py <demo.dem> --skip-render  # encode frames existantes
#    python main.py <demo.dem> --cs2 "C:\...\cs2.exe"
# ============================================================

import sys
import logging
import argparse
from pathlib import Path

import config
from orchestrate.pipeline import run_pipeline


def setup_logging() -> None:
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = config.LOGS_DIR / "clipper.log"

    fmt = "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
    handlers = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file, encoding="utf-8"),
    ]
    logging.basicConfig(
        level   = getattr(logging, config.LOG_LEVEL, logging.INFO),
        format  = fmt,
        handlers= handlers,
    )


def main() -> int:
    setup_logging()
    log = logging.getLogger(__name__)

    parser = argparse.ArgumentParser(
        description="CS2 Auto Clipper — génère 11 clips depuis une démo"
    )
    parser.add_argument(
        "dem",
        nargs   = "?",
        default = None,
        help    = "Chemin vers le fichier .dem",
    )
    parser.add_argument(
        "--output", "-o",
        type    = Path,
        default = config.OUTPUT_DIR,
        help    = f"Dossier de sortie (défaut: {config.OUTPUT_DIR})",
    )
    parser.add_argument(
        "--cs2",
        type    = Path,
        default = config.CS2_EXE,
        help    = "Chemin vers cs2.exe",
    )
    parser.add_argument(
        "--dry-run",
        action  = "store_true",
        help    = "Parsing + détection seulement (pas de rendu)",
    )
    parser.add_argument(
        "--skip-render",
        action  = "store_true",
        help    = "Sauter le rendu CS2 (frames déjà présentes)",
    )
    parser.add_argument(
        "--list-demos",
        action  = "store_true",
        help    = "Lister les .dem disponibles dans demos/",
    )

    args = parser.parse_args()

    # ── Lister les démos disponibles ─────────────────────────
    if args.list_demos:
        demos = sorted(config.DEMOS_DIR.glob("**/*.dem"))
        if not demos:
            log.info(f"Aucune démo dans {config.DEMOS_DIR}")
        for d in demos:
            log.info(f"  {d}")
        return 0

    # ── Vérifier le chemin de la démo ────────────────────────
    if not args.dem:
        parser.print_help()
        print("\nExemple :")
        print('  python main.py demos/spirit-vs-navi-m1-ancient.dem')
        return 1

    dem_path = Path(args.dem)
    if not dem_path.exists():
        # Essayer dans le dossier demos/
        alt = config.DEMOS_DIR / dem_path
        if alt.exists():
            dem_path = alt
        else:
            log.error(f"Fichier introuvable : {dem_path}")
            return 1

    log.info("=" * 60)
    log.info("  CS2 AUTO CLIPPER")
    log.info(f"  Démo    : {dem_path.name}")
    log.info(f"  Sortie  : {args.output}")
    log.info(f"  Dry run : {args.dry_run}")
    log.info("=" * 60)

    result = run_pipeline(
        dem_path     = dem_path,
        output_dir   = args.output,
        cs2_exe      = args.cs2,
        dry_run      = args.dry_run,
        skip_render  = args.skip_render,
    )

    if result.success:
        log.info(f"Terminé avec succès — {result.jobs_encoded} clips dans {args.output}")
        return 0
    else:
        log.error("Pipeline terminé avec des erreurs")
        return 1


if __name__ == "__main__":
    sys.exit(main())
