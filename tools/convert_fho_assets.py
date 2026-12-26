#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
末日大逃殺（FHO online）client 資源轉換工具：分級資產產出（www/lib 預覽用）。

只讀取 client 檔案、不執行任何 exe、不改 client。格式與末日聖戰（mori）/
AO/神劍同源（參考 mori-lib/tools/convert_mori_assets.py），盤點實測：
- .txb：header 32B，magic "TXB "，u16le width@4、height@6、fmt byte@8。
  - fmt3：zlib@32 解出 RGBA（w*h*4）+ 26B 尾 "TRUEVISION-XFILE."
    （部分 Shadow 圖無尾），上下翻轉。RGB24 變體（w*h*3）以 variant 支援。
  - fmt1：調色盤 256x4B@32（ARGB 順序）+ zlib@1056 解出 w*h 索引
    （+26B 尾），上下翻轉。
- .blk：u32le 寬高 + 每格 1 byte（值域實測 0..4，語意未確認；
  Map00 僅 0/1、其餘多為 0..4）。JSON 形狀同 mori map*.json
  （width/height/encoding/cells/value_counts/encoding_sizes/note，
  RLE 與 base64 取較小者，實測皆 RLE 勝）。
- .Me2：整檔 zlib，解出 "MEL2"（同 AO .Mel）：u32le@4 = 貼圖名
  數量，offset 40 起 len 前綴字串；幾何/物件區段未解析，誠實標記。
  貼圖名對照 Map/Textures/*.txb（539 張）存在性。
- 地圖 Map00..20 共 21 組（.txb/.blk/.Me2/Shadow/Original），但多組
  內容重複（md5 分組見 manifest maps[].duplicate_of，僅 12 組相異）：
  {2,7} {3,8} {4,9} {5,10} {6,11} {13,14} {15,16} {17,18} {19,20}。
  MapNN.txb 是小地圖（alpha 裁後約 blk 尺寸一半），不是全圖地面貼圖；
  地面貼圖在 Map/Textures/*.txb，由 .Me2 幾何引用，本批不轉。
  MapNNOriginal.txb 為較大版小地圖，本批不轉（僅盤點存在性）。
- 其他格式（Data/*.cd1..cd9/.cat/.ctn/.dat、Bgm mp3、Sound wav、
  GameShow bmp/avi 宣傳素材、遊戲相關資料 htm 攻略等）只盤點
  數量/大小/magic，不解析。

分級資產選擇（總量控制 <3MB）：
- loginbg.png <- Texture/LoginBG4_800.txb（1024x1024 畫布、內容
  800x600 在左上，alpha 全 255 故以固定框裁切，非 alpha 裁）。
  登入背景候選經目視確認：LoginBG1..4 與 LoginBGF1/F2（各有
  無尾碼/_800/_1024 版）多為服裝暴露的女性角色圖，僅 LoginBG4
  為一般巫女裝背景，故選它、不納入其餘候選；Kiwi_* 為廠商 logo、
  desktop01..04 為 Now Loading 圖、Declaration_* 為條款頁，不取。
- 地圖挑 4 張相異組：map0（最小 123x123）+ map1（385x492，另含
  shadow）+ map12（425x425）+ map2（859x874 大圖代表，與 map7 重複）。
  出生圖/地圖名未萃取，名稱僅用檔名，不推斷 spawn。
  每張 png（alpha 裁後小地圖）+ json（blk）。
- body_male2.png / body_female2.png <- Char/BodyMale2.txb /
  BodyFemale2.txb（皆 512x1024 動作 sprite sheet，fmt1）。
  注意 Char/ 無 BodyMale1/BodyFemale1.txb（編號自 2 起，另有
  X2..X9 與 Color 版），故檔名保留來源編號 2，不冒充 1。

用法：
  python3 tools/convert_fho_assets.py [--client <FHO online client 目錄>]
                                      [--out <assets 輸出目錄>]
預設路徑以本檔位置推算（tools/ -> ../client_extracted/FHO online
與 ../assets_preview）；之後 lib 用時以 --out 指定 www/assets 即可。
可重跑：覆寫同名產物，不刪其他檔案。
產出：分級 PNG/JSON 資產 + manifest.json（全量統計 + Me2/其他格式盤點）。
"""
import argparse
import base64
import collections
import io
import json
import os
import struct
import sys
import zlib

from PIL import Image

TXB_TAIL = b"TRUEVISION-XFILE."  # 解壓尾巴 26B 內的標記字串
# PNG 超過此大小改用 256 色量化，控制 www 資產總量 ~3MB 內但保持可看
# （門檻 300KB 主要影響 loginbg，控制資產總量 <3MB）
PNG_QUANTIZE_THRESHOLD = 300_000

# 分級地圖：(map id, 名稱)；地圖名未萃取，名稱為檔名/推斷標記
GRADED_MAPS = [
    (0, "Map00"),
    (1, "Map01"),
    (12, "Map12"),
    (2, "Map02（大圖代表，與 Map07 內容重複）"),
]


# ---------------------------------------------------------------- TXB 解碼
def parse_txb_header(data):
    """解析 TXB header，回傳 (width, height, fmt)。"""
    if len(data) < 32:
        raise ValueError(f"檔案太短（{len(data)}B < 32B header）")
    if data[:4] != b"TXB ":
        raise ValueError(f"magic 不是 'TXB '：{data[:4]!r}")
    width, height = struct.unpack_from("<HH", data, 4)
    fmt = data[8]
    if width == 0 or height == 0:
        raise ValueError(f"寬高異常：{width}x{height}")
    return width, height, fmt


def decompress_txb_payload(data, width, height, fmt):
    """解壓 TXB 像素資料並驗證長度/尾巴。
    回傳 (像素 bytes, 是否有 TRUEVISION 尾, variant)；
    variant 為 "rgba"/"rgb24"/"palette"。"""
    if fmt == 3:
        raw = zlib.decompress(data[32:])
        expect = width * height * 4
        variant = "rgba"
        # RGB24 變體：像素剛好 w*h*3（可帶 26B 尾），同系工具保留支援
        rgb_expect = width * height * 3
        if len(raw) in (rgb_expect, rgb_expect + 26) and len(raw) < expect:
            expect, variant = rgb_expect, "rgb24"
    elif fmt == 1:
        if len(data) < 1056:
            raise ValueError("fmt1 檔案短於調色盤結束位置 1056")
        raw = zlib.decompress(data[1056:])
        expect = width * height
        variant = "palette"
    else:
        raise ValueError(f"未知 fmt={fmt}")
    if len(raw) < expect:
        raise ValueError(f"解壓長度不足：{len(raw)} < {expect}")
    tail = raw[expect:]
    if len(tail) == 0:
        return raw, False, variant
    if TXB_TAIL not in tail:
        raise ValueError(f"解壓尾巴異常（尾長 {len(tail)}B，無 TRUEVISION 標記）")
    return raw[:expect], True, variant


def decode_txb(path):
    """把 .txb 解成 RGBA PIL Image（已上下翻轉），回傳 (image, info)。"""
    with open(path, "rb") as f:
        data = f.read()
    width, height, fmt = parse_txb_header(data)
    pixels, has_tail, variant = decompress_txb_payload(data, width, height, fmt)
    if fmt == 3 and variant == "rgb24":
        img = Image.frombytes("RGB", (width, height), pixels).convert("RGBA")
    elif fmt == 3:
        img = Image.frombytes("RGBA", (width, height), pixels)
    else:
        # 調色盤 @32：每項 4B，順序 A,R,G,B
        palette = data[32:32 + 256 * 4]
        rgb_lut = []
        alpha_lut = []
        for i in range(256):
            a, r, g, b = palette[i * 4:i * 4 + 4]
            rgb_lut.extend((r, g, b))
            alpha_lut.append(a)
        idx = Image.frombytes("P", (width, height), pixels)
        idx.putpalette(rgb_lut)
        img = idx.convert("RGBA")
        # convert 會把 alpha 設 255，改用調色盤 alpha 逐索引套用
        img.putalpha(idx.convert("L").point(alpha_lut))
    img = img.transpose(Image.FLIP_TOP_BOTTOM)
    return img, {"width": width, "height": height, "fmt": fmt,
                 "variant": variant, "truevision_tail": has_tail}


def check_txb(path):
    """只驗證可解（header+zlib+長度+尾巴），不建圖，供全量統計。"""
    with open(path, "rb") as f:
        data = f.read()
    width, height, fmt = parse_txb_header(data)
    _pixels, has_tail, variant = decompress_txb_payload(data, width, height, fmt)
    palette_alpha_all255 = None
    if fmt == 1:
        palette_alpha_all255 = all(data[32 + i * 4] == 255 for i in range(256))
    return width, height, fmt, has_tail, palette_alpha_all255, variant


# ---------------------------------------------------------------- blk 轉 JSON
def blk_to_json_obj(path):
    """讀 .blk，回傳 JSON 物件（形狀同 AO map*.json）。
    格值編碼在 RLE 與 base64 間選序列化較小者。"""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 8:
        raise ValueError("blk 太短")
    width, height = struct.unpack_from("<II", data, 0)
    cells = data[8:]
    if len(cells) != width * height:
        raise ValueError(f"blk 長度不符：{len(data)} != 8+{width}*{height}")
    # RLE：row-major 攤平的 [值, 連續長度] 對
    rle = []
    for v in cells:
        if rle and rle[-2] == v:
            rle[-1] += 1
        else:
            rle.extend((v, 1))
    b64 = base64.b64encode(cells).decode("ascii")
    rle_size = len(json.dumps(rle, separators=(",", ":")))
    if rle_size <= len(b64):
        encoding, payload = "rle", rle
    else:
        encoding, payload = "base64", b64
    return {
        "width": width,
        "height": height,
        "encoding": encoding,  # rle: [值,長度,...] row-major；base64: 每格 1 byte row-major
        "cells": payload,
        "value_counts": {str(k): v for k, v in sorted(collections.Counter(cells).items())},
        "encoding_sizes": {"rle_json_bytes": rle_size, "base64_bytes": len(b64)},
        "note": "格值語意未確認（實測 0..4，Map00 僅 0/1）；座標原點/方向未驗證，row-major 原序輸出",
    }


# ---------------------------------------------------------------- Me2 盤點
def inventory_me2(path, texture_stems=None):
    """盤點 .Me2：整檔 zlib 解出 MEL2，解析貼圖名清單；其餘區段未解析。"""
    with open(path, "rb") as f:
        data = f.read()
    info = {"file": os.path.basename(path), "size": len(data)}
    try:
        raw = zlib.decompress(data)
    except Exception as e:
        info["zlib_ok"] = False
        info["error"] = f"zlib 解壓失敗：{e}"
        return info
    info["zlib_ok"] = True
    info["decompressed_size"] = len(raw)
    if raw[:4] != b"MEL2":
        info["magic_ok"] = False
        info["error"] = f"解壓後 magic 不是 MEL2：{raw[:4]!r}"
        return info
    info["magic_ok"] = True
    name_count, count_b, count_c = struct.unpack_from("<III", raw, 4)
    info["header_u32"] = {"texture_name_count": name_count,
                          "count_b_unparsed": count_b,
                          "count_c_unparsed": count_c}
    # offset 16..40 六個 float：語意推測未驗證（同 AO）
    info["header_floats_16_40_unverified"] = [
        round(v, 4) for v in struct.unpack_from("<6f", raw, 16)]
    # offset 40 起：u32 len（含結尾 NUL）+ ASCII 檔名
    names, off = [], 40
    while len(names) < name_count and off + 4 <= len(raw):
        n = struct.unpack_from("<I", raw, off)[0]
        if n == 0 or n > 64 or off + 4 + n > len(raw):
            break
        s = raw[off + 4:off + 4 + n]
        if not s.endswith(b"\0") or not all(32 <= c < 127 for c in s[:-1]):
            break
        names.append(s[:-1].decode("ascii"))
        off += 4 + n
    info["texture_names_parsed"] = len(names)
    info["texture_names_complete"] = len(names) == name_count
    info["names_end_offset"] = off
    info["unparsed_bytes_after_names"] = len(raw) - off
    if texture_stems is not None:
        # 對照 Map/Textures/*.txb 是否有同名貼圖（.tga -> .txb）
        missing = [n for n in names
                   if os.path.splitext(n)[0].lower() not in texture_stems]
        info["textures_found_in_map_textures"] = len(names) - len(missing)
        info["textures_missing_count"] = len(missing)
        info["textures_missing_sample"] = missing[:10]
    info["note"] = "貼圖名清單之後的幾何/物件區段未解析"
    return info


# ---------------------------------------------------------------- PNG 輸出
def save_png(img, path):
    """存 PNG：先試無損 optimize，超過門檻改 256 色量化。回傳方法字串。"""
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    method = "lossless-optimize"
    if buf.tell() > PNG_QUANTIZE_THRESHOLD:
        q = img.quantize(colors=256, method=Image.Quantize.FASTOCTREE)
        qbuf = io.BytesIO()
        q.save(qbuf, "PNG", optimize=True)
        if qbuf.tell() < buf.tell():
            buf, method = qbuf, "quantize-256"
    with open(path, "wb") as f:
        f.write(buf.getvalue())
    return method


def crop_alpha(img):
    """裁到 alpha 非零內容範圍，回傳 (裁後圖, crop_box 或 None)。"""
    bbox = img.getchannel("A").getbbox()
    if bbox is None or bbox == (0, 0, img.width, img.height):
        return img, None
    return img.crop(bbox), list(bbox)


# ---------------------------------------------------------------- 全量統計
def collect_files(client_dir, ext):
    out = []
    for root, _dirs, files in os.walk(client_dir):
        for name in files:
            if name.lower().endswith(ext):
                out.append(os.path.join(root, name))
    return sorted(out)


def run_stats(client_dir):
    """全量試解統計（只統計、不全轉存）+ 其他格式盤點。"""
    stats = {}

    txbs = collect_files(client_dir, ".txb")
    by_fmt = collections.Counter()
    ok_by_fmt = collections.Counter()
    by_dir = collections.Counter()
    ok_by_dir = collections.Counter()
    tail_counts = collections.Counter()
    variant_counts = collections.Counter()
    palette_alpha_counts = collections.Counter()
    failures = []
    for p in txbs:
        rel = os.path.relpath(p, client_dir)
        top = rel.split(os.sep)[0] if os.sep in rel else "."
        by_dir[top] += 1
        try:
            with open(p, "rb") as f:
                _w, _h, fmt = parse_txb_header(f.read(32))
            by_fmt[fmt] += 1
        except Exception:
            pass  # header 壞掉者由下方 check_txb 記錄 failure
        try:
            _w, _h, fmt, has_tail, pal_a255, variant = check_txb(p)
            ok_by_fmt[fmt] += 1
            variant_counts[variant] += 1
            ok_by_dir[top] += 1
            tail_counts["with_truevision_tail" if has_tail else "no_tail"] += 1
            if pal_a255 is not None:
                palette_alpha_counts[
                    "palette_alpha_all255" if pal_a255
                    else "palette_alpha_varies"] += 1
        except Exception as e:  # 統計用：記錄失敗原因，不中斷
            failures.append({"file": rel, "error": str(e)})
    stats["txb"] = {
        "total": len(txbs), "ok": sum(ok_by_fmt.values()),
        "by_fmt_total": {str(k): v for k, v in sorted(by_fmt.items())},
        "by_fmt_ok": {str(k): v for k, v in sorted(ok_by_fmt.items())},
        "by_top_dir_total": dict(sorted(by_dir.items())),
        "by_top_dir_ok": dict(sorted(ok_by_dir.items())),
        "tail": dict(tail_counts),
        "variants_ok": dict(sorted(variant_counts.items())),
        "fmt1_palette_alpha": dict(palette_alpha_counts),
        "fmt1_palette_alpha_note": "全 255 者透明度疑似靠 color-key（黑/洋紅）"
                                   "於 runtime 處理，未驗證",
        "failures": failures,
    }

    blks = collect_files(client_dir, ".blk")
    blk_ok, blk_fail, blk_values = 0, [], collections.Counter()
    for p in blks:
        try:
            obj = blk_to_json_obj(p)
            blk_ok += 1
            for k, v in obj["value_counts"].items():
                blk_values[int(k)] += v
        except Exception as e:
            blk_fail.append({"file": os.path.relpath(p, client_dir),
                             "error": str(e)})
    stats["blk"] = {"total": len(blks), "ok": blk_ok,
                    "value_counts_all": {str(k): v for k, v in sorted(blk_values.items())},
                    "value_note": "格值 0..4 語意未確認"
                                  "（Map00 僅 0/1，其餘多為 0..4）",
                    "failures": blk_fail}

    # 其他格式盤點：副檔名 -> 數量/總大小/所在頂層目錄/檔頭 4B 樣本
    by_ext = {}
    for root, _dirs, files in os.walk(client_dir):
        for name in files:
            p = os.path.join(root, name)
            rel = os.path.relpath(p, client_dir)
            top = rel.split(os.sep)[0] if os.sep in rel else "."
            ext = os.path.splitext(name)[1].lower() or "(none)"
            e = by_ext.setdefault(ext, {"count": 0, "bytes": 0,
                                        "top_dirs": collections.Counter(),
                                        "head4": collections.Counter()})
            e["count"] += 1
            e["bytes"] += os.path.getsize(p)
            e["top_dirs"][top] += 1
            with open(p, "rb") as f:
                head = f.read(4)
            printable = "".join(chr(c) if 32 <= c < 127 else "."
                                for c in head)
            e["head4"][printable] += 1
    stats["other_formats"] = {
        ext: {"count": e["count"], "bytes": e["bytes"],
              "top_dirs": dict(sorted(e["top_dirs"].items())),
              "head4_top": [[h, c] for h, c in e["head4"].most_common(3)],
              "parsed": ext in (".txb", ".blk", ".me2")}
        for ext, e in sorted(by_ext.items())
    }
    stats["other_formats_note"] = (
        "parsed=false 者僅盤點未解析：Data/*.cd1..cd9 疑似角色/怪物/技能"
        "動作定義、*.cat/*.ctn/*.dat 為資料表、Bgm/*.mp3 與 Sound/*.wav"
        " 為音樂音效、GameShow/*.bmp/*.avi 為宣傳圖/影片、"
        "遊戲相關資料/ 為攻略 htm 與其附檔；exe 不執行。")
    return stats


def map_inventory(client_dir):
    """地圖盤點：掃 Map/MapNN.blk 定義 id 範圍，含各檔存在性與 blk md5 重複分組。"""
    import hashlib
    map_dir = os.path.join(client_dir, "Map")
    ids = sorted({int(n[3:5]) for n in os.listdir(map_dir)
                  if n.startswith("Map") and n.endswith(".blk")
                  and n[3:5].isdigit()}) if os.path.isdir(map_dir) else []
    out, seen = [], {}
    for i in ids:
        files = {}
        for label, fname in (("txb", f"Map{i:02d}.txb"),
                             ("original_txb", f"Map{i:02d}Original.txb"),
                             ("shadow_txb", f"Map{i:02d}Shadow.txb"),
                             ("blk", f"Map{i:02d}.blk"),
                             ("me2", f"Map{i:02d}.Me2")):
            files[label] = os.path.exists(os.path.join(map_dir, fname))
        dup_of = None
        blk_path = os.path.join(map_dir, f"Map{i:02d}.blk")
        if files["blk"]:
            digest = hashlib.md5(open(blk_path, "rb").read()).hexdigest()
            dup_of = seen.get(digest)
            seen.setdefault(digest, i)
        out.append({"id": i, "name": f"Map{i:02d}（地圖名未萃取）",
                    "files": files, "duplicate_of": dup_of})
    return out


# ---------------------------------------------------------------- 分級資產
def build_assets(client_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    assets = []

    def record(out_name, src_rel, img, method, extra=None):
        entry = {"file": out_name, "source": src_rel,
                 "width": img.width, "height": img.height,
                 "bytes": os.path.getsize(os.path.join(out_dir, out_name)),
                 "png_method": method}
        if extra:
            entry.update(extra)
        assets.append(entry)

    def convert_txb(out_name, src_rel, do_crop, extra=None, crop_box=None):
        src = os.path.join(client_dir, src_rel)
        if not os.path.exists(src):
            assets.append({"file": out_name, "source": src_rel,
                           "error": "來源不存在，略過"})
            return
        img, info = decode_txb(src)
        e = {"source_fmt": info["fmt"],
             "source_size": [info["width"], info["height"]]}
        if crop_box is not None:
            img = img.crop(tuple(crop_box))
            e["fixed_crop_box"] = list(crop_box)
        elif do_crop:
            img, box = crop_alpha(img)
            e["alpha_crop_box"] = box  # None 表示 alpha 全滿、未裁
        # 洋紅 (255,0,255) 疑似 color-key，計數供 www 批決定是否去背
        rgb = img.convert("RGB")
        e["magenta_key_pixels"] = sum(
            1 for px in rgb.getdata() if px == (255, 0, 255))
        e["transparent_pixels"] = img.getchannel("A").histogram()[0]
        if extra:
            e.update(extra)
        method = save_png(img, os.path.join(out_dir, out_name))
        record(out_name, src_rel, img, method, e)

    # 登入背景（目視選擇理由見檔頭 docstring；內容 800x600 在 1024 畫布左上）
    convert_txb("loginbg.png", "Texture/LoginBG4_800.txb", False, {
        "note": "LoginBG4_800 登入背景（1024 畫布固定框裁 800x600，"
                "alpha 全 255 不能 alpha 裁）；候選目視後僅此張為一般"
                "背景，其餘 LoginBG* 不納入，Kiwi_* 為 logo、"
                "desktop* 為 Now Loading、Declaration_* 為條款頁"},
        crop_box=(0, 0, 800, 600))

    # 地圖小地圖 png（alpha 裁）+ blk json；map1 另含 shadow
    for map_id, map_name in GRADED_MAPS:
        convert_txb(f"map{map_id}.png", f"Map/Map{map_id:02d}.txb", True, {
            "map_id": map_id, "map_name": map_name,
            "note": "小地圖（alpha 裁後約 blk 尺寸一半），"
                    "非全圖地面貼圖；地面貼圖在 Map/Textures/ 未轉"})
        if map_id == 1:
            convert_txb("map1_shadow.png", "Map/Map01Shadow.txb", False, {
                "map_id": 1, "map_name": map_name,
                "note": "Shadow 圖無 TRUEVISION 尾；alpha 全滿，"
                        "陰影語意/疊圖方式未驗證"})
        blk_rel = f"Map/Map{map_id:02d}.blk"
        blk_src = os.path.join(client_dir, blk_rel)
        if not os.path.exists(blk_src):
            assets.append({"file": f"map{map_id}.json", "source": blk_rel,
                           "error": "來源不存在，略過"})
            continue
        obj = blk_to_json_obj(blk_src)
        out_name = f"map{map_id}.json"
        with open(os.path.join(out_dir, out_name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        assets.append({"file": out_name, "source": blk_rel,
                       "map_id": map_id, "map_name": map_name,
                       "width": obj["width"], "height": obj["height"],
                       "bytes": os.path.getsize(os.path.join(out_dir, out_name)),
                       "encoding": obj["encoding"],
                       "encoding_sizes": obj["encoding_sizes"],
                       "value_counts": obj["value_counts"]})

    # 身體 sprite sheet（Char/ 無 Body*1.txb，編號自 2 起）
    convert_txb("body_male2.png", "Char/BodyMale2.txb", False,
                {"note": "動作 sprite sheet 512x1024，格切分未解析"
                         "（對應 Data/BodyMale2.cd1）；無 BodyMale1.txb"})
    convert_txb("body_female2.png", "Char/BodyFemale2.txb", False,
                {"note": "動作 sprite sheet 512x1024，格切分未解析"
                         "（對應 Data/BodyFemale2.cd1）；無 BodyFemale1.txb"})
    return assets


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="末日大逃殺 FHO client 資源轉換（分級資產）")
    ap.add_argument("--client", default=os.path.normpath(os.path.join(
        here, "..", "client_extracted", "FHO online")),
        help="FHO online client 目錄")
    ap.add_argument("--out", default=os.path.normpath(os.path.join(
        here, "..", "assets_preview")), help="assets 輸出目錄（lib 用時指定 www/assets）")
    args = ap.parse_args()

    if not os.path.isdir(args.client):
        print(f"找不到 client 目錄：{args.client}", file=sys.stderr)
        return 1

    print("全量統計中（txb/blk 試解 + 其他格式盤點）...")
    stats = run_stats(args.client)
    for kind in ("txb", "blk"):
        s = stats[kind]
        print(f"  {kind}: {s['ok']}/{s['total']} 可解")

    print("Me2 盤點中...")
    tex_dir = os.path.join(args.client, "Map", "Textures")
    stems = set()
    if os.path.isdir(tex_dir):
        stems = {os.path.splitext(n)[0].lower()
                 for n in os.listdir(tex_dir) if n.lower().endswith(".txb")}
    me2_files = collect_files(args.client, ".me2")
    me2_inventory = [inventory_me2(p, stems) for p in me2_files]
    me2_ok = sum(1 for m in me2_inventory
                 if m.get("magic_ok") and m.get("texture_names_complete"))
    print(f"  Me2: {me2_ok}/{len(me2_inventory)} zlib+MEL2 且貼圖名清單完整")

    maps = map_inventory(args.client)
    distinct = [m["id"] for m in maps if m["duplicate_of"] is None]
    print(f"  地圖盤點: {len(maps)} 組，相異 {len(distinct)} 組 id={distinct}")

    print("產出分級資產...")
    assets = build_assets(args.client, args.out)
    total_bytes = sum(a.get("bytes", 0) for a in assets)
    for a in assets:
        print(f"  {a['file']}: {a.get('bytes', 0)}B"
              + (f" ({a['error']})" if "error" in a else ""))

    manifest = {
        "note": "末日大逃殺 FHO 分級資產；由 tools/convert_fho_assets.py 產出，"
                "只讀 client 檔、未執行 exe。未解析項目已誠實標記。",
        "spawn": None,
        "spawn_note": "出生圖/座標未確認，不推斷",
        "stats": stats,
        "me2": {
            "total": len(me2_inventory),
            "zlib_mel2_and_names_ok": me2_ok,
            "map_textures_txb_count": len(stems),
            "files": me2_inventory,
        },
        "maps": maps,
        "assets": assets,
        "assets_total_bytes": total_bytes,
    }
    manifest_path = os.path.join(args.out, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"manifest: {manifest_path}（{os.path.getsize(manifest_path)}B）")
    print(f"資產總量（不含 manifest）：{total_bytes}B = {total_bytes/1e6:.2f}MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
