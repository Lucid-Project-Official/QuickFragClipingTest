# ============================================================
#  parse/demo_parser.py
#  Lecture du fichier .dem et extraction de tous les events
#  nécessaires : kills, rounds, bombe, + état alive par tick
#  (requis pour la détection de clutch 1vX).
# ============================================================

import logging
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from awpy import Demo

log = logging.getLogger(__name__)


@dataclass
class RawDemoData:
    """Contient toutes les données brutes extraites d'une démo."""
    map_name:       str
    tickrate:       int
    duration_ticks: int
    player_names:   list[str]      # tous les joueurs (10)
    kills:          list[dict]     # tick, round_num, attacker_name, victim_name, headshot, weapon
    rounds:         list[dict]     # start_tick, end_tick, winner_side
    bomb_events:    list[dict]     # type, tick, player, round_num
    clutch_states:  list[dict]     # round_num, tick, attacker, teammates_alive, enemies_alive, is_clutch_moment
    header:         dict = field(default_factory=dict)


def parse_demo(dem_path: str | Path) -> RawDemoData:
    """
    Parse une démo CS2 et retourne RawDemoData.

    Raises:
        FileNotFoundError: si le .dem n'existe pas
    """
    dem_path = Path(dem_path)
    if not dem_path.exists():
        raise FileNotFoundError(f"Fichier démo introuvable : {dem_path}")

    log.info(f"Parsing : {dem_path.name}")

    dem = Demo(str(dem_path))
    dem.parse()

    map_name = dem.header.get("map_name", "unknown")
    tickrate  = int(dem.header.get("tickrate", 128))
    log.info(f"Map : {map_name}  |  tickrate : {tickrate}")

    kills        = _extract_kills(dem)
    player_names = _extract_player_names(kills)
    rounds       = _extract_rounds(dem)
    bomb_events  = _extract_bomb_events(dem)
    clutch_states = _build_clutch_states(kills)

    log.info(f"Kills : {len(kills)} | Rounds : {len(rounds)} | "
             f"Bombe : {len(bomb_events)} | Joueurs : {len(player_names)}")

    return RawDemoData(
        map_name       = map_name,
        tickrate       = tickrate,
        duration_ticks = _estimate_duration(kills, rounds),
        player_names   = player_names,
        kills          = kills,
        rounds         = rounds,
        bomb_events    = bomb_events,
        clutch_states  = clutch_states,
        header         = dict(dem.header),
    )


# ── Kills ─────────────────────────────────────────────────────

def _extract_kills(dem: Demo) -> list[dict]:
    """Normalise les kills depuis awpy en liste de dicts."""
    kills_df = dem.kills
    if kills_df is None or len(kills_df) == 0:
        return []

    normalized = []
    for k in kills_df.to_dicts():
        normalized.append({
            "tick":          k.get("tick", 0),
            "round_num":     k.get("round_num", 0),
            "attacker_name": k.get("attacker_name") or k.get("attacker", ""),
            "attacker_side": k.get("attacker_side", ""),
            "victim_name":   k.get("victim_name") or k.get("victim", ""),
            "victim_side":   k.get("victim_side", ""),
            "headshot":      bool(k.get("headshot", False)),
            "weapon":        k.get("weapon", ""),
        })
    return sorted(normalized, key=lambda k: k["tick"])


# ── Clutch : reconstruction de l'état vivant par round ───────

