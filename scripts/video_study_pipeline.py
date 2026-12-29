#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨项目通用 YouTube / B站 视频教程抓取、抽帧拼板、精准高清补抽与本地 Whisper 转写流水线。

子命令：
  doctor      一键环境体检（yt-dlp / ffmpeg / agent-reach / Firefox Cookie / faster_whisper + CUDA）
  discover    按查询配置 JSON 通过 agent-reach 礼貌检索 B站 / YouTube 候选（支持时长/播放量过滤与增量去重）
  fetch-bili  B站原生 CC 优先 + 轻量下载抽 3x3/4x3 接触表 + 代表帧 + 无字幕时提取 16kHz wav
  fetch-yt    YouTube 低并发单轨字幕(含 en-US/en-orig 回退) + 官方章节驱动/远程直 seek 抽帧 + 无字幕音频兜底
  fetch-web   抓取网页长文/技术博客/Postmortem（defuddle 优先，agent-reach web read 兜底）落盘 web_sources/
  grab-frames 按精确时间戳远程/本地高清补抽原帧（适合游戏节点树 / Shader 连线 / 参数面板）
  asr         用 faster_whisper（numpy 直读 wav 绕开 PyAV，支持术语 initial_prompt）批量转写
  index       校验多源档案完整性（视频+网页），可选 --write-readme 自动生成标准化 README_INDEX.md
  search      跨 vol*.md、subtitles/*.txt、web_sources/*.md 或共享美学母库(--preset aesthetics)秒搜关键词并附时间戳深链
"""
from __future__ import annotations

import argparse
import concurrent.futures
import html
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 工具探测与通用格式化
# ---------------------------------------------------------------------------

DEFAULT_FFMPEG_FALLBACK = os.environ.get("KB_STUDY_FFMPEG", "")
DEFAULT_YTDLP_FALLBACK = os.environ.get("KB_STUDY_YTDLP", "")
DEFAULT_ASR_PYTHON = os.environ.get("KB_STUDY_ASR_PYTHON", "")


def find_bin(explicit: str | None, name: str, fallback: str | None = None) -> str:
    if explicit:
        return explicit
    found = shutil.which(name)
    if found:
        return found
    if fallback and Path(fallback).exists():
        return fallback
    return name


def find_ffprobe(ffmpeg_bin: str) -> str:
    p = Path(ffmpeg_bin)
    cand = p.with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if cand.exists():
        return str(cand)
    return shutil.which("ffprobe") or "ffprobe"


def fmt_ts(sec: float) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def parse_duration_sec(val: Any) -> int:
    """支持纯秒数、'MM:SS'、'HH:MM:SS'。解析失败返回 0。"""
    if val is None:
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(val))
    s = str(val).strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    parts = s.split(":")
    try:
        nums = [int(float(p)) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        if len(nums) == 3:
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
    except Exception:
        return 0
    return 0


def parse_views_num(val: Any) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val or "").strip().lower().replace(",", "")
    if not s:
        return 0
    try:
        if s.endswith("万"):
            return int(float(s[:-1]) * 10000)
        if s.endswith("k"):
            return int(float(s[:-1]) * 1000)
        if s.endswith("m"):
            return int(float(s[:-1]) * 1_000_000)
        return int(float(s))
    except Exception:
        return 0


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get_duration(ffprobe_bin: str, media_path: str) -> float:
    try:
        r = subprocess.run(
            [
                ffprobe_bin, "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                media_path,
            ],
            capture_output=True, text=True, timeout=15,
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def load_pil_font(size: int, bold: bool = False):
    from PIL import ImageFont
    if bold:
        cands = [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\arialbd.ttf"]
    else:
        cands = [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\arial.ttf"]
    for c in cands:
        if Path(c).exists():
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                continue
    return ImageFont.load_default()


def frame_sharpness_score(img_path: Path) -> float:
    try:
        from PIL import Image, ImageFilter, ImageStat
        with Image.open(img_path) as im:
            gray = im.convert("L").resize((320, 180))
            mean_val = ImageStat.Stat(gray).mean[0]
            if mean_val < 18 or mean_val > 240:
                return 0.0
            edges = gray.filter(ImageFilter.FIND_EDGES)
            return ImageStat.Stat(edges).stddev[0]
    except Exception:
        return 0.0


def _item_code(item: dict) -> str:
    return str(item.get("code") or item.get("vid_code") or item.get("id"))


# ---------------------------------------------------------------------------
# 子命令 0：doctor（一键环境体检）
# ---------------------------------------------------------------------------

def _probe_cmd_version(cmd: list[str]) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()
        first = out[0].strip() if out else f"rc={r.returncode}"
        return (r.returncode == 0), first[:120]
    except Exception as e:
        return False, str(e)[:120]


def cmd_doctor(args: argparse.Namespace) -> int:
    import importlib.util

    ffmpeg_bin = find_bin(args.ffmpeg, "ffmpeg", DEFAULT_FFMPEG_FALLBACK)
    ffprobe_bin = find_ffprobe(ffmpeg_bin)
    ytdlp_bin = find_bin(args.yt_dlp, "yt-dlp", DEFAULT_YTDLP_FALLBACK)
    reach_bin = shutil.which("agent-reach") or ""

    yt_ok, yt_ver = _probe_cmd_version([ytdlp_bin, "--version"])
    ff_ok, ff_ver = _probe_cmd_version([ffmpeg_bin, "-version"])
    fp_ok, _ = _probe_cmd_version([ffprobe_bin, "-version"])
    ar_ok, ar_ver = (_probe_cmd_version([reach_bin, "channels"]) if reach_bin else (False, "not on PATH"))
    if ar_ok:
        ar_ver = "channels ready"

    ff_profiles = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox" / "Profiles"
    firefox_cookie_ok = ff_profiles.exists() and any(ff_profiles.glob("*/cookies.sqlite"))

    cur_mods = {m: bool(importlib.util.find_spec(m)) for m in ("PIL", "numpy", "faster_whisper", "torch")}
    asr_python = sys.executable if (cur_mods["faster_whisper"] and cur_mods["numpy"]) else ""
    asr_cuda: bool | str = "skipped (pass --check-cuda)"
    if asr_python:
        if args.check_cuda:
            try:
                import torch
                asr_cuda = bool(torch.cuda.is_available())
            except Exception as e:
                asr_cuda = f"error: {str(e)[:60]}"
    elif DEFAULT_ASR_PYTHON and Path(DEFAULT_ASR_PYTHON).exists():
        probe_code = (
            "import importlib.util as u; "
            "ok = all(u.find_spec(m) for m in ('faster_whisper','numpy','torch')); "
            "print('OK' if ok else 'MISS')"
        )
        if args.check_cuda:
            probe_code = (
                "import faster_whisper, numpy, torch; "
                "print('OK', torch.cuda.is_available())"
            )
        try:
            r = subprocess.run(
                [DEFAULT_ASR_PYTHON, "-c", probe_code],
                capture_output=True, text=True, timeout=45 if args.check_cuda else 10,
            )
            if r.returncode == 0 and "OK" in (r.stdout or ""):
                asr_python = DEFAULT_ASR_PYTHON
                if args.check_cuda:
                    asr_cuda = "True" in r.stdout
        except Exception as e:
            asr_cuda = f"timeout/err: {str(e)[:60]}"

    report = {
        "python": sys.executable,
        "python_modules": cur_mods,
        "yt_dlp": {"ok": yt_ok, "bin": ytdlp_bin, "version": yt_ver},
        "ffmpeg": {"ok": ff_ok, "bin": ffmpeg_bin, "version": ff_ver},
        "ffprobe": {"ok": fp_ok, "bin": ffprobe_bin},
        "agent_reach": {"ok": ar_ok, "bin": reach_bin, "version": ar_ver},
        "firefox_cookies": {"ok": firefox_cookie_ok, "profiles_dir": str(ff_profiles)},
        "asr_ready": {"ok": bool(asr_python), "python": asr_python or None, "cuda": asr_cuda},
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    all_core = yt_ok and ff_ok and fp_ok and cur_mods["PIL"]
    return 0 if all_core else 1


# ---------------------------------------------------------------------------
# 子命令 1：discover（礼貌检索候选视频 + 时长过滤 + 排序）
# ---------------------------------------------------------------------------

def _search_agent_reach(channel: str, query: str, limit: int) -> list[dict]:
    cmd = ["agent-reach", channel, "search", query, "--limit", str(limit)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=50)
    data = json.loads(r.stdout)
    if not data.get("ok"):
        print(f"[WARN] {channel} '{query}': {data.get('error')}", file=sys.stderr, flush=True)
        return []
    out: list[dict] = []
    for it in data.get("items") or []:
        url = str(it.get("url") or "")
        raw = it.get("raw") or {}
        if channel == "bilibili":
            vid = str(raw.get("bvid") or "")
            if not vid and "/BV" in url:
                vid = "BV" + url.split("/BV", 1)[1].split("/")[0].split("?")[0]
            if not vid:
                continue
            canon_url = f"https://www.bilibili.com/video/{vid}"
            views = parse_views_num(raw.get("play") or raw.get("view") or 0)
        else:
            vid = str(raw.get("id") or "")
            if not vid and "v=" in url:
                vid = url.split("v=", 1)[1].split("&")[0]
            if not vid:
                continue
            canon_url = f"https://www.youtube.com/watch?v={vid}"
            views = parse_views_num(raw.get("view_count") or raw.get("views") or 0)
        title = str(it.get("title") or "").replace('<em class="keyword">', "").replace("</em>", "")
        dur_raw = raw.get("duration") or ""
        out.append({
            "platform": channel,
            "id": vid,
            "url": canon_url,
            "title": title.strip(),
            "channel": str(it.get("author") or ""),
            "duration": dur_raw,
            "duration_sec": parse_duration_sec(dur_raw),
            "views": views,
            "query": query,
        })
    return out


def cmd_discover(args: argparse.Namespace) -> int:
    cfg = load_json(Path(args.queries))
    if not cfg:
        print(f"ERROR: 无法读取查询配置 {args.queries}", file=sys.stderr)
        return 1

    entries: list[tuple[str, str, str]] = []
    if isinstance(cfg, list):
        for row in cfg:
            entries.append((
                str(row.get("track", "T1")),
                str(row.get("platform", args.platform)),
                str(row["query"]),
            ))
    elif isinstance(cfg, dict) and isinstance(cfg.get("tracks"), dict):
        default_plat = str(cfg.get("platform", args.platform))
        for track, qlist in cfg["tracks"].items():
            for q in qlist:
                entries.append((str(track), default_plat, str(q)))
    else:
        print("ERROR: queries JSON 格式不受支持", file=sys.stderr)
        return 1

    skip_ids: set[str] = set()
    if args.skip_ids:
        loaded_skip = load_json(Path(args.skip_ids), [])
        if isinstance(loaded_skip, list):
            skip_ids = {str(x) for x in loaded_skip}
        elif isinstance(loaded_skip, dict):
            skip_ids = {str(k) for k in loaded_skip.keys()}
    if args.append_from:
        arc = Path(args.append_from)
        for sf in (arc / "_scratch" / "bili_status.json", arc / "_scratch" / "yt_status.json"):
            data = load_json(sf)
            if isinstance(data, list):
                for row in data:
                    if isinstance(row, dict) and row.get("id"):
                        skip_ids.add(str(row["id"]))
            elif isinstance(data, dict):
                for row in data.values():
                    if isinstance(row, dict) and row.get("id"):
                        skip_ids.add(str(row["id"]))
        if (arc / "subtitles").exists():
            id_re = re.compile(r"(BV[0-9A-Za-z]{10}|v=([0-9A-Za-z_-]{11}))")
            for p in (arc / "subtitles").glob("*.txt"):
                head = p.read_text(encoding="utf-8", errors="ignore")[:500]
                for m in id_re.finditer(head):
                    skip_ids.add(m.group(2) or m.group(1))

    seen: set[str] = set(skip_ids)
    results: dict[str, list[dict]] = {}
    filtered_cnt = 0

    for idx, (track, plat, q) in enumerate(entries):
        if idx > 0:
            time.sleep(args.sleep)
        try:
            hits = _search_agent_reach(plat, q, args.limit)
        except Exception as e:
            print(f"[ERR] {plat} '{q}': {e}", file=sys.stderr, flush=True)
            hits = []
        bucket = results.setdefault(track, [])
        added = 0
        for h in hits:
            if h["id"] in seen:
                continue
            dsec = h.get("duration_sec", 0)
            if dsec > 0:
                if args.min_duration > 0 and dsec < args.min_duration:
                    filtered_cnt += 1
                    continue
                if args.max_duration > 0 and dsec > args.max_duration:
                    filtered_cnt += 1
                    continue
            if args.min_views > 0 and h.get("views", 0) < args.min_views:
                filtered_cnt += 1
                continue
            seen.add(h["id"])
            bucket.append(h)
            added += 1
        print(f"[{idx+1}/{len(entries)}] {track} ({plat}) | {q} -> {added} new", flush=True)

    prefer_list = [c.strip().lower() for c in (args.prefer_channels or "").split(",") if c.strip()]
    for track, arr in results.items():
        for item in arr:
            ch_low = str(item.get("channel") or "").lower()
            item["preferred"] = bool(prefer_list and any(p in ch_low for p in prefer_list))
        if args.sort_by == "views":
            arr.sort(key=lambda x: (1 if x.get("preferred") else 0, x.get("views", 0)), reverse=True)
        elif prefer_list:
            arr.sort(key=lambda x: 1 if x.get("preferred") else 0, reverse=True)

    out_path = Path(args.out)
    save_json(out_path, results)
    print(
        f"DISCOVER_DONE saved={out_path} tracks={len(results)} "
        f"kept={sum(len(v) for v in results.values())} filtered_by_duration={filtered_cnt}"
    )
    return 0


# ---------------------------------------------------------------------------
# 通用图像拼板与音频截取
# ---------------------------------------------------------------------------

def _build_contact_sheet_pil(
    extracted: list[tuple[int, int, Path | None]],
    cols: int,
    rows: int,
    header_text: str,
    contact_out: Path,
    hero_out: Path,
    tile_w: int = 480,
) -> tuple[int, str]:
    from PIL import Image, ImageDraw
    valid = [(idx, ts, p) for idx, ts, p in extracted if p is not None]
    if not valid:
        return 0, ""

    tile_h = int(round(tile_w * 9 / 16))
    header_h = 44
    canvas = Image.new("RGB", (cols * tile_w, rows * tile_h + header_h), (18, 18, 22))
    draw = ImageDraw.Draw(canvas)
    font_hdr = load_pil_font(20, bold=False)
    font_tag = load_pil_font(16, bold=True)
    draw.text((12, 10), header_text[:95], fill=(240, 240, 245), font=font_hdr)

    for idx, ts, p in extracted:
        r_idx = (idx - 1) // cols
        c_idx = (idx - 1) % cols
        x0 = c_idx * tile_w
        y0 = header_h + r_idx * tile_h
        if p is not None:
            with Image.open(p) as im:
                im = im.convert("RGB")
                im.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
                ox = x0 + (tile_w - im.width) // 2
                oy = y0 + (tile_h - im.height) // 2
                canvas.paste(im, (ox, oy))
        tag = f"T{idx} {fmt_ts(ts)}"
        draw.rectangle([x0 + 6, y0 + 6, x0 + 114, y0 + 30], fill=(0, 0, 0))
        draw.text((x0 + 12, y0 + 8), tag, fill=(255, 230, 120), font=font_tag)

    contact_out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(contact_out, "JPEG", quality=86, optimize=True)

    n_target = len(extracted)
    mid_cands = [t for t in valid if 2 <= t[0] <= max(2, n_target - 1)] or valid
    best = max(mid_cands, key=lambda t: frame_sharpness_score(t[2]))
    with Image.open(best[2]) as him:
        him.convert("RGB").save(hero_out, "JPEG", quality=90, optimize=True)
    return len(valid), f"T{best[0]} ({fmt_ts(best[1])})"


def _extract_wav_segment(ffmpeg_bin: str, src: str, dur: float, wav_out: Path, max_dur: float = 600.0) -> bool:
    if wav_out.exists() and wav_out.stat().st_size > 10000:
        return True
    wav_out.parent.mkdir(parents=True, exist_ok=True)
    if dur <= max_dur or dur <= 0:
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-i", src,
                "-vn", "-ac", "1", "-ar", "16000", "-sample_fmt", "s16",
                "-t", str(int(max_dur)), str(wav_out),
            ],
            capture_output=True, timeout=75,
        )
    else:
        seg_len = int(max_dur // 3)
        with tempfile.TemporaryDirectory(prefix="aud_") as atd:
            p1, p2, p3 = os.path.join(atd, "p1.wav"), os.path.join(atd, "p2.wav"), os.path.join(atd, "p3.wav")
            mid_s = max(float(seg_len + 10), dur * 0.45)
            end_s = max(mid_s + seg_len + 10, dur - seg_len - 20)
            subprocess.run([ffmpeg_bin, "-y", "-ss", "0", "-t", str(seg_len), "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", p1], capture_output=True, timeout=45)
            subprocess.run([ffmpeg_bin, "-y", "-ss", f"{mid_s:.1f}", "-t", str(seg_len), "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", p2], capture_output=True, timeout=45)
            subprocess.run([ffmpeg_bin, "-y", "-ss", f"{end_s:.1f}", "-t", str(seg_len), "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", p3], capture_output=True, timeout=45)
            valid = [p for p in (p1, p2, p3) if os.path.exists(p) and os.path.getsize(p) > 4000]
            if valid:
                lst = os.path.join(atd, "list.txt")
                with open(lst, "w", encoding="utf-8") as f:
                    for vp in valid:
                        f.write(f"file '{vp.replace(chr(92), '/')}'\n")
                subprocess.run([ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", str(wav_out)], capture_output=True, timeout=45)
    return wav_out.exists() and wav_out.stat().st_size > 10000


# ---------------------------------------------------------------------------
# 子命令 2：fetch-bili（原生 CC 优先 + 轻量下载抽帧 + 无字幕提取 wav）
# ---------------------------------------------------------------------------

def _try_bili_cc(url: str) -> str:
    if not shutil.which("agent-reach"):
        return ""
    try:
        r = subprocess.run(
            ["agent-reach", "bilibili", "subtitle", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        j = json.loads(r.stdout)
        if j.get("ok") and j.get("items"):
            txt = str(j["items"][0].get("text") or "").strip()
            if len(txt) >= 300:
                return txt
    except Exception:
        pass
    return ""


def cmd_fetch_bili(args: argparse.Namespace) -> int:
    manifest = load_json(Path(args.manifest), [])
    archive = Path(args.archive_dir)
    scratch = Path(args.scratch_dir) if args.scratch_dir else archive / "_scratch"
    frames_dir = archive / "frames"
    subs_dir = archive / "subtitles"
    audio_dir = scratch / "audio_tmp"
    status_file = scratch / "bili_status.json"
    for d in (frames_dir, subs_dir, audio_dir):
        d.mkdir(parents=True, exist_ok=True)

    ffmpeg_bin = find_bin(args.ffmpeg, "ffmpeg", DEFAULT_FFMPEG_FALLBACK)
    ffprobe_bin = find_ffprobe(ffmpeg_bin)
    ytdlp_bin = find_bin(args.yt_dlp, "yt-dlp", DEFAULT_YTDLP_FALLBACK)

    def _one(item: dict) -> dict:
        code = _item_code(item)
        url = str(item["url"])
        contact_out = frames_dir / f"{code}_contact.jpg"
        hero_out = frames_dir / f"{code}_hero.jpg"
        wav_out = audio_dir / f"{code}.wav"
        sub_out = subs_dir / f"{code}.txt"
        rec: dict[str, Any] = {
            "code": code,
            "track": item.get("track", ""),
            "id": item.get("id", ""),
            "title": item.get("title", ""),
            "channel": item.get("channel", ""),
            "url": url,
            "duration": 0.0,
            "frames_ok": 0,
            "has_wav": wav_out.exists() and wav_out.stat().st_size > 10000,
            "has_sub": sub_out.exists() and sub_out.stat().st_size > 300,
            "sub_source": "cached" if (sub_out.exists() and sub_out.stat().st_size > 300) else "",
            "meta_desc": "",
        }
        if contact_out.exists() and contact_out.stat().st_size > 5000 and (rec["has_sub"] or rec["has_wav"] or args.skip_audio):
            rec["frames_ok"] = 9
            print(f"[CACHE] {code}", flush=True)
            return rec

        # 读取简介与尝试原生 CC 字幕
        if shutil.which("agent-reach"):
            try:
                r = subprocess.run(
                    ["agent-reach", "bilibili", "read", url],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
                )
                j = json.loads(r.stdout)
                if j.get("ok") and j.get("items"):
                    rec["meta_desc"] = str(j["items"][0].get("text") or "")[:600]
            except Exception:
                pass
            if not rec["has_sub"] and not args.no_cc:
                cc_txt = _try_bili_cc(url)
                if cc_txt:
                    hdr = (
                        f"# {code} | {rec['title']} ({rec['id']})\n"
                        f"Track: {rec['track']}\nURL: {url}\nChannel: {rec['channel']} | Source: bilibili_cc\n\n"
                        "--- TRANSCRIPT ---\n"
                    )
                    sub_out.write_text(hdr + cc_txt, encoding="utf-8")
                    rec["has_sub"] = True
                    rec["sub_source"] = "bilibili_cc"

        with tempfile.TemporaryDirectory(prefix=f"bili_{code}_") as td:
            out_tmpl = os.path.join(td, "media.%(ext)s")
            fmt_str = (
                "bestvideo[height<=480]/best[height<=720]/best"
                if (rec["has_sub"] or args.skip_audio)
                else "bestvideo[height<=480]+bestaudio/bestvideo[height<=720]+bestaudio/best[height<=720]/best"
            )
            cmd = [
                ytdlp_bin, "-f", fmt_str,
                "--merge-output-format", "mp4",
                "--no-playlist", "--no-warnings", "--playlist-items", "1",
                "-o", out_tmpl, url,
            ]
            if args.cookies_from_browser:
                cmd[1:1] = ["--cookies-from-browser", args.cookies_from_browser]
            try:
                subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout)
                files = sorted(
                    [p for p in Path(td).iterdir() if p.is_file() and p.stat().st_size > 10000],
                    key=lambda p: p.stat().st_size, reverse=True,
                )
                if not files:
                    rec["error"] = "no_downloaded_file"
                    return rec
                vid_file = str(files[0])
                aud_file = None
                for f in files[1:]:
                    if f.suffix.lower() in (".m4a", ".aac", ".opus", ".mp3", ".webm"):
                        aud_file = str(f)
                        break
                dur = get_duration(ffprobe_bin, vid_file)
                if dur <= 2:
                    dur = 180.0
                rec["duration"] = round(dur, 1)

                is_long = dur > 1200
                n_frames = 12 if is_long else 9
                cols = 4 if is_long else 3
                rows = 3
                fracs = [0.06 + i * (0.84 / (n_frames - 1)) for i in range(n_frames)]
                extracted: list[tuple[int, int, Path | None]] = []
                for idx, frac in enumerate(fracs, 1):
                    ts = max(1, int(dur * frac))
                    fp = Path(td) / f"f{idx:02d}.jpg"
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-ss", str(ts), "-i", vid_file, "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "3", str(fp)],
                        capture_output=True, timeout=25,
                    )
                    extracted.append((idx, ts, fp if (fp.exists() and fp.stat().st_size > 1500) else None))
                hdr = f"{code} | {rec['channel']} | {rec['title']} ({fmt_ts(dur)})"
                cnt, hero_tile = _build_contact_sheet_pil(extracted, cols, rows, hdr, contact_out, hero_out, tile_w=args.tile_width)
                rec["frames_ok"] = cnt
                rec["hero_tile"] = hero_tile

                if not args.skip_audio and not rec["has_sub"]:
                    rec["has_wav"] = _extract_wav_segment(ffmpeg_bin, aud_file or vid_file, dur, wav_out, max_dur=args.max_audio_sec)
            except Exception as e:
                rec["error"] = str(e)[:150]

        print(f"[BILI] {code} dur={rec['duration']}s frames={rec['frames_ok']} cc={rec['sub_source'] or 'NO'} wav={rec['has_wav']}", flush=True)
        return rec

    records: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(_one, it) for it in manifest]
        for f in concurrent.futures.as_completed(futs):
            records.append(f.result())

    records.sort(key=lambda r: r["code"])
    save_json(status_file, records)
    ok_f = sum(1 for r in records if r.get("frames_ok", 0) >= 6)
    ok_s = sum(1 for r in records if r.get("has_sub"))
    ok_w = sum(1 for r in records if r.get("has_wav"))
    print(f"FETCH_BILI_DONE total={len(records)} frames_ok={ok_f} cc_ok={ok_s} wav_for_asr={ok_w} status={status_file}")
    return 0


# ---------------------------------------------------------------------------
# 子命令 3：fetch-yt（单轨字幕+回退 + 后台双线程直 seek 抽帧 + 无字幕音频兜底）
# ---------------------------------------------------------------------------

def _parse_vtt_clean(vtt_path: Path) -> str:
    raw = vtt_path.read_text(encoding="utf-8", errors="ignore")
    ts_re = re.compile(r"^(\d{2}:)?(\d{2}:\d{2})\.\d{3}\s+-->\s+")
    tag_re = re.compile(r"<[^>]+>")
    blocks: list[str] = []
    cur_ts = ""
    last_kept = ""
    last_ts_printed = -999

    def _to_sec(s: str) -> int:
        parts = [int(p) for p in s.split(":")]
        return parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]

    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or s.isdigit():
            continue
        m = ts_re.match(s)
        if m:
            cur_ts = f"{m.group(1) or ''}{m.group(2)}"
            if cur_ts.startswith("00:") and len(cur_ts) == 8:
                cur_ts = cur_ts[3:]
            continue
        clean = re.sub(r"\s+", " ", html.unescape(tag_re.sub("", s))).strip()
        if not clean or clean == last_kept:
            continue
        if last_kept and (clean in last_kept or last_kept in clean):
            if len(clean) > len(last_kept) and blocks:
                pm = re.match(r"^(\[\d+:\d+(?::\d+)?\]\s*)", blocks[-1])
                blocks[-1] = f"{pm.group(1) if pm else ''}{clean}"
                last_kept = clean
            continue
        sec = _to_sec(cur_ts) if cur_ts else 0
        if cur_ts and (sec - last_ts_printed >= 18 or not blocks):
            blocks.append(f"[{cur_ts}] {clean}")
            last_ts_printed = sec
        else:
            blocks.append(clean)
        last_kept = clean
    return "\n".join(blocks)


