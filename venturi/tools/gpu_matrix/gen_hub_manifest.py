#!/usr/bin/env python3
"""Generate the complete All-Pairs Same-Floor Hub Matrix Manifest for Pass-2 scout fan-out."""
import json
import os

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")
OUT_PATH = os.path.join(BASE_DIR, "tools/gpu_matrix/hub_matrix_manifest.json")

# Complete non-trivial same-floor all-pairs hub matrix (excluding same-course re-entries and 7310M edges already in chain/)
HUB_EDGES = [
    # --- TIER 1: 3F Clock Room (L6A2) --- (highest Pass-2 ROI: clock-phase interleaving & BitS shortcut!)
    {"edge_name": "3f_rr_to_wmotr",        "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v099.m64", "target_zone": "31.1", "target_portal": "WMotR alcove (3002,2816,5886)", "est_frames": 340, "owner_status": "gpu-matrix (solving now)"},
    {"edge_name": "3f_ttc_to_bits",        "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v100.m64", "target_zone": "21.1", "target_portal": "BitS 70* Door -> Endless Stairs -> Pipe", "est_frames": 360, "owner_status": "gpu-matrix (solving now)"},
    {"edge_name": "3f_ttc_to_rr",          "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v100.m64", "target_zone": "15.1", "target_portal": "RR painting (-3513,2816,5784)", "est_frames": 321, "owner_status": "gpu-matrix (solving now)"},
    {"edge_name": "3f_wmotr_to_ttc_fast",  "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "runs/hub_matrix/demo1_3f_reorg/step1_wmotr.m64", "target_zone": "14.1", "target_portal": "TTC Clock (FAST=1, 0f wait!)", "est_frames": 317, "owner_status": "gpu-matrix (Demo 1)"},
    {"edge_name": "3f_wmotr_to_ttc_stop",  "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "runs/hub_matrix/demo1_3f_reorg/step1_wmotr.m64", "target_zone": "14.1", "target_portal": "TTC Clock (STOPPED=3, +36f)", "est_frames": 353, "owner_status": "ready for scout"},
    {"edge_name": "3f_wmotr_to_rr",        "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "runs/hub_matrix/demo1_3f_reorg/step1_wmotr.m64", "target_zone": "15.1", "target_portal": "RR painting (-3513,2816,5784)", "est_frames": 340, "owner_status": "ready for scout"},
    {"edge_name": "3f_rr_to_ttc_stop",     "tier": 1, "floor": "3F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v099.m64", "target_zone": "14.1", "target_portal": "TTC Clock (STOPPED=3, +32f)", "est_frames": 353, "owner_status": "ready for scout"},
    {"edge_name": "3f_rr_to_bits",         "tier": 2, "floor": "3F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v099.m64", "target_zone": "21.1", "target_portal": "BitS 70* Door -> Pipe", "est_frames": 424, "owner_status": "ready for scout"},

    # --- TIER 1: Castle Basement (L6A3) --- (course batch reorder, HMC->SSL/LLL, SSL->LLL/HMC, LLL->HMC/Lobby-warp!)
    {"edge_name": "basement_ssl_to_lll",       "tier": 1, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v059.m64", "target_zone": "22.1", "target_portal": "LLL painting (-1367,-1177,-3974)", "est_frames": 315, "owner_status": "gpu-matrix (solving now)"},
    {"edge_name": "basement_hmc_de_to_ssl",    "tier": 1, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v046.m64", "target_zone": "8.1",  "target_portal": "SSL painting (-2923,-1177,-1124) from HMC death-exit", "est_frames": 295, "owner_status": "gpu-matrix (batch 2)"},
    {"edge_name": "basement_hmc_to_ssl",       "tier": 1, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v042.m64", "target_zone": "8.1",  "target_portal": "SSL painting (-2923,-1177,-1124)", "est_frames": 340, "owner_status": "ready for scout"},
    {"edge_name": "basement_hmc_de_to_lll",    "tier": 1, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v046.m64", "target_zone": "22.1", "target_portal": "LLL painting (-1367,-1177,-3974) from HMC death-exit", "est_frames": 280, "owner_status": "ready for scout"},
    {"edge_name": "basement_ssl_to_hmc",       "tier": 2, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v059.m64", "target_zone": "7.1",  "target_portal": "HMC pool (2483,-1485,-1894)", "est_frames": 350, "owner_status": "ready for scout"},
    {"edge_name": "basement_lll_to_hmc",       "tier": 2, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v053.m64", "target_zone": "7.1",  "target_portal": "HMC pool (2483,-1485,-1894)", "est_frames": 335, "owner_status": "ready for scout"},
    {"edge_name": "basement_lll_pause_lobby",  "tier": 1, "floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v053.m64", "target_zone": "6.1",  "target_portal": "LLL Pause->Exit Course warp to L6A1 Lobby (replaces V060)", "est_frames": 355, "owner_status": "ready for scout"},
    {"edge_name": "basement_hmc_de_pause_lobby","tier": 1,"floor": "Basement (L6A3)", "from_checkpoint_m64": "tools/jp_port/chain/v046.m64", "target_zone": "6.1",  "target_portal": "HMC Death-Exit -> Pause->Exit Course warp to L6A1 (-44f vs V060!)", "est_frames": 322, "owner_status": "ready for scout"},

    # --- TIER 2: Upstairs 2F (L6A2) --- (2F TSP: THI->TTM->SL->WDW saves ~1,296u / ~29-40f!)
    {"edge_name": "2f_thi_to_ttm",         "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v080.m64", "target_zone": "36.1", "target_portal": "TTM painting (-676,1203,3763)", "est_frames": 330, "owner_status": "ready for scout"},
    {"edge_name": "2f_ttm_to_sl",          "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v073.m64", "target_zone": "10.1", "target_portal": "SL painting (3545,1408,-221)", "est_frames": 345, "owner_status": "ready for scout"},
    {"edge_name": "2f_ttm_to_wdw",         "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v073.m64", "target_zone": "11.1", "target_portal": "WDW painting (-656,1203,-92)", "est_frames": 330, "owner_status": "ready for scout"},
    {"edge_name": "2f_thi_to_wdw",         "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v080.m64", "target_zone": "11.1", "target_portal": "WDW painting (-656,1203,-92)", "est_frames": 355, "owner_status": "ready for scout"},
    {"edge_name": "2f_wdw_to_sl",          "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v092.m64", "target_zone": "10.1", "target_portal": "SL painting (3545,1408,-221)", "est_frames": 350, "owner_status": "ready for scout"},
    {"edge_name": "2f_wdw_to_thi",         "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v092.m64", "target_zone": "13.1", "target_portal": "THI painting (-4682,1306,3064)", "est_frames": 355, "owner_status": "ready for scout"},
    {"edge_name": "2f_sl_to_ttm",          "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v086.m64", "target_zone": "36.1", "target_portal": "TTM painting (-676,1203,3763)", "est_frames": 355, "owner_status": "ready for scout"},
    {"edge_name": "2f_sl_to_thi",          "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v086.m64", "target_zone": "13.1", "target_portal": "THI painting (-4682,1306,3064)", "est_frames": 360, "owner_status": "ready for scout"},
    {"edge_name": "2f_sl_to_3f_stairs",    "tier": 2, "floor": "2F (L6A2)", "from_checkpoint_m64": "tools/jp_port/chain/v086.m64", "target_zone": "15.1", "target_portal": "3F 50* Door -> RR painting", "est_frames": 520, "owner_status": "ready for scout"},

    # --- TIER 3: 1F Lobby (L6A1) --- (cross-course reorder & early/late JRB/BoB/WF/CCM swaps)
    {"edge_name": "1f_ccm_to_wf",          "tier": 3, "floor": "1F (L6A1)", "from_checkpoint_m64": "tools/jp_port/chain/v006.m64", "target_zone": "24.1", "target_portal": "WF painting (260,-306,-4455)", "est_frames": 340, "owner_status": "ready for scout"},
    {"edge_name": "1f_ccm_to_bob",         "tier": 3, "floor": "1F (L6A1)", "from_checkpoint_m64": "tools/jp_port/chain/v006.m64", "target_zone": "9.1",  "target_portal": "BoB painting (-5171,307,-465)", "est_frames": 365, "owner_status": "ready for scout"},
    {"edge_name": "1f_bob_to_wf",          "tier": 3, "floor": "1F (L6A1)", "from_checkpoint_m64": "tools/jp_port/chain/v022.m64", "target_zone": "24.1", "target_portal": "WF painting (260,-306,-4455)", "est_frames": 410, "owner_status": "ready for scout"},
    {"edge_name": "1f_wf_to_bbh",          "tier": 3, "floor": "1F (L6A1)", "from_checkpoint_m64": "tools/jp_port/chain/v016.m64", "target_zone": "4.1",  "target_portal": "Courtyard L26 -> BBH Cage", "est_frames": 560, "owner_status": "ready for scout"},
    {"edge_name": "1f_jrb_to_2f_ttm",      "tier": 3, "floor": "1F (L6A1)", "from_checkpoint_m64": "tools/jp_port/chain/v066.m64", "target_zone": "36.1", "target_portal": "Key 2 Door -> 2F TTM painting", "est_frames": 540, "owner_status": "ready for scout"},
]

manifest = {
    "total_edges": len(HUB_EDGES),
    "by_tier": {
        "tier1": sum(1 for e in HUB_EDGES if e["tier"] == 1),
        "tier2": sum(1 for e in HUB_EDGES if e["tier"] == 2),
        "tier3": sum(1 for e in HUB_EDGES if e["tier"] == 3),
    },
    "edges": HUB_EDGES,
}
with open(OUT_PATH, "w") as f:
    json.dump(manifest, f, indent=2)
print(f"Wrote {OUT_PATH}: {manifest['total_edges']} edges ({manifest['by_tier']})")
