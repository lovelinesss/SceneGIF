"""
Multi-video viral pattern analytics engine for SceneGIF (Workbench Modal + MCP tool).

Computes strictly actionable, editor-grade aggregate metrics across 2..50+ analyzed videos
(NO vanity word clouds or arbitrary scores):
  1. Golden 3s Hook Patterns: exact 0-3s hook quotes, opening visual/script tags, cuts & chars in 3s
  2. High-Frequency Script Structure Formulas: ordered story stages with hit ratios & clickable examples
  3. Key Conversion Milestone Timings: first product reveal, first pain point, first proof/demo,
     first offer/price mechanism, and pain->proof gap (median + avg + hit ratio + examples)
  4. Editing Rhythm & VFX Habits: opening/mid/tail median shot lengths, fast-cut ratio, VFX usage
  5. Speech Density: median chars/sec, chars per shot, and golden-3s char capacity
"""

import re
import statistics
from typing import Any, Dict, List, Optional, Tuple


def _median(vals: List[float]) -> float:
    if not vals:
        return 0.0
    return round(float(statistics.median(vals)), 2)


def _avg(vals: List[float]) -> float:
    if not vals:
        return 0.0
    return round(sum(vals) / len(vals), 2)


def _clean_char_count(text: str) -> int:
    return len(re.sub(r"[\s，,。！？!?；;、:：\"'“”‘’()（）\-—]+", "", str(text or "")))


def _scene_stage_label(visual_tags: List[str], text_tags: List[str]) -> str:
    """Collapse a shot's tags into a crisp macro narrative stage for formula discovery."""
    vt_set = set(visual_tags)
    tt_set = set(text_tags)
    if "痛点展示" in vt_set or "痛点" in tt_set:
        return "痛点"
    if "实验" in vt_set or "超级效果" in vt_set or "效果质地" in vt_set:
        return "效果/实测"
    if "机制" in tt_set:
        return "机制/促单"
    if "权威背书" in tt_set:
        return "权威背书"
    if "USP" in tt_set or "品类PK" in tt_set:
        return "核心卖点"
    if any("使用动作" in t for t in vt_set):
        return "上脸/使用"
    if "产品展示" in vt_set:
        return "产品展示"
    if "真人口播" in vt_set:
        return "真人口播"
    if "人群" in tt_set or "场景" in tt_set or "需求" in tt_set or "情绪" in tt_set:
        return "场景/人群"
    return ""


def _build_stage_formula(scenes: List[Dict[str, Any]], split_fn) -> str:
    """Compress consecutive duplicate stages into a clean 2..5 step story arc."""
    seq: List[str] = []
    for sc in scenes:
        vt, tt = split_fn(sc.get("tags"))
        st = _scene_stage_label(vt, tt)
        if not st:
            continue
        if not seq or seq[-1] != st:
            seq.append(st)
    if len(seq) < 2:
        return seq[0] if seq else ""
    # Deduplicate while preserving first appearance order if arc is overly repetitive
    if len(seq) > 5:
        uniq: List[str] = []
        for s in seq:
            if s not in uniq:
                uniq.append(s)
        seq = uniq[:5]
    return " → ".join(seq[:5])