def _choose_best_vtt(vtt_dir: Path, video_id: str) -> Path | None:
    cands = list(vtt_dir.glob(f"{video_id}*.vtt"))
    if not cands:
        return None

    def _score(p: Path) -> tuple[int, int]:
        name = p.name.lower()
        txt = p.read_text(encoding="utf-8", errors="ignore")
        rolling = ("<c>" in txt) or (re.search(r"<\d{2}:\d{2}:\d{2}\.\d{3}>", txt) is not None)
        manual_bonus = 100 if not rolling else 0
        lang_bonus = 20 if any(k in name for k in (".en.", ".en-us.", ".en-gb.", ".zh.")) else 10
        return (manual_bonus + lang_bonus, p.stat().st_size)

    cands.sort(key=_score, reverse=True)
    return cands[0]


def make_deep_link(url: str, sec: int) -> str:
    if not url or sec <= 0:
        return url
    sep = "&" if "?" in url else "?"
    if "youtube.com" in url or "youtu.be" in url:
        return f"{url}{sep}t={sec}s"
    if "bilibili.com" in url:
        return f"{url}{sep}t={sec}"
    return url


def _choose_sample_timestamps(duration: int, chapters: list[dict] | None) -> tuple[list[int], int, int, str]:
    """优先按官方 Chapters 采样（对齐知识点），无章节时退回 6%-90% 等距采样。"""
    is_long = duration > 1200
    n_frames = 12 if is_long else 9
    cols = 4 if is_long else 3
    rows = 3

    valid_ch = [
        c for c in (chapters or [])
        if isinstance(c, dict) and c.get("start_time") is not None
    ]
    if len(valid_ch) >= 3:
        # 均匀挑选 n_frames 个章节，取每个章节的 35% 处（避开章节标题过渡黑屏）
        if len(valid_ch) >= n_frames:
            idxs = [int(round(i * (len(valid_ch) - 1) / (n_frames - 1))) for i in range(n_frames)]
            picked = [valid_ch[k] for k in idxs]
        else:
            picked = valid_ch
        ts_list: list[int] = []
        for idx, ch in enumerate(picked):
            st = float(ch.get("start_time") or 0)
            et = float(ch.get("end_time") or (valid_ch[idx + 1]["start_time"] if idx + 1 < len(valid_ch) else duration))
            t = int(st + max(2.0, (et - st) * 0.35))
            ts_list.append(max(2, min(max(2, duration - 2), t)))
        # 如果章节数少于 n_frames，用等距点补满格子
        if len(ts_list) < n_frames:
            fracs = [0.06 + j * (0.84 / (n_frames - 1)) for j in range(n_frames)]
            for f in fracs:
                cand = max(2, int(duration * f))
                if all(abs(cand - x) > max(8, duration // 25) for x in ts_list):
                    ts_list.append(cand)
                if len(ts_list) >= n_frames:
                    break
            ts_list = sorted(ts_list)[:n_frames]
        return ts_list, cols, rows, f"chapters({len(valid_ch)})"

    fracs = [0.06 + j * (0.84 / (n_frames - 1)) for j in range(n_frames)]
    return [max(2, int(duration * f)) for f in fracs], cols, rows, "uniform"


def _extract_yt_contact_sheet(
    ffmpeg_bin: str,
    item: dict,
    duration: int,
    stream_url: str,
    contact_out: Path,
    hero_out: Path,
    tile_w: int,
    chapters: list[dict] | None = None,
) -> dict:
    code = _item_code(item)
    if not stream_url or duration <= 0:
        return {"frames_ok": 0, "frame_err": "missing_stream_url"}
    ts_list, cols, rows, sample_mode = _choose_sample_timestamps(duration, chapters)
    with tempfile.TemporaryDirectory(prefix=f"ytf_{code}_") as td:
        extracted: list[tuple[int, int, Path | None]] = []
        for idx, ts in enumerate(ts_list, 1):
            fp = Path(td) / f"t{idx:02d}.jpg"
            try:
                r = subprocess.run(
                    [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-ss", str(ts), "-i", stream_url, "-frames:v", "1", "-q:v", "3", str(fp)],
                    capture_output=True, timeout=25,
                )
                extracted.append((idx, ts, fp if (r.returncode == 0 and fp.exists() and fp.stat().st_size > 2000) else None))
            except Exception:
                extracted.append((idx, ts, None))
        hdr_txt = f"{code} | {item.get('channel', '')} | {item.get('title', '')} ({fmt_ts(duration)})"
        frames_ok, hero_tile = _build_contact_sheet_pil(extracted, cols, rows, hdr_txt, contact_out, hero_out, tile_w=tile_w)
    return {"frames_ok": frames_ok, "n_target": len(ts_list), "sample_mode": sample_mode, "hero_tile": hero_tile}


def _download_yt_fallback_wav(
    ytdlp_bin: str,
    ffmpeg_bin: str,
    url: str,
    dur: float,
    wav_out: Path,
    cookies: str,
    max_audio_sec: float,
) -> bool:
    if wav_out.exists() and wav_out.stat().st_size > 10000:
        return True
    with tempfile.TemporaryDirectory(prefix="ytaud_") as td:
        cmd = [
            ytdlp_bin, "-f", "bestaudio/worst",
            "--no-playlist", "--no-warnings",
            "-o", os.path.join(td, "a.%(ext)s"), url,
        ]
        if cookies:
            cmd[1:1] = ["--cookies-from-browser", cookies, "--remote-components", "ejs:github"]
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            files = [p for p in Path(td).iterdir() if p.is_file() and p.stat().st_size > 5000]
            if not files:
                return False
            return _extract_wav_segment(ffmpeg_bin, str(files[0]), dur, wav_out, max_dur=max_audio_sec)
        except Exception:
            return False


def cmd_fetch_yt(args: argparse.Namespace) -> int:
    manifest = load_json(Path(args.manifest), [])
    archive = Path(args.archive_dir)
    scratch = Path(args.scratch_dir) if args.scratch_dir else archive / "_scratch"
    frames_dir = archive / "frames"
    subs_dir = archive / "subtitles"
    vtt_dir = scratch / "yt_vtt"
    audio_dir = scratch / "audio_tmp"
    status_file = scratch / "yt_status.json"
    for d in (frames_dir, subs_dir, vtt_dir, audio_dir):
        d.mkdir(parents=True, exist_ok=True)

    ffmpeg_bin = find_bin(args.ffmpeg, "ffmpeg", DEFAULT_FFMPEG_FALLBACK)
    ytdlp_bin = find_bin(args.yt_dlp, "yt-dlp", DEFAULT_YTDLP_FALLBACK)

    status: dict[str, dict] = load_json(status_file, {}) or {}
    consec_blocks = 0
    ffmpeg_futures: dict[str, concurrent.futures.Future] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.ffmpeg_workers) as pool:
        for i, item in enumerate(manifest, 1):
            code = _item_code(item)
            vid = str(item.get("id") or "")
            url = str(item["url"])
            contact_out = frames_dir / f"{code}_contact.jpg"
            hero_out = frames_dir / f"{code}_hero.jpg"
            sub_out = subs_dir / f"{code}.txt"
            wav_out = audio_dir / f"{code}.wav"

            if (
                code in status
                and status[code].get("frames_ok", 0) >= 6
                and contact_out.exists()
                and ((sub_out.exists() and sub_out.stat().st_size > 300) or wav_out.exists())
            ):
                print(f"[{i:02d}/{len(manifest)}] {code} SKIP (cached)", flush=True)
                continue

            print(f"[{i:02d}/{len(manifest)}] {code} ({vid}) fetching meta+sub+url...", flush=True)
            cmd = [
                ytdlp_bin,
                "--no-simulate", "--skip-download", "--ignore-errors",
                "--sleep-requests", "1.5", "--sleep-subtitles", "2",
                "--write-sub", "--write-auto-sub",
                "--sub-lang", args.sub_lang,
                "--sub-format", "vtt",
                "-f", "136/135/bestvideo[height<=720][ext=mp4]/18/best[height<=720]",
                "--print", "DUR:%(duration)s",
                "--print", "FMT:%(format_id)s|%(height)s|%(ext)s",
                "--print", "CHAPTERS:%(chapters)j",
                "--print", "URL:%(url)s",
                "-o", str(vtt_dir / "%(id)s.%(ext)s"),
                url,
            ]
            if args.cookies_from_browser:
                cmd[1:1] = ["--cookies-from-browser", args.cookies_from_browser, "--remote-components", "ejs:github"]

            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            bot_block = any(k in combined for k in ("Sign in to confirm you're not a bot", "HTTP Error 429", "Too Many Requests"))

            if bot_block:
                consec_blocks += 1
                status[code] = {"code": code, "id": vid, "bot_block": True, "err_tail": "\n".join(combined.splitlines()[-6:])}
                save_json(status_file, status)
                print(f"  !! RATE/BOT BLOCK ({consec_blocks}/2) on {code}", flush=True)
                if consec_blocks >= 2:
                    print("ABORTING: 连续 2 次触发限流/验证，已保存进度。", flush=True)
                    break
                time.sleep(10)
                continue
            consec_blocks = 0

            dur = parse_duration_sec(item.get("duration") or 0)
            fmt_info = ""
            stream_url = ""
            chapters: list[dict] = []
            for line in (proc.stdout or "").splitlines():
                s = line.strip()
                if s.startswith("DUR:"):
                    try:
                        dur = int(float(s[4:]))
                    except Exception:
                        pass
                elif s.startswith("FMT:"):
                    fmt_info = s[4:]
                elif s.startswith("CHAPTERS:"):
                    raw_ch = s[9:].strip()
                    if raw_ch and raw_ch not in ("NA", "null", "None"):
                        try:
                            parsed = json.loads(raw_ch)
                            if isinstance(parsed, list):
                                chapters = parsed
                        except Exception:
                            pass
                elif s.startswith("URL:http"):
                    stream_url = s[4:]

            # 单轨回退（en-US / en-GB / en-orig，不碰 tlang 翻译轨）
            best_vtt = _choose_best_vtt(vtt_dir, vid)
            if best_vtt is None and args.fallback_langs:
                time.sleep(2.0)
                cmd_fb = [
                    ytdlp_bin, "--no-simulate", "--skip-download", "--ignore-errors",
                    "--sleep-requests", "1.5", "--sleep-subtitles", "2",
                    "--write-sub", "--write-auto-sub",
                    "--sub-lang", args.fallback_langs,
                    "--sub-format", "vtt",
                    "-o", str(vtt_dir / "%(id)s.%(ext)s"),
                    url,
                ]
                if args.cookies_from_browser:
                    cmd_fb[1:1] = ["--cookies-from-browser", args.cookies_from_browser, "--remote-components", "ejs:github"]
                p2 = subprocess.run(cmd_fb, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                c2 = (p2.stdout or "") + "\n" + (p2.stderr or "")
                if any(k in c2 for k in ("HTTP Error 429", "Too Many Requests", "Sign in to confirm you're not a bot")):
                    consec_blocks += 1
                best_vtt = _choose_best_vtt(vtt_dir, vid)

            sub_chars = 0
            sub_source = ""
            if best_vtt:
                clean = _parse_vtt_clean(best_vtt)
                ch_block = ""
                if chapters:
                    ch_lines = ["## Chapters"]
                    for ch in chapters[:40]:
                        st = int(float(ch.get("start_time") or 0))
                        ct = str(ch.get("title") or "").strip()
                        ch_lines.append(f"- [{fmt_ts(st)}] {ct} ({make_deep_link(url, st)})")
                    ch_block = "\n".join(ch_lines) + "\n\n"
                hdr = (
                    f"# {code} | {item.get('title', '')}\n"
                    f"# Channel: {item.get('channel', '')} | URL: {url} | Duration: {fmt_ts(dur)} ({dur}s)\n"
                    f"# Subtitle source: {best_vtt.name}\n\n"
                    f"{ch_block}"
                )
                sub_out.write_text(hdr + clean, encoding="utf-8")
                sub_chars = len(clean)
                sub_source = best_vtt.name

            # 无字幕音频兜底，供 asr 子命令统一转写
            has_wav = False
            if sub_chars < 200 and not args.no_fallback_audio:
                print(f"  -> no usable VTT ({sub_chars}ch), downloading fallback audio for ASR...", flush=True)
                has_wav = _download_yt_fallback_wav(
                    ytdlp_bin, ffmpeg_bin, url, float(dur), wav_out,
                    args.cookies_from_browser, args.max_audio_sec,
                )

            status[code] = {
                "code": code,
                "id": vid,
                "title": item.get("title", ""),
                "duration": dur,
                "fmt": fmt_info,
                "sub_chars": sub_chars,
                "sub_source": sub_source,
                "has_wav": has_wav,
                "frames_ok": 0,
            }

            if stream_url and dur > 0:
                ffmpeg_futures[code] = pool.submit(
                    _extract_yt_contact_sheet, ffmpeg_bin, item, dur, stream_url, contact_out, hero_out, args.tile_width, chapters
                )
            else:
                status[code]["frame_err"] = "no_stream_url"

            # 回收已完成的后台抽帧任务
            for k in [k for k, f in ffmpeg_futures.items() if f.done()]:
                res = ffmpeg_futures.pop(k).result()
                status[k].update(res)
                print(f"  [FFMPEG DONE] {k}: frames={res.get('frames_ok', 0)} hero={res.get('hero_tile', '-')}", flush=True)

            save_json(status_file, status)
            print(f"  -> dur={fmt_ts(dur)} sub={sub_chars}ch ({sub_source or 'NONE'}) wav={has_wav}", flush=True)

            if i < len(manifest):
                time.sleep(random.uniform(args.sleep_min, args.sleep_max))

        for k, fut in ffmpeg_futures.items():
            res = fut.result()
            status[k].update(res)
            print(f"  [FFMPEG DONE] {k}: frames={res.get('frames_ok', 0)} hero={res.get('hero_tile', '-')}", flush=True)

    save_json(status_file, status)
    ok_s = sum(1 for v in status.values() if v.get("sub_chars", 0) > 200)
    ok_w = sum(1 for v in status.values() if v.get("has_wav"))
    ok_f = sum(1 for v in status.values() if v.get("frames_ok", 0) >= 6)
    print(f"FETCH_YT_DONE total={len(status)} subs_ok={ok_s} wav_for_asr={ok_w} frames_ok={ok_f} status={status_file}")
    return 0


# ---------------------------------------------------------------------------
# 子命令 3.5：fetch-web（网页长文/技术博客/Postmortem，defuddle 优先 -> agent-reach 兜底）
# ---------------------------------------------------------------------------

def _fetch_single_web_md(url: str) -> tuple[str, str]:
    """返回 (markdown_body, backend_name)。"""
    defuddle_bin = shutil.which("defuddle")
    if defuddle_bin:
        try:
            r = subprocess.run(
                [defuddle_bin, "parse", url, "--md"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
            if r.returncode == 0 and len((r.stdout or "").strip()) >= 200:
                return r.stdout.strip(), "defuddle"
        except Exception:
            pass

    if shutil.which("agent-reach"):
        try:
            r = subprocess.run(
                ["agent-reach", "web", "read", url],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
            j = json.loads(r.stdout)
            if j.get("ok") and j.get("items"):
                txt = str(j["items"][0].get("text") or "").strip()
                if len(txt) >= 150:
                    return txt, "agent-reach:web"
        except Exception:
            pass
    return "", ""


def cmd_fetch_web(args: argparse.Namespace) -> int:
    manifest = load_json(Path(args.manifest), [])
    archive = Path(args.archive_dir)
    web_dir = archive / "web_sources"
    web_dir.mkdir(parents=True, exist_ok=True)

    ok_cnt = 0
    for idx, it in enumerate(manifest, 1):
        code = str(it.get("code") or f"W{idx:02d}")
        url = str(it["url"])
        out_md = web_dir / f"{code}.md"
        if out_md.exists() and out_md.stat().st_size > 300 and not args.overwrite:
            ok_cnt += 1
            print(f"[CACHE] {code}", flush=True)
            continue
        body, backend = _fetch_single_web_md(url)
        if not body:
            print(f"[WEB FAIL] {code} {url} (可安装 defuddle: npm install -g defuddle)", file=sys.stderr, flush=True)
            continue
        if len(body) > args.max_chars:
            body = body[:args.max_chars] + "\n\n...[TRIMMED]...\n"
        hdr = (
            f"# {code} | {it.get('title', '')}\n"
            f"Track: {it.get('track', '')}\n"
            f"URL: {url}\n"
            f"Backend: {backend}\n\n"
            "---\n\n"
        )
        out_md.write_text(hdr + body, encoding="utf-8")
        ok_cnt += 1
        print(f"[WEB {idx}/{len(manifest)}] {code} via {backend} chars={len(body)}", flush=True)
        if idx < len(manifest):
            time.sleep(args.sleep)

    print(f"FETCH_WEB_DONE ok={ok_cnt}/{len(manifest)} web_dir={web_dir}")
    return 0


# ---------------------------------------------------------------------------
# 子命令 4：grab-frames（精准时间戳高清补抽，游戏 UI/节点图/Shader 刚需）
# ---------------------------------------------------------------------------

def cmd_grab_frames(args: argparse.Namespace) -> int:
    ffmpeg_bin = find_bin(args.ffmpeg, "ffmpeg", DEFAULT_FFMPEG_FALLBACK)
    ytdlp_bin = find_bin(args.yt_dlp, "yt-dlp", DEFAULT_YTDLP_FALLBACK)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ts_list = [parse_duration_sec(t.strip()) for t in args.timestamps.split(",") if t.strip()]
    if not ts_list:
        print("ERROR: --timestamps 为空或无法解析（示例：04:12,08:45,1:02:10）", file=sys.stderr)
        return 1

    media_src = args.video or ""
    if not media_src:
        if not args.url:
            print("ERROR: 必须提供 --url 或 --video", file=sys.stderr)
            return 1
        fmt = f"bestvideo[height<={args.height}][ext=mp4]/best[height<={args.height}]/best"
        cmd = [ytdlp_bin, "--no-warnings", "--no-playlist", "-f", fmt, "-g", args.url]
        if args.cookies_from_browser:
            cmd[1:1] = ["--cookies-from-browser", args.cookies_from_browser, "--remote-components", "ejs:github"]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("http")]
        if not lines:
            print(f"ERROR: 无法解析视频流地址: {(r.stderr or '')[:200]}", file=sys.stderr)
            return 1
        media_src = lines[0]

    saved: list[str] = []
    for idx, ts in enumerate(ts_list, 1):
        label = fmt_ts(ts).replace(":", "m") + "s" if ts < 3600 else fmt_ts(ts).replace(":", "_")
        out_jpg = out_dir / f"{args.prefix}_{idx:02d}_{label}.jpg"
        r = subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", str(ts), "-i", media_src,
                "-frames:v", "1", "-q:v", "2", str(out_jpg),
            ],
            capture_output=True, timeout=30,
        )
        if r.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 2000:
            saved.append(str(out_jpg))
            print(f"[GRAB] {out_jpg.name} ({round(out_jpg.stat().st_size/1024, 1)} KB)", flush=True)
        else:
            print(f"[GRAB FAIL] ts={fmt_ts(ts)}", file=sys.stderr, flush=True)

    print(f"GRAB_FRAMES_DONE ok={len(saved)}/{len(ts_list)} out_dir={out_dir}")
    return 0 if saved else 1


# ---------------------------------------------------------------------------
# 子命令 5：asr（faster_whisper + numpy 直读 wav，支持项目术语表）
# ---------------------------------------------------------------------------

def _read_wav_f32(wav_path: Path):
    import numpy as np
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def cmd_asr(args: argparse.Namespace) -> int:
    try:
        from faster_whisper import WhisperModel
        import torch
    except ImportError as e:
        hint_py = DEFAULT_ASR_PYTHON or "python3"
        print(
            f"ERROR: 当前 Python ({sys.executable}) 缺少依赖: {e}\n"
            f"请改用含 faster_whisper+torch 的解释器（或设置环境变量 KB_STUDY_ASR_PYTHON），例如：\n"
            f'  "{hint_py}" -X utf8 "{Path(__file__).resolve()}" asr ...',
            file=sys.stderr,
        )
        return 1

    manifest = load_json(Path(args.manifest), [])
    archive = Path(args.archive_dir)
    scratch = Path(args.scratch_dir) if args.scratch_dir else archive / "_scratch"
    subs_dir = archive / "subtitles"
    audio_dir = scratch / "audio_tmp"
    subs_dir.mkdir(parents=True, exist_ok=True)

    initial_prompt = (args.initial_prompt or "").strip()
    if args.terms_file:
        tf = Path(args.terms_file)
        if tf.exists():
            terms = [ln.strip() for ln in tf.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")]
            extra = ", ".join(terms)
            initial_prompt = f"{initial_prompt}, {extra}".strip(", ")

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    ctype = "float16" if device == "cuda" else "int8"
    print(f"Loading faster_whisper '{args.model}' on {device} ({ctype})... prompt_chars={len(initial_prompt)}", flush=True)
    model = WhisperModel(args.model, device=device, compute_type=ctype)

    ok = 0
    for idx, it in enumerate(manifest, 1):
        code = _item_code(it)
        sub_out = subs_dir / f"{code}.txt"
        wav = audio_dir / f"{code}.wav"
        if sub_out.exists() and sub_out.stat().st_size > 400 and not args.overwrite:
            ok += 1
            continue
        if not wav.exists():
            continue
        try:
            audio_np = _read_wav_f32(wav)
            kwargs: dict[str, Any] = {"beam_size": 1, "vad_filter": True}
            if initial_prompt:
                kwargs["initial_prompt"] = initial_prompt
            segments, info = model.transcribe(audio_np, **kwargs)
            lines = [f"[{int(s.start//60):02d}:{int(s.start%60):02d}] {s.text.strip()}" for s in segments if s.text.strip()]
            body = "\n".join(lines)
            if len(body) > args.max_chars:
                half = args.max_chars // 2
                body = body[:half] + "\n...[TRIMMED]...\n" + body[-half:]
            header = (
                f"# {code} | {it.get('title', '')} ({it.get('id', '')})\n"
                f"Track: {it.get('track', '')}\n"
                f"URL: {it.get('url', '')}\n"
                f"Channel: {it.get('channel', '')} | Lang: {info.language} | Source: faster_whisper_{args.model}\n\n"
                "--- TRANSCRIPT ---\n"
            )
            sub_out.write_text(header + body, encoding="utf-8")
            ok += 1
            print(f"[ASR {idx}/{len(manifest)}] {code} lang={info.language} chars={len(body)}", flush=True)
        except Exception as e:
            print(f"[ASR ERR] {code}: {e}", file=sys.stderr, flush=True)
        finally:
            if not args.keep_wav:
                wav.unlink(missing_ok=True)

    print(f"ASR_DONE ok={ok}/{len(manifest)} subs_dir={subs_dir}")
    return 0


# ---------------------------------------------------------------------------
# 子命令 6：index（完整性校验 + 可选生成 README_INDEX.md 骨架）
# ---------------------------------------------------------------------------

def cmd_index(args: argparse.Namespace) -> int:
    archive = Path(args.archive_dir)
    frames_dir = archive / "frames"
    subs_dir = archive / "subtitles"
    web_dir = archive / "web_sources"
    contacts = sorted(frames_dir.glob("*_contact.jpg")) if frames_dir.exists() else []
    heroes = sorted(frames_dir.glob("*_hero.jpg")) if frames_dir.exists() else []
    subs = sorted(subs_dir.glob("*.txt")) if subs_dir.exists() else []
    webs = sorted(web_dir.glob("*.md")) if web_dir.exists() else []
    vols = sorted(archive.glob("vol*.md"))

    c_ids = {p.name.replace("_contact.jpg", "") for p in contacts}
    h_ids = {p.name.replace("_hero.jpg", "") for p in heroes}
    s_ids = {p.stem for p in subs}
    w_ids = {p.stem for p in webs}
    all_ids = sorted(c_ids | h_ids | s_ids)

    report = {
        "archive_dir": str(archive),
        "total_unique_videos": len(all_ids),
        "contacts": len(c_ids),
        "heroes": len(h_ids),
        "subtitles": len(s_ids),
        "web_sources": len(w_ids),
        "volumes": [v.name for v in vols],
        "missing_contact": [x for x in all_ids if x not in c_ids],
        "missing_subtitle": [x for x in all_ids if x not in s_ids],
    }
    if args.out:
        save_json(Path(args.out), report)

    if args.write_readme:
        title = args.title or archive.name
        lines = [
            f"# {title} · 双源视频拉片总档案索引",
            "",
            f"> **归档统计**：共 **{len(all_ids)}** 部（接触表 `{len(c_ids)}` / 代表帧 `{len(h_ids)}` / 逐字稿 `{len(s_ids)}`），按需点读，**不常驻主上下文**。",
            "",
            "## 卷宗导航",
            "",
            "| 卷宗文件 | 说明 |",
            "| :--- | :--- |",
        ]
        if vols:
            for v in vols:
                first_h = ""
                for ln in v.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if ln.startswith("# "):
                        first_h = ln[2:].strip()
                        break
                lines.append(f"| [{v.name}](./{v.name}) | {first_h or '-'} |")
        else:
            lines.append("| *(待分卷拉片写入 `vol01_*.md`)* | — |")
        lines.extend([
            "",
            "## 缺漏核对",
            f"- 缺接触表：{', '.join(report['missing_contact']) or '无'}",
            f"- 缺逐字稿：{', '.join(report['missing_subtitle']) or '无'}",
            "",
        ])
        readme_path = archive / "README_INDEX.md"
        readme_path.write_text("\n".join(lines), encoding="utf-8")
        report["readme_written"] = str(readme_path)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 子命令 7：search（跨 vol*.md 与 subtitles/*.txt 轻量反查 + 时间戳深链）
# ---------------------------------------------------------------------------

def _load_aesthetics_preset() -> tuple[list[Path], Path | None]:
    """从环境变量读取共享美学母库路径，避免在源码中硬编码本机路径。"""
    raw_files = os.environ.get("KB_STUDY_AESTHETICS_FILES", "").strip()
    files = [Path(p.strip()) for p in raw_files.split(os.pathsep) if p.strip()] if raw_files else []
    raw_dir = os.environ.get("KB_STUDY_AESTHETICS_DIR", "").strip()
    archive_dir = Path(raw_dir) if raw_dir else None
    return files, archive_dir


def cmd_search(args: argparse.Namespace) -> int:
    if not args.archive_dir and not args.preset:
        print("ERROR: 必须至少指定 --archive-dir 或 --preset", file=sys.stderr)
        return 1

    terms = [t.strip().lower() for t in re.split(r"\s+", args.query.strip()) if t.strip()]
    if not terms:
        print("ERROR: --query 不能为空", file=sys.stderr)
        return 1

    targets: list[tuple[str, Path]] = []
    if args.preset == "aesthetics":
        core_files, aesthetics_archive_dir = _load_aesthetics_preset()
        if not core_files and not aesthetics_archive_dir:
            print(
                "ERROR: 使用 --preset aesthetics 前请设置环境变量 "
                "KB_STUDY_AESTHETICS_FILES（以路径分隔符分隔）和/或 KB_STUDY_AESTHETICS_DIR。",
                file=sys.stderr,
            )
            return 1
        # 共享通用美学层：仅扫描显式配置的母库路径，不混入项目私有技术层
        if args.scope in ("all", "core"):
            for p in core_files:
                if p.exists():
                    targets.append(("core", p))
        if args.scope in ("all", "vols") and aesthetics_archive_dir and aesthetics_archive_dir.exists():
            for p in sorted(aesthetics_archive_dir.glob("vol*.md")):
                targets.append(("vol", p))
        if args.scope in ("all", "subs") and aesthetics_archive_dir and (aesthetics_archive_dir / "subtitles").exists():
            for p in sorted((aesthetics_archive_dir / "subtitles").glob("*.txt")):
                targets.append(("sub", p))
    else:
        archive = Path(args.archive_dir)
        if not archive.exists():
            print(f"ERROR: 目录不存在 {archive}", file=sys.stderr)
            return 1

        # 同时兼容单个 archive 目录与整个项目 docs/knowledge/ 根目录
        is_single_archive = any(archive.glob("vol*.md")) or (archive / "subtitles").exists() or (archive / "web_sources").exists()
        if is_single_archive:
            if args.scope in ("all", "vols"):
                for p in sorted(archive.glob("vol*.md")):
                    targets.append(("vol", p))
            if args.scope in ("all", "subs") and (archive / "subtitles").exists():
                for p in sorted((archive / "subtitles").glob("*.txt")):
                    targets.append(("sub", p))
            if args.scope in ("all", "web") and (archive / "web_sources").exists():
                for p in sorted((archive / "web_sources").glob("*.md")):
                    targets.append(("web", p))
        else:
            if args.scope in ("all", "concepts"):
                for p in sorted(archive.glob("*.md")):
                    targets.append(("kb", p))
                if (archive / "concepts").exists():
                    for p in sorted((archive / "concepts").rglob("*.md")):
                        targets.append(("concept", p))
                if (archive / "decisions").exists():
                    for p in sorted((archive / "decisions").rglob("*.md")):
                        targets.append(("decision", p))
            archives_root = archive / "archives" if (archive / "archives").exists() else archive
            if args.scope in ("all", "vols"):
                for p in sorted(archives_root.rglob("vol*.md")):
                    targets.append(("vol", p))
            if args.scope in ("all", "subs"):
                for p in sorted(archives_root.rglob("subtitles/*.txt")):
                    targets.append(("sub", p))
            if args.scope in ("all", "web"):
                for p in sorted(archives_root.rglob("web_sources/*.md")):
                    targets.append(("web", p))

    ts_re = re.compile(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]")
    url_re = re.compile(r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'*+,;=%-]+")
    hits: list[dict] = []

    for kind, path in targets:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        head_url = ""
        for hln in lines[:8]:
            m = url_re.search(hln)
            if m:
                head_url = m.group(0)
                break
        last_ts = ""
        cur_section = ""
        for idx, ln in enumerate(lines, 1):
            if kind == "vol" and ln.startswith("## "):
                cur_section = ln[3:].strip()
                head_url = ""
                for peek in lines[idx - 1: idx + 3]:
                    m = url_re.search(peek)
                    if m:
                        head_url = m.group(0)
                        break
            elif kind == "vol" and "原视频" in ln:
                m = url_re.search(ln)
                if m:
                    head_url = m.group(0)
            tm = ts_re.search(ln)
            if tm:
                last_ts = tm.group(1)

            low = ln.lower()
            matched = all(t in low for t in terms) if args.mode == "and" else any(t in low for t in terms)
            if not matched:
                continue

            sec = parse_duration_sec(last_ts) if last_ts else 0
            deep = make_deep_link(head_url, sec) if head_url else ""
            hits.append({
                "kind": kind,
                "file": path.name,
                "line": idx,
                "section": cur_section if kind == "vol" else path.stem,
                "timestamp": last_ts or None,
                "deep_link": deep or None,
                "snippet": ln.strip()[:220],
            })
            if len(hits) >= args.limit:
                break
        if len(hits) >= args.limit:
            break

    out = {"query": args.query, "preset": args.preset or None, "mode": args.mode, "scope": args.scope, "total_hits": len(hits), "hits": hits}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="YouTube / B站 视频教程抓取、抽帧拼板、高清补抽与转写通用流水线")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="一键检查本机环境与依赖")
    p_doc.add_argument("--ffmpeg", default="")
    p_doc.add_argument("--yt-dlp", default="")
    p_doc.add_argument("--check-cuda", action="store_true", help="真正加载 torch 探测 CUDA（首次较慢）")
    p_doc.set_defaults(func=cmd_doctor)

    p_d = sub.add_parser("discover", help="礼貌检索候选视频（支持时长过滤与排序）")
    p_d.add_argument("--queries", required=True, help="查询配置 JSON 路径")
    p_d.add_argument("--out", required=True, help="输出 candidates JSON 路径")
    p_d.add_argument("--platform", default="bilibili", choices=["bilibili", "youtube"])
    p_d.add_argument("--limit", type=int, default=10, help="每条 query 返回条数上限")
    p_d.add_argument("--sleep", type=float, default=10.0, help="两次搜索间隔秒数")
    p_d.add_argument("--min-duration", type=int, default=0, help="过滤低于该秒数的短视频（如 180）")
    p_d.add_argument("--max-duration", type=int, default=0, help="过滤高于该秒数的超长直播（如 3600）")
    p_d.add_argument("--min-views", type=int, default=0, help="过滤低于该播放量的冷门视频")
    p_d.add_argument("--prefer-channels", default="", help="逗号分隔优选频道白名单（命中优先置顶）")
    p_d.add_argument("--sort-by", default="views", choices=["views", "default"], help="每轨排序方式")
    p_d.add_argument("--skip-ids", help="需要跳过的已有视频 ID 列表 JSON")
    p_d.add_argument("--append-from", default="", help="已有 archive 目录，自动抽取历史视频 ID 跳过重复")
    p_d.set_defaults(func=cmd_discover)

    p_b = sub.add_parser("fetch-bili", help="B站原生 CC 优先 + 轻量下载抽帧 + 无字幕提取音频")
    p_b.add_argument("--manifest", required=True, help="B站 manifest JSON 路径")
    p_b.add_argument("--archive-dir", required=True, help="档案根目录（生成 frames/ subtitles/）")
    p_b.add_argument("--scratch-dir", help="临时目录（默认 <archive-dir>/_scratch）")
    p_b.add_argument("--workers", type=int, default=3)
    p_b.add_argument("--timeout", type=int, default=180)
    p_b.add_argument("--tile-width", type=int, default=480, help="接触表单格宽像素（游戏 UI/节点图建议 640）")
    p_b.add_argument("--max-audio-sec", type=float, default=600.0, help="长视频采样音频总时长上限")
    p_b.add_argument("--no-cc", action="store_true", help="跳过 B站原生 CC 直接走音频 ASR")
    p_b.add_argument("--skip-audio", action="store_true")
    p_b.add_argument("--cookies-from-browser", default="")
    p_b.add_argument("--ffmpeg", default="")
    p_b.add_argument("--yt-dlp", default="")
    p_b.set_defaults(func=cmd_fetch_bili)

    p_y = sub.add_parser("fetch-yt", help="低并发拉取 YouTube 单轨字幕 + 双线程远程直 seek 抽帧 + 无字幕音频兜底")
    p_y.add_argument("--manifest", required=True, help="YouTube manifest JSON 路径")
    p_y.add_argument("--archive-dir", required=True, help="档案根目录")
    p_y.add_argument("--scratch-dir", help="临时目录")
    p_y.add_argument("--sub-lang", default="en", help="单轨优先字幕语言（避免 auto-translate 429）")
    p_y.add_argument("--fallback-langs", default="en-US,en-GB,en-orig", help="主字幕缺失时的单次兜底语言")
    p_y.add_argument("--cookies-from-browser", default="firefox")
    p_y.add_argument("--tile-width", type=int, default=480, help="接触表单格宽像素（游戏 UI/节点图建议 640）")
    p_y.add_argument("--ffmpeg-workers", type=int, default=2, help="后台 ffmpeg 远程抽帧并发数")
    p_y.add_argument("--no-fallback-audio", action="store_true", help="无字幕时不下载音频兜底")
    p_y.add_argument("--max-audio-sec", type=float, default=600.0)
    p_y.add_argument("--sleep-min", type=float, default=4.0)
    p_y.add_argument("--sleep-max", type=float, default=7.0)
    p_y.add_argument("--ffmpeg", default="")
    p_y.add_argument("--yt-dlp", default="")
    p_y.set_defaults(func=cmd_fetch_yt)

    p_w = sub.add_parser("fetch-web", help="抓取网页长文/技术博客/Postmortem（defuddle 优先，agent-reach 兜底）")
    p_w.add_argument("--manifest", required=True, help="网页 manifest JSON（含 code/title/track/url）")
    p_w.add_argument("--archive-dir", required=True)
    p_w.add_argument("--max-chars", type=int, default=24000)
    p_w.add_argument("--sleep", type=float, default=2.0)
    p_w.add_argument("--overwrite", action="store_true")
    p_w.set_defaults(func=cmd_fetch_web)

    p_g = sub.add_parser("grab-frames", help="按精确时间戳高清补抽关键帧（节点树/Shader/参数面板）")
    p_g.add_argument("--url", default="", help="视频 URL（B站/YouTube）")
    p_g.add_argument("--video", default="", help="或直接传本地视频路径")
    p_g.add_argument("--timestamps", required=True, help="逗号分隔时间戳，如 04:12,08:45,1:02:10")
    p_g.add_argument("--out-dir", required=True, help="输出目录")
    p_g.add_argument("--prefix", default="keyframe", help="输出文件名前缀")
    p_g.add_argument("--height", type=int, default=1080, help="目标清晰度上限")
    p_g.add_argument("--cookies-from-browser", default="firefox")
    p_g.add_argument("--ffmpeg", default="")
    p_g.add_argument("--yt-dlp", default="")
    p_g.set_defaults(func=cmd_grab_frames)

    p_a = sub.add_parser("asr", help="用 faster_whisper + numpy 批量转写音频为带时间戳逐字稿")
    p_a.add_argument("--manifest", required=True)
    p_a.add_argument("--archive-dir", required=True)
    p_a.add_argument("--scratch-dir", help="临时目录（读取 audio_tmp/*.wav）")
    p_a.add_argument("--model", default="base", help="Whisper 模型尺寸（tiny/base/small/medium）")
    p_a.add_argument("--device", default="", help="cuda 或 cpu（留空自动探测）")
    p_a.add_argument("--initial-prompt", default="", help="项目术语表字符串（提升中英混读专业词准确率）")
    p_a.add_argument("--terms-file", default="", help="每行一个术语的文本文件路径")
    p_a.add_argument("--max-chars", type=int, default=14000)
    p_a.add_argument("--keep-wav", action="store_true")
    p_a.add_argument("--overwrite", action="store_true")
    p_a.set_defaults(func=cmd_asr)

    p_i = sub.add_parser("index", help="校验档案完整性并可选生成 README_INDEX.md")
    p_i.add_argument("--archive-dir", required=True)
    p_i.add_argument("--out", default="")
    p_i.add_argument("--write-readme", action="store_true", help="生成/更新 README_INDEX.md")
    p_i.add_argument("--title", default="", help="README 标题")
    p_i.set_defaults(func=cmd_index)

    p_s = sub.add_parser("search", help="跨单个 archive、docs/knowledge/ 或共享美学母库(--preset aesthetics)秒搜并附时间戳深链")
    p_s.add_argument("--archive-dir", default="", help="单个 archive 目录或项目 docs/knowledge/ 根目录")
    p_s.add_argument("--preset", default="", choices=["", "aesthetics"], help="内置检索预设（aesthetics=跨项目共享通用美学母库）")
    p_s.add_argument("--query", required=True, help="空格分隔关键词")
    p_s.add_argument("--scope", default="all", choices=["all", "core", "concepts", "vols", "subs", "web"])
    p_s.add_argument("--mode", default="and", choices=["and", "or"])
    p_s.add_argument("--limit", type=int, default=20)
    p_s.set_defaults(func=cmd_search)

    return ap


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
