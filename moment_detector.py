# ============================================================
#  detect/moment_detector.py
#  Détection de tous les types de moments pour chaque joueur
#  et calcul du score de pertinence pour le clip global.
#
#  Types détectés :
#    kills        — séquence de kills consécutifs
#    ace          — 5 kills dans un même round
#    clutch       — 1vX : seul survivant dans son équipe
#    opening_kill — premier kill du round
#    bomb_plant   — joueur plante la bombe
#    bomb_defuse  — joueur désamorce la bombe
# ============================================================

import logging
from dataclasses import dataclass, field
from typing import Optional

from parse.demo_parser import RawDemoData
import config

log = logging.getLogger(__name__)


# ── Structures de données ─────────────────────────────────────

@dataclass
class Moment:
    """Un moment clipable : fenêtre de ticks + métadonnées."""
    start_tick:   int
    end_tick:     int
    player:       str        # "" = moment global
    moment_type:  str        # kills | ace | clutch | opening_kill | bomb_plant | bomb_defuse | global
    kills:        int   = 0
    headshots:    int   = 0
    score:        float = 0.0
    round_num:    int   = 0
    description:  str   = ""
    # Métadonnées clutch
    clutch_vs:    int   = 0  # X dans 1vX (0 si pas un clutch)

    def duration_ticks(self) -> int:
        return self.end_tick - self.start_tick

    def duration_sec(self, tickrate: int = 128) -> float:
        return self.duration_ticks() / tickrate


@dataclass
class DetectionResult:
    """Résultat complet de détection pour une démo."""
    tickrate:       int
    per_player:     dict[str, list[Moment]]  # player_name → moments
    global_moments: list[Moment]             # top moments toutes équipes


# ── Point d'entrée ────────────────────────────────────────────

def detect_all_moments(data: RawDemoData) -> DetectionResult:
    """
    Détecte tous les moments pour chaque joueur + clip global.

    Returns:
        DetectionResult avec per_player et global_moments
    """
    tickrate = data.tickrate or config.TICKRATE
    log.info(f"Détection sur {len(data.player_names)} joueurs (tickrate={tickrate})")

    per_player: dict[str, list[Moment]] = {}
    for player in data.player_names:
        moments = _detect_for_player(player, data, tickrate)
        per_player[player] = moments
        _log_player_summary(player, moments)

    global_moments = _build_global_highlights(data, tickrate)
    log.info(f"Moments globaux (clip #11) : {len(global_moments)}")

    return DetectionResult(
        tickrate       = tickrate,
        per_player     = per_player,
        global_moments = global_moments,
    )


# ── Détection par joueur ──────────────────────────────────────

def _detect_for_player(player: str, data: RawDemoData, tickrate: int) -> list[Moment]:
    """Agrège tous les types de moments d'un joueur."""
    kill_moments  = _merge_kill_moments(player, data.kills, tickrate)
    clutch_moments = _detect_clutch_moments(player, data, tickrate)
    bomb_moments  = _detect_bomb_moments(player, data.bomb_events)

    all_moments = kill_moments + clutch_moments + bomb_moments
    all_moments.sort(key=lambda m: m.start_tick)

    # Fusionner chevauchements (un clutch peut être aussi un ACE)
    merged = _merge_overlapping(all_moments)

    # Scorer en dernier (après fusion)
    for m in merged:
        m.score = _score_moment(m)

    return merged


# ── Kills + ACE + Opening kill ───────────────────────────────

def _merge_kill_moments(player: str, kills: list[dict], tickrate: int) -> list[Moment]:
    """
    Regroupe les kills consécutifs du joueur en moments.
    Détecte ensuite ACE et opening kill sur chaque moment.
    """
    player_kills = sorted(
        [k for k in kills if k.get("attacker_name") == player],
        key=lambda k: k["tick"],
    )
    if not player_kills:
        return []

    moments: list[Moment] = []
    current: Optional[dict] = None

    for kill in player_kills:
        tick     = kill["tick"]
        hs       = bool(kill.get("headshot", False))
        rnum     = kill.get("round_num", 0)

        if current is None:
            current = {"start_tick": tick, "end_tick": tick,
                       "kills": 1, "headshots": int(hs), "round_num": rnum}
            continue

        if tick - current["end_tick"] <= config.MERGE_WINDOW:
            current["end_tick"]   = tick
            current["kills"]     += 1
            current["headshots"] += int(hs)
            current["round_num"]  = rnum
        else:
            moments.append(_bucket_to_moment(player, current))
            current = {"start_tick": tick, "end_tick": tick,
                       "kills": 1, "headshots": int(hs), "round_num": rnum}

    if current:
        moments.append(_bucket_to_moment(player, current))

    # Enrichir chaque moment : ACE, opening kill
    for m in moments:
        _enrich_kill_moment(m, player, kills)

    return moments