def analyze_viral_patterns(
    job_ids: Optional[List[str]] = None,
    query: str = "",
    limit: int = 50,
) -> Dict[str, Any]:
    """
    Aggregate actionable viral patterns across selected `job_ids` (or all completed jobs
    matching `query`, up to `limit`).
    """
    from .job_store import get_job, init_job_store, list_completed_jobs
    from .mcp_server import _extract_job_metrics, _parse_metric_number, _split_visual_and_text_tags
    from .speech_recognition import extract_precise_hook_3s_text

    init_job_store()
    limit = max(1, min(100, int(limit or 50)))
    clean_ids = [str(x).strip() for x in (job_ids or []) if str(x).strip()]
    q = str(query or "").strip().lower()

    full_jobs: List[Dict[str, Any]] = []
    if clean_ids:
        seen = set()
        for jid in clean_ids[:limit]:
            if jid in seen:
                continue
            seen.add(jid)
            j = get_job(jid)
            if j and j.get("scenes"):
                full_jobs.append(j)
    else:
        summaries = list_completed_jobs(limit=500)
        for s in summaries:
            if q:
                hay = f"{s.get('video_filename') or ''} {s.get('search_text') or ''}".lower()
                if q not in hay:
                    continue
            j = get_job(str(s.get("job_id") or ""))
            if j and j.get("scenes"):
                full_jobs.append(j)
            if len(full_jobs) >= limit:
                break

    n_videos = len(full_jobs)
    if n_videos == 0:
        return {
            "ok": True,
            "sample_count": 0,
            "message": "未找到可用于分析的已拆解视频，请先拆解至少 2 条视频或放宽筛选条件。",
        }

    # Accumulators
    hook_cuts_vals: List[float] = []
    hook_chars_vals: List[float] = []
    opening_vis_map: Dict[str, List[Dict[str, Any]]] = {}
    opening_scr_map: Dict[str, List[Dict[str, Any]]] = {}
    hook_samples: List[Dict[str, Any]] = []

    formula_map: Dict[str, List[Dict[str, Any]]] = {}

    milestones_raw: Dict[str, List[Tuple[float, Dict[str, Any]]]] = {
        "first_product": [],
        "first_pain": [],
        "first_proof": [],
        "first_offer": [],
        "pain_to_proof_gap": [],
    }

    total_durs: List[float] = []
    scene_counts: List[float] = []
    all_shot_durs: List[float] = []
    opening_shot_durs: List[float] = []
    first_half_durs: List[float] = []
    second_half_durs: List[float] = []
    fast_cut_total = 0
    shot_total = 0
    vfx_map: Dict[str, List[Dict[str, Any]]] = {}

    cps_vals: List[float] = []
    shot_chars_vals: List[float] = []
    copywriting_samples_raw: List[Dict[str, Any]] = []

    for job in full_jobs:
        jid = str(job.get("job_id") or "")
        fname = str(job.get("video_filename") or "未命名视频")
        short_name = re.sub(r"\.(mp4|mov|mkv|webm|m4v|avi)$", "", fname, flags=re.I)
        scenes = job.get("scenes") or []
        metrics = _extract_job_metrics(job)
        likes_str = str(metrics.get("likes") or "")
        likes_num = _parse_metric_number(likes_str)

        tot_dur = max(
            float(scenes[-1].get("end") or 0),
            sum(float(s.get("duration") or 0) for s in scenes),
        )
        if tot_dur <= 0.1:
            continue

        total_durs.append(tot_dur)
        scene_counts.append(float(len(scenes)))
        half_pt = tot_dur / 2.0

        # 1. Golden 3s Hook
        hook_text = extract_precise_hook_3s_text(scenes, cutoff_sec=3.0)
        hook_chars = _clean_char_count(hook_text)
        cuts_3s = sum(1 for s in scenes if float(s.get("start") or 0) < 3.0)
        hook_cuts_vals.append(float(cuts_3s))
        if hook_chars > 0:
            hook_chars_vals.append(float(hook_chars))

        first_vt, first_tt = _split_visual_and_text_tags(scenes[0].get("tags"))
        # Include any tag appearing in shots starting < 3.0s for opening tag stats
        seen_open_v = set()
        seen_open_t = set()
        for sc in scenes:
            if float(sc.get("start") or 0) >= 3.0:
                break
            vt, tt = _split_visual_and_text_tags(sc.get("tags"))
            for t in vt:
                if t not in seen_open_v:
                    seen_open_v.add(t)
                    opening_vis_map.setdefault(t, []).append({
                        "job_id": jid, "video_name": short_name, "likes": likes_str, "hook": hook_text[:48]
                    })
            for t in tt:
                if t not in seen_open_t:
                    seen_open_t.add(t)
                    opening_scr_map.setdefault(t, []).append({
                        "job_id": jid, "video_name": short_name, "likes": likes_str, "hook": hook_text[:48]
                    })

        hook_samples.append({
            "job_id": jid,
            "video_name": short_name,
            "hook_text": hook_text or "(无前3秒口播)",
            "hook_chars": hook_chars,
            "cuts_in_3s": cuts_3s,
            "first_visual": first_vt[0] if first_vt else "",
            "first_script": first_tt[0] if first_tt else "",
            "likes": likes_str,
            "_likes_num": likes_num,
        })

        # 2. Structure Formula
        formula = _build_stage_formula(scenes, _split_visual_and_text_tags)
        if formula:
            formula_map.setdefault(formula, []).append({
                "job_id": jid, "video_name": short_name, "likes": likes_str, "_likes_num": likes_num
            })

        # 3 & 4 & 5: Per-scene scan for milestones, rhythm, VFX, speech density
        first_prod_t: Optional[Tuple[float, int]] = None
        first_pain_t: Optional[Tuple[float, int]] = None
        first_proof_t: Optional[Tuple[float, int]] = None
        first_offer_t: Optional[Tuple[float, int]] = None
        seen_vfx_in_video = set()
        total_spoken_chars = 0

        for idx_i, sc in enumerate(scenes, start=1):
            s_idx = int(sc.get("index") or idx_i)
            st = float(sc.get("start") or 0.0)
            dur = float(sc.get("duration") or 0.0)
            if dur <= 0:
                dur = max(0.0, float(sc.get("end") or st) - st)
            all_shot_durs.append(dur)
            shot_total += 1
            if dur < 1.5:
                fast_cut_total += 1
            if st < 3.0:
                opening_shot_durs.append(dur)
            if st + dur / 2.0 <= half_pt:
                first_half_durs.append(dur)
            else:
                second_half_durs.append(dur)

            vt, tt = _split_visual_and_text_tags(sc.get("tags"))
            if first_prod_t is None and ("产品展示" in vt or any("使用动作" in t for t in vt)):
                first_prod_t = (round(st, 1), s_idx)
            if first_pain_t is None and ("痛点展示" in vt or "痛点" in tt):
                first_pain_t = (round(st, 1), s_idx)
            if first_proof_t is None and any(t in vt for t in ("效果质地", "实验", "超级效果")):
                first_proof_t = (round(st, 1), s_idx)
            if first_offer_t is None and ("机制" in tt):
                first_offer_t = (round(st, 1), s_idx)

            vfx = str(sc.get("vfx_tag") or "").strip()
            if vfx and vfx not in seen_vfx_in_video:
                seen_vfx_in_video.add(vfx)
                vfx_map.setdefault(vfx, []).append({
                    "job_id": jid, "video_name": short_name, "scene_index": s_idx, "sec": round(st, 1)
                })

            sc_chars = _clean_char_count(sc.get("text") or sc.get("golden_quote") or "")
            if sc_chars > 0:
                total_spoken_chars += sc_chars
                shot_chars_vals.append(float(sc_chars))

        if total_spoken_chars >= 10 and tot_dur >= 2.0:
            cps_vals.append(total_spoken_chars / tot_dur)

        # Natural spoken excerpt for copywriting tone reference
        spoken_chunks = [str(sc.get("text") or "").strip() for sc in scenes if str(sc.get("text") or "").strip()]
        if spoken_chunks and total_spoken_chars >= 30:
            joined_spoken = " ".join(spoken_chunks)
            joined_spoken = re.sub(r"\s+", " ", joined_spoken).strip()
            copywriting_samples_raw.append({
                "job_id": jid,
                "video_name": short_name,
                "likes": likes_str,
                "char_count": total_spoken_chars,
                "speech_cps": round(total_spoken_chars / max(1.0, tot_dur), 1),
                "excerpt": (joined_spoken[:180] + "…") if len(joined_spoken) > 180 else joined_spoken,
                "_likes_num": likes_num,
            })

        if first_prod_t is not None:
            milestones_raw["first_product"].append((first_prod_t[0], {"job_id": jid, "video_name": short_name, "sec": first_prod_t[0], "scene_index": first_prod_t[1]}))
        if first_pain_t is not None:
            milestones_raw["first_pain"].append((first_pain_t[0], {"job_id": jid, "video_name": short_name, "sec": first_pain_t[0], "scene_index": first_pain_t[1]}))
        if first_proof_t is not None:
            milestones_raw["first_proof"].append((first_proof_t[0], {"job_id": jid, "video_name": short_name, "sec": first_proof_t[0], "scene_index": first_proof_t[1]}))
        if first_offer_t is not None:
            milestones_raw["first_offer"].append((first_offer_t[0], {"job_id": jid, "video_name": short_name, "sec": first_offer_t[0], "scene_index": first_offer_t[1]}))
        if first_pain_t is not None and first_proof_t is not None and first_proof_t[0] >= first_pain_t[0]:
            gap = round(first_proof_t[0] - first_pain_t[0], 1)
            milestones_raw["pain_to_proof_gap"].append((gap, {"job_id": jid, "video_name": short_name, "sec": gap, "scene_index": first_proof_t[1]}))

    def _pack_tag_dist(mp: Dict[str, List[Dict[str, Any]]], top_n: int = 6) -> List[Dict[str, Any]]:
        ranked = sorted(mp.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:top_n]
        return [
            {
                "tag": k,
                "count": len(v),
                "ratio_pct": round(len(v) * 100.0 / max(1, n_videos), 1),
                "examples": v[:5],
            }
            for k, v in ranked
        ]

    hook_samples.sort(key=lambda x: (x["_likes_num"], x["hook_chars"]), reverse=True)
    for h in hook_samples:
        h.pop("_likes_num", None)

    formula_ranked = sorted(formula_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:6]
    structure_patterns = []
    for f_str, exs in formula_ranked:
        exs_sorted = sorted(exs, key=lambda x: x["_likes_num"], reverse=True)
        clean_exs = [{k: v for k, v in e.items() if k != "_likes_num"} for e in exs_sorted[:5]]
        structure_patterns.append({
            "formula": f_str,
            "count": len(exs),
            "ratio_pct": round(len(exs) * 100.0 / max(1, n_videos), 1),
            "examples": clean_exs,
        })

    milestone_labels = {
        "first_product": "首次露产品",
        "first_pain": "首次抛痛点",
        "first_proof": "首次出效果/实测",
        "first_offer": "首次抛价格/机制",
        "pain_to_proof_gap": "痛点→实测间隔",
    }
    key_timings = []
    for key, label in milestone_labels.items():
        entries = milestones_raw[key]
        vals = [e[0] for e in entries]
        key_timings.append({
            "key": key,
            "label": label,
            "hit_count": len(entries),
            "total_count": n_videos,
            "hit_ratio_pct": round(len(entries) * 100.0 / max(1, n_videos), 1),
            "median_sec": _median(vals) if vals else None,
            "avg_sec": _avg(vals) if vals else None,
            "examples": [e[1] for e in entries[:5]],
        })

    vfx_ranked = sorted(vfx_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:6]
    vfx_usage = [
        {
            "vfx": k,
            "count": len(v),
            "ratio_pct": round(len(v) * 100.0 / max(1, n_videos), 1),
            "examples": v[:5],
        }
        for k, v in vfx_ranked
    ]

    copywriting_samples_raw.sort(key=lambda x: (x["_likes_num"], x["char_count"]), reverse=True)
    copywriting_samples = [
        {k: v for k, v in item.items() if k != "_likes_num"}
        for item in copywriting_samples_raw[:5]
    ]

    return {
        "ok": True,
        "sample_count": n_videos,
        "query": query,
        "hook_3s": {
            "median_cuts_in_3s": _median(hook_cuts_vals),
            "avg_cuts_in_3s": _avg(hook_cuts_vals),
            "median_chars_in_3s": _median(hook_chars_vals),
            "avg_chars_in_3s": _avg(hook_chars_vals),
            "opening_visual_tags": _pack_tag_dist(opening_vis_map, 6),
            "opening_script_tags": _pack_tag_dist(opening_scr_map, 6),
            "hook_samples": hook_samples[:10],
        },
        "structure_patterns": structure_patterns,
        "copywriting_samples": copywriting_samples,
        "key_timings": key_timings,
        "editing_rhythm": {
            "median_total_dur_sec": _median(total_durs),
            "median_scene_count": _median(scene_counts),
            "median_cut_sec": _median(all_shot_durs),
            "fast_cut_ratio_pct": round(fast_cut_total * 100.0 / max(1, shot_total), 1),
            "phase_median_sec": {
                "opening_3s": _median(opening_shot_durs),
                "first_half": _median(first_half_durs),
                "second_half": _median(second_half_durs),
            },
            "vfx_usage": vfx_usage,
        },
        "speech_density": {
            "median_cps": _median(cps_vals),
            "avg_cps": _avg(cps_vals),
            "median_chars_per_scene": _median(shot_chars_vals),
            "median_hook3s_chars": _median(hook_chars_vals),
        },
    }
