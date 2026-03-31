# CS2 Auto Clipper

Pipeline automatique : `.dem` → 11 clips MP4 (10 joueurs + 1 global).

---

## Structure du projet

```
cs2-clipper/
├── main.py                    ← point d'entrée CLI
├── config.py                  ← tous les paramètres
├── requirements.txt
│
├── parse/
│   └── demo_parser.py         ← lecture .dem via awpy
├── detect/
│   └── moment_detector.py     ← détection kills / ACE / clutch / bombe
├── scripts/
│   └── cfg_generator.py       ← génération .cfg CS2
├── render/
│   └── cs2_renderer.py        ← lancement CS2 headless + surveillance
├── encode/
│   └── ffmpeg_encoder.py      ← TGA → MP4 via ffmpeg
├── orchestrate/
│   └── pipeline.py            ← chef d'orchestre
│
├── demos/                     ← mettre les .dem ici
├── output/                    ← clips MP4 générés ici
└── logs/                      ← logs de pipeline
```

---

## Installation

### 1. Python 3.11+

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/Mac
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. ffmpeg

**Windows :**
```
winget install ffmpeg
# ou télécharger https://ffmpeg.org/download.html et ajouter au PATH
```

**Linux (VM Paperspace) :**
```bash
sudo apt update && sudo apt install -y ffmpeg
```

### 3. CS2 (pour le rendu uniquement)

Installer via Steam. Vérifier que le chemin dans `config.py` est correct :

```python
CS2_EXE = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe")
```

Sur la VM Paperspace (Windows) :
```
C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe
```

---

## Utilisation

### Test rapide (parsing + détection seulement, sans CS2)

```bash
python main.py demos/spirit-vs-navi-m1-ancient.dem --dry-run
```

Cela génère dans `output/<dem_name>/` :
- `raw_events.json` — events bruts
- `moments.json` — tous les moments détectés avec scores
- `jobs.json` — liste des 11 clips à rendre

### Pipeline complet (avec CS2 et ffmpeg)

```bash
python main.py demos/spirit-vs-navi-m1-ancient.dem
```

### Avec chemin CS2 personnalisé

```bash
python main.py demos/spirit-vs-navi-m1-ancient.dem --cs2 "D:\Steam\cs2.exe"
```

### Encoder des frames déjà dumpées (sans relancer CS2)

```bash
python main.py demos/spirit-vs-navi-m1-ancient.dem --skip-render
```

---

## Paramètres clés (config.py)

| Paramètre | Défaut | Description |
|---|---|---|
| `TICKRATE` | 128 | Tickrate des démos compétitives |
| `PRE_MARGIN` | 384 | Ticks avant le premier event (~3s) |
| `POST_MARGIN` | 512 | Ticks après le dernier event (~4s) |
| `MERGE_WINDOW` | 1280 | Fenêtre de fusion de kills (~10s) |
| `ACE_THRESHOLD` | 5 | Kills dans un round = ACE |
| `RENDER_FPS` | 60 | FPS du rendu CS2 |
| `VIDEO_CRF` | 18 | Qualité H264 (18=quasi-lossless) |
| `GLOBAL_TOP_N_MOMENTS` | 15 | Moments retenus pour le clip global |

---

## Workflow de test recommandé

### Étape 1 — Valider le parsing

```bash
python main.py demos/ma_demo.dem --dry-run
```

Vérifier `output/<dem>/moments.json` : est-ce que les moments détectés ont du sens ?

### Étape 2 — Ajuster les paramètres

Dans `config.py`, tuner :
- `PRE_MARGIN` / `POST_MARGIN` si les clips coupent trop tôt/tard
- `MERGE_WINDOW` si des kills sont séparés à tort
- `SCORE_WEIGHTS` pour changer la priorité des events

### Étape 3 — Tester le rendu sur 1 seul clip

Modifier temporairement `pipeline.py` pour ne traiter qu'un seul joueur, ou utiliser :

```python
# Dans un script de test rapide
from orchestrate.pipeline import run_pipeline
run_pipeline("demos/ma_demo.dem", dry_run=False)
# Mais n'exécuter que le premier job dans render_all_sequential
```

### Étape 4 — Pipeline complet

Une fois le rendu d'un clip validé, lancer le pipeline complet.

---

## Outputs générés

```
output/
└── spirit-vs-navi-m1-ancient/
    ├── raw_events.json          ← debug: events bruts
    ├── moments.json             ← debug: moments détectés
    ├── jobs.json                ← debug: liste des 11 jobs
    ├── pipeline_result.json     ← résumé final
    ├── cfgs/
    │   ├── donk_highlights.cfg
    │   ├── zywoo_highlights.cfg
    │   └── highlights_global.cfg
    ├── frames/                  ← supprimé après encode
    └── clips/
        ├── donk_highlights.mp4
        ├── zywoo_highlights.mp4
        ├── ...
        └── highlights_global.mp4
```

---

## Problèmes fréquents

### `FileNotFoundError: awpy`
```bash
pip install awpy --upgrade
```

### CS2 ne démarre pas
- Vérifier le chemin `CS2_EXE` dans `config.py`
- S'assurer que Steam est lancé et connecté
- Sur VM : vérifier que le GPU est bien détecté (`dxdiag`)

### Frames TGA non générées
- Vérifier que `startmovie` fonctionne en lançant CS2 manuellement avec le .cfg
- Le chemin `frames_dir` dans le .cfg doit exister avant le lancement
- CS2 n'accepte pas les chemins avec des espaces sans guillemets

### ffmpeg : erreur de pattern
- Les frames doivent être nommées `nom_0001.tga`, `nom_0002.tga`, etc.
- CS2 `startmovie` génère ce format automatiquement

---

## Évolution vers 11 VMs parallèles

Le pipeline est conçu pour cette évolution. Chaque `ClipJob` est indépendant.
Pour paralléliser, il suffira de lancer `render_clip(job)` sur 11 VMs distinctes
via un orchestrateur (Celery, Ray, ou même SSH + subprocess).

La fonction `_save_jobs_manifest()` génère un `jobs.json` qui peut servir
de queue de travail distribuée.