def _build_clutch_states(kills: list[dict]) -> list[dict]:
    """
    Reconstitue, pour chaque kill de la démo, combien de
    coéquipiers et d'ennemis du tireur étaient encore vivants
    au moment exact du kill.

    Algorithme :
      - Début de round : tous les joueurs identifiés dans ce round
        sont marqués vivants.
      - À chaque kill (chronologique) : on décrémente la victime,
        puis on snapshot l'état du tireur.
      - is_clutch_moment = vrai si le tireur est seul survivant
        dans son équipe face à ≥1 ennemi.

    Note : on ne peut pas assumer 5v5 exact (abandons, déconnexions).
    On compte les joueurs réellement apparus dans les kills du round.
    """
    if not kills:
        return []

    states = []

    # Grouper les kills par round
    by_round: dict[int, list[dict]] = {}
    for k in kills:
        by_round.setdefault(k["round_num"], []).append(k)

    for round_num, rkills in sorted(by_round.items()):
        rkills = sorted(rkills, key=lambda k: k["tick"])

        # Recenser tous les joueurs du round et leur side
        side_map: dict[str, str] = {}
        for k in rkills:
            if k["attacker_name"] and k["attacker_side"]:
                side_map[k["attacker_name"]] = k["attacker_side"]
            if k["victim_name"] and k["victim_side"]:
                side_map[k["victim_name"]] = k["victim_side"]

        # Tous vivants au début du round
        alive: dict[str, bool] = {p: True for p in side_map}

        for k in rkills:
            attacker = k["attacker_name"]
            victim   = k["victim_name"]
            tick     = k["tick"]
            att_side = side_map.get(attacker, "")

            # Kill → victime morte
            if victim in alive:
                alive[victim] = False

            if not att_side or not attacker:
                continue

            opp_side = "T" if att_side == "CT" else "CT"

            att_alive = sum(1 for p, a in alive.items() if a and side_map.get(p) == att_side)
            opp_alive = sum(1 for p, a in alive.items() if a and side_map.get(p) == opp_side)

            states.append({
                "round_num":        round_num,
                "tick":             tick,
                "attacker":         attacker,
                "attacker_side":    att_side,
                "teammates_alive":  att_alive,   # inclut le tireur lui-même
                "enemies_alive":    opp_alive,
                "is_clutch_moment": att_alive == 1 and opp_alive >= 1,
            })

    return sorted(states, key=lambda s: s["tick"])


# ── Rounds ────────────────────────────────────────────────────

def _extract_rounds(dem: Demo) -> list[dict]:
    rounds = []
    try:
        if dem.rounds is not None and len(dem.rounds) > 0:
            for row in dem.rounds.to_dicts():
                rounds.append({
                    "round_num":   row.get("round_num", 0),
                    "start_tick":  row.get("freeze_end_tick") or row.get("start_tick", 0),
                    "end_tick":    row.get("end_tick", 0) or row.get("official_end_tick", 0),
                    "winner_side": row.get("winner_side", ""),
                })
    except Exception as e:
        log.warning(f"Extraction rounds échouée : {e}")
    return rounds


# ── Bombe ─────────────────────────────────────────────────────

def _extract_bomb_events(dem: Demo) -> list[dict]:
    events = []
    try:
        for attr, etype in [("bomb_plants", "plant"), ("bomb_defuses", "defuse")]:
            df = getattr(dem, attr, None)
            if df is not None and len(df) > 0:
                for row in df.to_dicts():
                    events.append({
                        "type":      etype,
                        "tick":      row.get("tick", 0),
                        "player":    row.get("player_name") or row.get("name", ""),
                        "round_num": row.get("round_num", 0),
                    })
    except Exception as e:
        log.warning(f"Extraction bomb events échouée : {e}")
    return events


# ── Utilitaires ───────────────────────────────────────────────

def _extract_player_names(kills: list[dict]) -> list[str]:
    names = set()
    for k in kills:
        if k.get("attacker_name"):
            names.add(k["attacker_name"])
        if k.get("victim_name"):
            names.add(k["victim_name"])
    return sorted(names)


def _estimate_duration(kills: list[dict], rounds: list[dict]) -> int:
    max_tick = 0
    for k in kills:
        max_tick = max(max_tick, k.get("tick", 0))
    for r in rounds:
        max_tick = max(max_tick, r.get("end_tick", 0))
    return max_tick