def _enrich_kill_moment(moment: Moment, player: str, all_kills: list[dict]) -> None:
    """Classifie ACE, opening kill, ou kills normaux."""
    # ACE : le joueur a fait ≥5 kills dans ce round
    round_kills_by_player = [
        k for k in all_kills
        if k.get("attacker_name") == player and k.get("round_num") == moment.round_num
    ]
    if len(round_kills_by_player) >= config.ACE_THRESHOLD:
        moment.moment_type = "ace"
        moment.description = f"ACE {len(round_kills_by_player)}K — round {moment.round_num}"
        return

    # Opening kill : ce joueur a fait le premier kill du round
    round_kills_all = [k for k in all_kills if k.get("round_num") == moment.round_num]
    if round_kills_all:
        first_tick = min(k["tick"] for k in round_kills_all)
        player_first = min(
            (k["tick"] for k in round_kills_all if k.get("attacker_name") == player),
            default=None,
        )
        if player_first is not None and player_first == first_tick:
            moment.moment_type = "opening_kill"
            moment.description = f"Opening kill — round {moment.round_num}"
            return

    # Kills normaux
    hs_str = f" ({moment.headshots} HS)" if moment.headshots else ""
    moment.description = f"{moment.kills}K{hs_str} — round {moment.round_num}"


# ── Clutch 1vX ───────────────────────────────────────────────

def _detect_clutch_moments(player: str, data: RawDemoData, tickrate: int) -> list[Moment]:
    """
    Détecte les clutchs du joueur en utilisant les clutch_states
    reconstruits dans demo_parser.

    Un clutch commence quand le joueur se retrouve seul (teammates_alive=1)
    face à ≥1 ennemi, et se termine à la fin du round.

    On ne génère qu'un seul moment par round de clutch, même si le joueur
    enchaîne plusieurs kills en clutch.
    """
    if not data.clutch_states:
        return []

    # Trouver les rounds où le joueur est en situation de clutch
    clutch_rounds: dict[int, dict] = {}   # round_num → {start_tick, max_enemies, kills}

    for state in data.clutch_states:
        if state["attacker"] != player:
            continue
        if not state["is_clutch_moment"]:
            continue

        rnum = state["round_num"]
        if rnum not in clutch_rounds:
            clutch_rounds[rnum] = {
                "start_tick":  state["tick"],
                "end_tick":    state["tick"],
                "max_enemies": state["enemies_alive"],
                "kills":       1,
            }
        else:
            cr = clutch_rounds[rnum]
            cr["end_tick"]    = state["tick"]
            cr["max_enemies"] = max(cr["max_enemies"], state["enemies_alive"])
            cr["kills"]      += 1

    if not clutch_rounds:
        return []

    # Chercher la fin de chaque round dans les données de rounds
    round_end_ticks: dict[int, int] = {}
    for r in data.rounds:
        round_end_ticks[r["round_num"]] = r.get("end_tick", 0)

    moments = []
    for rnum, cr in clutch_rounds.items():
        # Fin = fin du round ou dernier kill clutch + marge
        round_end = round_end_ticks.get(rnum, 0)
        end_tick  = max(cr["end_tick"] + config.POST_MARGIN * 2, round_end)
        vs_str    = f"1v{cr['max_enemies']}"

        moments.append(Moment(
            start_tick  = cr["start_tick"] - config.PRE_MARGIN,
            end_tick    = end_tick,
            player      = player,
            moment_type = "clutch",
            kills       = cr["kills"],
            round_num   = rnum,
            clutch_vs   = cr["max_enemies"],
            description = f"Clutch {vs_str} — round {rnum}",
        ))

    return moments


# ── Bombe ─────────────────────────────────────────────────────

