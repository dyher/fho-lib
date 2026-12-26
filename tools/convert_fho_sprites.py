#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
末日大逃殺 www sprite 真幀資產轉換：玩家 body/head + 全部怪物/NPC
atlas PNG + sprite_manifest.json（形狀對齊神劍 convert_sj_sprites.py）。

只讀 client 檔案、不執行 exe。格式實測（2026-12-26）：
- Char/*.txb：見 convert_fho_assets.py（fmt1 調色盤 / fmt3 RGBA，
  上下翻轉後左上原點）。角色/怪物/NPC 圖皆 fmt1、alpha 全 255，
  透明靠純黑 (0,0,0) color-key 去背（內部純黑像素亦變透明，
  疑同原 runtime）。
- Data/*.cdN（cd1 body / cd2 head / cd3 weapon / cd4 helmet /
  cd5 npc / cd6 effect / cd7 emotion / cd8 tail / cd9 monster）：
  與神劍同形狀、動畫表列數亦同神劍（AO 不同）：
    char[32] 貼圖名（.tga，Big5）+ u32le frame_count
    + 動畫表：固定列數（cd1/2/3/8=208、cd4=120、cd5/9=832、
      cd6=8、cd7=128）× 20 格 i32le frame index（-1=空；
      206 檔全驗證非空恰為 0..count-1 依序）
    + frame 紀錄 count 筆 × 140B（35 float）：
      [8:12] src rect x1,y1,x2,y2（.5 小數，左上原點，x2<x1 鏡像）
      [12:20] dst quad 角點（寬高約 src 寬高 -1；最小角為繪製
              偏移 dx,dy，原點約在腳下）
      其餘欄位未明。部分檔案紀錄後有額外填充，忽略。
- atlas 是 packed rect 非等格 sheet，逐幀寬高不同，必須用
  manifest frames/animations 切分。
- 動畫列語意【目測合成驗證、方向順序推斷】：
  * 玩家 body（BodyMale2/BodyFemale2，Char 無 Body*1.txb）：
    列 0-7 = 8 方向站立（各 1 幀，順序 下/左下/左/左上/上/
    右上/右/右下）、列 8-15 = 8 方向走路（各 6 幀）。
  * 玩家 head（HeadMale1/HeadFemale1）：列 0-7 / 8-15 同方向，
    每列 1-2 幀為圖層（非動畫幀）；合成需 dy-45（目測對齊）。
  * 怪物/NPC：4 方向，stand 列 = layer*4+dir（dir 順序
    右下/右上/左上/左下）、walk 列 = 32+layer*4+dir。
    多數單層（人形 stand 各 1 幀、walk 各 4 幀；動物/特殊
    stand 為 idle 循環多幀）；少數有第二圖層（列 4-7/36-39，
    如 M_B015 帽、M_B018 雙馬尾、M_C001 影、M_D011 蓋），
    render.layers=2 標記，第二層為背層（影/帽/髮）先畫、
    主層後畫【目測推斷】。
    M_B021..023 例外：cd 為玩家式多動作表、txb 僅單一衣著/
    髮層，stand 列循環會閃爍部件【實測目視】，仍照真幀播，
    誠實保留（完整合成需其他圖層來源，未解析）。
- def_id 對映【推斷，逐筆標 confidence】：MonsterCache 值域
  1..119 分三段，段長恰等於檔數——A 族 1..14（M_A001..014，
  14 檔）、B 族 50..76（M_B001..027，27 檔）、C 族 100..119
  （M_C001..020，20 檔）；公式 def = 族基底(A=0/B=49/C=99)
  + 編號。語意佐證：市區圖（低窪/校園/公園/商業/住宅）同時
  出現 A 男市民+B 女市民+C 物件/屍體、女子學院圖15 只出
  B015..020（貴婦Plus/女流氓/女警察/高中女學生/女學生會長）、
  原宿圖13 出 A012..014+B012..014（歌手男女/外國人男女）。
  D 族（M_D001..011，背包/墓碑/狼/狗/藏寶箱等）未出現在
  cache，依公式外推 def=149+編號（150..160，confidence
  medium）。未經原 client/server 驗證。
  NPC def_id = NPC 編號（1..21）【推斷】：seed NPC def1..4
  為販賣機類，NPC_001..008 貼圖名皆「販賣機器」，吻合。
  MC_*.txb（70 張）為怪物變色版、無專屬 .cd9，本批不轉
  （共用 M_ 幀表與否未驗證）。

選圖：全轉——玩家 4 張 + 怪物 72 張（content.json 61 def
全覆蓋 + D 族 11）+ NPC 21 張。www 依 def_id 懶載入 PNG，
未對映者 fallback 色點。

產出：fho-lib/www/assets/sprites/*.png（黑底去背、裁到
frame rect 聯集）+ www/assets/sprite_manifest.json。
用法：python3 tools/convert_fho_sprites.py [--client 目錄]
      [--out 目錄]（預設以本檔位置推算）
"""
import argparse
import collections
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from convert_fho_assets import decode_txb, save_png  # noqa: E402

# 動畫表列數（實測，同神劍；206 檔全驗證見 inventory）
ANIM_ROWS = {".cd1": 208, ".cd2": 208, ".cd3": 208, ".cd4": 120,
             ".cd5": 832, ".cd6": 8, ".cd7": 128, ".cd8": 208,
             ".cd9": 832}
# def_id 公式【推斷】：def = 族基底 + 編號（A1..14/B50..76/
# C100..119/D150..160 外推）
FAMILY_BASE = {"A": 0, "B": 49, "C": 99, "D": 149}
FAMILY_COUNT = {"A": 14, "B": 27, "C": 20, "D": 11}


def stem_of_def(def_id):
    for fam, base in FAMILY_BASE.items():
        num = def_id - base
        if 1 <= num <= FAMILY_COUNT[fam]:
            return f"M_{fam}{num:03d}"
    return None


def def_of_stem(stem):
    m = re.match(r"M_([ABCD])(\d\d\d)$", stem)
    if not m:
        return None
    return FAMILY_BASE[m.group(1)] + int(m.group(2))


def parse_cd(path):
    ext = os.path.splitext(path)[1].lower()
    anim_rows = ANIM_ROWS[ext]
    with open(path, "rb") as f:
        data = f.read()
    tex_raw = data[:32].split(b"\0")[0]
    try:
        tex_name = tex_raw.decode("big5")
    except UnicodeDecodeError:
        tex_name = repr(tex_raw)
    count = struct.unpack_from("<I", data, 32)[0]
    vals = struct.unpack_from("<%di" % (anim_rows * 20), data, 36)
    rows = [[v for v in vals[r * 20:(r + 1) * 20] if v != -1]
            for r in range(anim_rows)]
    refs = [v for row in rows for v in row]
    assert refs == list(range(count)), f"{path}: 動畫表引用非 0..count-1 依序"
    off = 36 + anim_rows * 80
    frames = [struct.unpack_from("<35f", data, off + i * 140)
              for i in range(count)]
    return {"texture_name": tex_name, "count": count, "rows": rows,
            "frames": frames, "anim_rows": anim_rows,
            "extra_bytes_after_records": len(data) - (off + count * 140)}


def frame_box(rec):
    """src rect -> 像素 box (x, y, w, h, flip_x)；座標 .5 小數，取內側像素。"""
    x1, y1, x2, y2 = rec[8:12]
    return (int(min(x1, x2) + 0.5), int(min(y1, y2) + 0.5),
            int(abs(x2 - x1)), int(abs(y2 - y1)), 1 if x2 < x1 else 0)


def clean_label(tex_name):
    """貼圖名 -> 顯示名（去 .tga、編號前綴與編輯後綴）。

    與 build_content.py 的怪物名清理保持一致，使 content.json
    怪物名與 sprite label 對齊。"""
    s = re.sub(r"\.tga$", "", tex_name, flags=re.I)
    s = re.sub(r"[-_]?(TGA|編輯用|人類方).*$", "", s)
    s = re.sub(r"(總表完成|總表|總合|總和|拷貝|完成|編輯用)+$", "", s)
    s = re.sub(r"^(不用編|N-)", "", s).strip()
    s = re.sub(r"^\d+", "", s).strip()
    s = s.split(" ")[0] if " " in s else s
    return s or tex_name


def convert_sprite(client, out_dir, key, txb, cd, kind, tier):
    """轉一張 sprite：PNG（去背+裁聯集）+ manifest 條目。"""
    from PIL import Image, ImageChops
    img, info = decode_txb(os.path.join(client, "Char", txb))
    parsed = parse_cd(os.path.join(client, "Data", cd))
    boxes = [frame_box(r) for r in parsed["frames"]]
    ux = max(min(b[0] for b in boxes), 0)
    uy = max(min(b[1] for b in boxes), 0)
    ux2 = min(max(b[0] + b[2] for b in boxes), img.width)
    uy2 = min(max(b[1] + b[3] for b in boxes), img.height)
    crop = img.crop((ux, uy, ux2, uy2)).convert("RGBA")
    # 去背：純黑 color-key（fmt1 背景黑；alpha 已 0 者一併透明）
    r, g, b, a = crop.split()
    zero = lambda ch: ch.point(lambda v: 255 if v == 0 else 0)  # noqa: E731
    black_mask = ImageChops.multiply(
        ImageChops.multiply(zero(r), zero(g)), zero(b))
    black_px = black_mask.histogram()[255]
    a = Image.composite(Image.new("L", crop.size, 0), a, black_mask)
    crop = Image.merge("RGBA", (r, g, b, a))
    out_name = key + ".png"
    method = save_png(crop, os.path.join(out_dir, out_name))
    frames, dst_mismatch, clamped = [], 0, 0
    for rec, (x, y, fw, fh, flip) in zip(parsed["frames"], boxes):
        # dst 角點順序可左右對調：有效鏡像 = src x2<x1 XOR dst 首角在左
        dst_flip = 1 if rec[12] < rec[14] else 0
        eff_flip = flip ^ dst_flip
        dx = int(min(rec[12], rec[14], rec[16], rec[18]))
        dy = int(min(rec[13], rec[15], rec[17], rec[19]))
        if abs(abs(rec[12] - rec[14]) - fw) > 1.01 or \
           abs(abs(rec[17] - rec[13]) - fh) > 1.01:
            dst_mismatch += 1
        cx, cy = x - ux, y - uy
        nx, ny = max(cx, 0), max(cy, 0)
        nw = min(cx + fw, crop.width) - nx
        nh = min(cy + fh, crop.height) - ny
        if (nx, ny, nw, nh) != (cx, cy, fw, fh):
            clamped += 1
            dx = dx + fw - (nx - cx) - nw if eff_flip else dx + (nx - cx)
            dy = dy + (ny - cy)
            cx, cy, fw, fh = nx, ny, max(nw, 0), max(nh, 0)
        frames.append([cx, cy, fw, fh, eff_flip, dx, dy])
    animations = [{"row": r, "frames": row}
                  for r, row in enumerate(parsed["rows"]) if row]
    if kind in ("monster", "npc"):
        # 第二圖層：列 4-7 皆有且 stand 列各 1 幀（B021 式多幀
        # 列不算圖層，見檔頭誠實保留）
        rows = parsed["rows"]
        layers = 2 if all(rows[4 + d] for d in range(4)) and \
            all(len(rows[d]) == 1 for d in range(4)) else 1
        render = {"dirs": 4, "layers": layers,
                  "stand_row": "layer*4+dir（列 0-3 / 4-7）",
                  "walk_row": "32+layer*4+dir（列 32-35 / 36-39）",
                  "dir_order": "右下/右上/左上/左下（目測推斷）"}
    elif kind == "player_head":
        render = {"dirs": 8, "layers": "每列 1-2 幀為圖層全畫",
                  "stand_row": "dir（列 0-7）", "walk_row": "8+dir（列 8-15）",
                  "head_offset_y": -45,
                  "dir_order": "下/左下/左/左上/上/右上/右/右下（目測）"}
    else:
        render = {"dirs": 8, "layers": 1,
                  "stand_row": "dir（列 0-7，各 1 幀）",
                  "walk_row": "8+dir（列 8-15，各 6 幀）",
                  "dir_order": "下/左下/左/左上/上/右上/右/右下（目測）"}
    return {
        "file": "sprites/" + out_name,
        "kind": kind,
        "tier": tier,
        "source_txb": "Char/" + txb,
        "source_cd": "Data/" + cd,
        "cd_texture_name": parsed["texture_name"],
        "label": clean_label(parsed["texture_name"]),
        "atlas_size": [img.width, img.height],
        "source_fmt": info["fmt"],
        "crop_offset": [ux, uy],
        "image_size": [crop.width, crop.height],
        "bytes": os.path.getsize(os.path.join(out_dir, out_name)),
        "png_method": method,
        "transparency": "black-color-key",
        "black_key_pixels": black_px,
        # 全透明圖（如 npc_021 原圖全黑）：www 應 fallback 色點
        "empty_alpha": crop.getchannel("A").getextrema()[1] == 0,
        "frame_count": parsed["count"],
        "frame_format": "[x,y,w,h,flip_x,dx,dy]，x/y 為裁切後 PNG 座標，"
                        "dx/dy 為相對實體原點的繪製偏移，flip_x=1 需水平鏡像",
        "frames": frames,
        "animations": animations,
        "animation_note": "row 為 .cd 動畫表列號，frames 為播放/圖層順序；"
                          "列語意見 render 與 manifest format_findings",
        "render": render,
        "dst_size_mismatch_frames": dst_mismatch,
        "clamped_frames": clamped,
        "def_ids": [],
    }


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="末日大逃殺 sprite 真幀轉換（www 資產）")
    ap.add_argument("--client", default=os.path.normpath(os.path.join(
        here, "..", "..", "client_extracted", "FHO online")),
        help="FHO online client 目錄")
    ap.add_argument("--out", default=os.path.normpath(os.path.join(
        here, "..", "www", "assets")), help="assets 輸出目錄")
    args = ap.parse_args()
    client, assets = args.client, args.out
    out_dir = os.path.join(assets, "sprites")
    os.makedirs(out_dir, exist_ok=True)
    data_dir = os.path.join(client, "Data")
    char_dir = os.path.join(client, "Char")

    # 全 .cd 檔驗證（列數假設 + 引用依序），供 inventory
    cd_total, cd_ok = 0, 0
    for name in sorted(os.listdir(data_dir)):
        if os.path.splitext(name)[1].lower() in ANIM_ROWS:
            cd_total += 1
            parse_cd(os.path.join(data_dir, name))  # assert 引用依序
            cd_ok += 1

    # content.json 出生數（tier/覆蓋統計；讀不到就留空）
    spawn_counts = collections.Counter()
    content_path = os.path.normpath(os.path.join(
        here, "..", "data", "content.json"))
    if os.path.exists(content_path):
        with open(content_path, encoding="utf-8") as f:
            for m in json.load(f)["monsters"]:
                spawn_counts[m["def_id"]] += 1

    sprites = {}
    players = [("body_male2", "BodyMale2.txb", "BodyMale2.cd1", "player_body"),
               ("body_female2", "BodyFemale2.txb", "BodyFemale2.cd1",
                "player_body"),
               ("head_male1", "HeadMale1.txb", "HeadMale1.cd2", "player_head"),
               ("head_female1", "HeadFemale1.txb", "HeadFemale1.cd2",
                "player_head")]
    for key, txb, cd, kind in players:
        sprites[key] = convert_sprite(client, out_dir, key, txb, cd, kind, 1)
        print(f"{key}: {sprites[key]['image_size']} "
              f"{sprites[key]['bytes']}B frames={sprites[key]['frame_count']}")

    # 怪物全轉 72（A14/B27/C20/D11）
    monster_stems = sorted(
        name.rsplit(".", 1)[0] for name in os.listdir(data_dir)
        if name.lower().endswith(".cd9"))
    for stem in monster_stems:
        def_id = def_of_stem(stem)
        tier = 1 if spawn_counts.get(def_id, 0) else 2
        key = stem.lower()
        sprites[key] = convert_sprite(
            client, out_dir, key, stem + ".txb", stem + ".cd9",
            "monster", tier)
        print(f"{key} def{def_id} {sprites[key]['label']}: "
              f"{sprites[key]['image_size']} {sprites[key]['bytes']}B "
              f"frames={sprites[key]['frame_count']}")

    # NPC 全轉 21
    npc_stems = sorted(
        name.rsplit(".", 1)[0] for name in os.listdir(data_dir)
        if name.lower().endswith(".cd5"))
    for stem in npc_stems:
        num = int(stem.split("_")[1])
        key = stem.lower()
        sprites[key] = convert_sprite(
            client, out_dir, key, stem + ".txb", stem + ".cd5",
            "npc", 1 if num <= 4 else 2)
        print(f"{key} npcdef{num} {sprites[key]['label']}: "
              f"{sprites[key]['image_size']} {sprites[key]['bytes']}B "
              f"frames={sprites[key]['frame_count']}")

    # def_id 對映：公式全段（A/B/C cache 實段 + D 外推）
    def_map = {}
    for stem in monster_stems:
        def_id = def_of_stem(stem)
        fam = stem[2]
        conf = "medium" if fam == "D" else "high"
        basis = ("公式 def=149+編號外推，D 族未出現在 MonsterCache【推斷】"
                 if fam == "D" else
                 f"公式 def={FAMILY_BASE[fam]}+編號；cache 段長與"
                 f"{fam} 族檔數精確吻合+地圖語意佐證【推斷】")
        entry = {"sprite": stem.lower(), "confidence": conf,
                 "name": sprites[stem.lower()]["label"],
                 "spawn_count": spawn_counts.get(def_id, 0),
                 "basis": basis}
        def_map[str(def_id)] = entry
        sprites[stem.lower()]["def_ids"].append(
            {"def_id": def_id, "name": entry["name"],
             "spawn_count": entry["spawn_count"],
             "confidence": conf, "basis": basis})

    npc_map = {}
    for stem in npc_stems:
        num = int(stem.split("_")[1])
        entry = {"sprite": stem.lower(), "confidence": "medium",
                 "name": sprites[stem.lower()]["label"],
                 "basis": "NPC def_id=NPC 編號【推斷】；seed def1..4 "
                          "販賣機對 NPC_001..004「販賣機器」吻合"}
        npc_map[str(num)] = entry
        sprites[stem.lower()]["def_ids"].append(
            {"def_id": num, "name": entry["name"],
             "confidence": "medium", "basis": entry["basis"]})

    unmapped = [{"def_id": d, "spawn_count": n}
                for d, n in sorted(spawn_counts.items())
                if str(d) not in def_map]
    mapped_spawns = sum(spawn_counts.get(int(d), 0) for d in def_map)
    total_spawns = sum(spawn_counts.values())
    manifest = {
        "note": "末日大逃殺 www sprite 真幀資產；由 "
                "tools/convert_fho_sprites.py 產出，只讀 client 檔、"
                "未執行 exe。def_id 對映為推斷，逐筆標 confidence，"
                "未經原 client/server 驗證。",
        "format_findings": {
            "atlas": "packed rect 而非等格 sheet；逐幀寬高不同，須用 frames 切分",
            "cd_structure": "char[32] 貼圖名(Big5) + u32 frame_count + 動畫表"
                            "（cd1/2/3/8=208 列、cd4=120、cd5/9=832、cd6=8、"
                            "cd7=128，同神劍）×20 格 i32 frame index"
                            f"（-1 空，{cd_ok}/{cd_total} 檔全驗證引用恰 "
                            "0..count-1 依序）+ frame 紀錄 ×140B（35 float）",
            "frame_record": "float[8:12]=src rect（.5 小數、左上原點、x2<x1 "
                            "鏡像）；float[12:20]=dst quad，最小角為繪製偏移 "
                            "dx,dy，原點約在腳下；其餘欄位未明",
            "transparency": "fmt1 純黑 (0,0,0) color-key 去背；sprite 內部"
                            "純黑像素亦變透明（原 runtime 疑同）",
            "animation_rows": "玩家 body 列0-7 八方向站立/8-15 八方向走路；"
                              "head 同列每列 1-2 圖層、合成 dy-45；怪物/NPC "
                              "stand=layer*4+dir（0-3，少數第二層 4-7）、"
                              "walk=32+layer*4+dir（32-35/36-39）；方向順序"
                              "目測推斷（玩家 下/左下/左/左上/上/右上/右/"
                              "右下，怪物 右下/右上/左上/左下）；M_B021..023 "
                              "txb 僅單層部件，stand 循環閃爍【誠實保留】",
            "def_id_formula": "def=族基底(A0/B49/C99/D149)+編號【推斷】；"
                              "cache 值 1..14/50..76/100..119 段長恰等於 "
                              "A/B/C 檔數 14/27/20，地圖語意佐證（女子學院"
                              "只出 B015..020 等）；D 150..160 為外推、"
                              "cache 未出現；NPC def=編號 1..21【推斷】；"
                              "MC_* 變色版 70 張未轉",
            "selection": f"全轉：玩家 4 + 怪物 {len(monster_stems)} + "
                         f"NPC {len(npc_stems)}；content 出生覆蓋 "
                         f"{mapped_spawns}/{total_spawns}，"
                         f"content def {len(spawn_counts)} 個全對映",
        },
        "sprites": sprites,
        "def_id_map": def_map,
        "npc_def_id_map": npc_map,
        "unmapped_defs": unmapped,
        "inventory": {
            "cd_files_total": cd_total,
            "cd_files_validated": cd_ok,
            "char_txb_total": len([f for f in os.listdir(char_dir)
                                   if f.lower().endswith(".txb")]),
            "monster_cd9_total": len(monster_stems),
            "npc_cd5_total": len(npc_stems),
            "mc_color_txb_not_converted": len(
                [f for f in os.listdir(char_dir)
                 if f.startswith("MC_") and f.lower().endswith(".txb")]),
            "converted_sprites": len(sprites),
            "converted_monster_sprites": len(monster_stems),
            "converted_npc_sprites": len(npc_stems),
            "mapped_defs": len(def_map),
            "mapped_npc_defs": len(npc_map),
            "content_defs": len(spawn_counts),
            "spawn_coverage": [mapped_spawns, total_spawns],
        },
        "total_sprite_bytes": sum(s["bytes"] for s in sprites.values()),
        "total_frames": sum(s["frame_count"] for s in sprites.values()),
    }
    manifest_path = os.path.join(assets, "sprite_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, separators=(",", ":"))
    print(f"manifest: {manifest_path} ({os.path.getsize(manifest_path)}B)")
    print(f"sprites: {len(sprites)} 張（怪物 {len(monster_stems)}、"
          f"NPC {len(npc_stems)}、玩家 4），"
          f"幀總數 {manifest['total_frames']}，"
          f"PNG 總 {manifest['total_sprite_bytes']}B")
    print(f"def 對映 {len(def_map)} + NPC {len(npc_map)}，"
          f"未對映 {len(unmapped)}，出生覆蓋 {mapped_spawns}/{total_spawns}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