def _detect_bomb_moments(player: str, bomb_events: list[dict]) -> list[Moment]:
    """Crée un moment clipable pour chaque plant/defuse du joueur."""
    moments = []
    for ev in bomb_events:
        if ev.get("player") != player:
            continue
        tick  = ev["tick"]
        etype = ev["type"]   # "plant" ou "defuse"
        mtype = f"bomb_{etype}"
        moments.append(Moment(
            start_tick  = tick - config.PRE_MARGIN,
            end_tick    = tick + config.POST_MARGIN * 2,
            player      = player,
            moment_type = mtype,
            round_num   = ev.get("round_num", 0),
            description = f"Bombe {etype} — round {ev.get('round_num', 0)}",
        ))
    return moments


# ── Highlights globaux (clip #11) ────────────────────────────

def _build_global_highlights(data: RawDemoData, tickrate: int) -> list[Moment]:
    """
    Sélectionne les N meilleurs moments toutes équipes confondues
    pour le clip de highlights objectifs.

    Objectivité : le score est basé sur des métriques de jeu mesurables
    (kills, headshots, ACE, clutch, ouvertures), pas sur le nom du joueur.
    """
    all_moments: list[Moment] = []
    for player in data.player_names:
        moments = _detect_for_player(player, data, tickrate)
        all_moments.extend(moments)

    # Trier par score décroissant
    all_moments.sort(key=lambda m: m.score, reverse=True)
    top = all_moments[:config.GLOBAL_TOP_N_MOMENTS]

    # Re-trier chronologiquement pour le clip
    top.sort(key=lambda m: m.start_tick)

    # Fusionner les chevauchements (deux joueurs au même instant)
    merged = _merge_overlapping(top)

    for m in merged:
        m.player = ""   # global = pas de joueur spécifique

    return merged


# ── Scoring ───────────────────────────────────────────────────

def _score_moment(m: Moment) -> float:
    """Score de pertinence d'un moment. Plus c'est haut, plus c'est clipable."""
    w = config.SCORE_WEIGHTS
    score = m.kills * w["kill"]
    score += m.headshots * w["headshot_bonus"]

    type_scores = {
        "ace":          w["ace"],
        "clutch":       w["clutch"],
        "bomb_plant":   w["bomb_plant"],
        "bomb_defuse":  w["bomb_defuse"],
        "opening_kill": w["opening_kill"],
    }
    score += type_scores.get(m.moment_type, 0.0)

    # Bonus clutch selon le nombre d'adversaires
    if m.moment_type == "clutch" and m.clutch_vs >= 2:
        score += (m.clutch_vs - 1) * 0.5   # 1v2 = +0.5, 1v3 = +1.0, etc.

    return round(score, 2)


# ── Utilitaires ───────────────────────────────────────────────

def _bucket_to_moment(player: str, bucket: dict) -> Moment:
    return Moment(
        start_tick  = bucket["start_tick"] - config.PRE_MARGIN,
        end_tick    = bucket["end_tick"]   + config.POST_MARGIN,
        player      = player,
        moment_type = "kills",
        kills       = bucket["kills"],
        headshots   = bucket["headshots"],
        round_num   = bucket["round_num"],
    )


def _merge_overlapping(moments: list[Moment]) -> list[Moment]:
    """Fusionne les moments qui se chevauchent temporellement."""
    if not moments:
        return []
    result = [moments[0]]
    for m in moments[1:]:
        last = result[-1]
        if m.start_tick <= last.end_tick:
            last.end_tick   = max(last.end_tick, m.end_tick)
            last.kills     += m.kills
            last.headshots += m.headshots
            last.score      = max(last.score, m.score)
            # Priorité de type : clutch > ace > opening_kill > kills
            type_priority = {"clutch": 4, "ace": 3, "opening_kill": 2, "kills": 1}
            if type_priority.get(m.moment_type, 0) > type_priority.get(last.moment_type, 0):
                last.moment_type = m.moment_type
                last.description = m.description
                last.clutch_vs   = m.clutch_vs
        else:
            result.append(m)
    return result


def _log_player_summary(player: str, moments: list[Moment]) -> None:
    if not moments:
        log.info(f"  {player:<22} — aucun moment")
        return
    best = max(moments, key=lambda m: m.score)
    types = {}
    for m in moments:
        types[m.moment_type] = types.get(m.moment_type, 0) + 1
    types_str = " | ".join(f"{t}:{n}" for t, n in sorted(types.items()))
    log.info(f"  {player:<22} {len(moments):>2} moments  [{types_str}]  "
             f"meilleur: {best.description} (score={best.score})")
