# 末日大逃殺 — NeolithSharp + LPC 重寫骨架

協定依 2026-12-26 `Client.exe` 靜態反組譯實測整合
（`../封包表.md`；未執行原版 exe、真 client 未實測），
骨架源自 mori-lib（末日聖戰）平移。ES2 扁平佈局：`adm/`
（boot/protocols/daemons/obj）、`clone/`、`cmds/`、`d/`、`data/`、
`feature/`、`include/`、`std/`、`tools/`、`www/`，繁體中文註解。
driver 路線同 NeolithSharp 前身
LithosNet（https://github.com/dyher/LithosNet）。
成人內容不納入種子與資產（登入背景選一般巫女裝 LoginBG4）。

- Login :11041（`IPData.ini` 實測，群組「新宿區」；
  Patch :11043 本骨架不開）
- Game :2010【弱推斷：Login 比 AO 11031 +10，Game 或比
  AO 2000 +10，可信度低，真 client 實測校準；
  server 自家下發時數值可自選】
- www :18084 / wsproxy :5995（避開神劍 18082/5997、
  末日聖戰 18083/5996，可同時開）
- SQLite 帳號 hero/secret（`data/fho.db` 執行時產生）
- 登入→選伺服器（新宿區）→選角/創角/刪角→進圖 AOI→
  聊天/移動/攻擊/NPC 販賣機/技能格/市民・邪惡陣營

## 協定實測表（反組譯整合，2026-12-26）

server 端集中定義在 `adm/protocols.lpc`；`www/index.html`、
`tools/fho_client_e2e.py`、`tools/fho_ws_e2e.py` 各有一份副本，
改協定須同步。框架：header `u16le ~payload_len + u8 ~rand +
u8 marker`，`enc[i]=(~plain[i]+KEY[i%len]+rand)&0xff`，
payload 明文首欄 u32le cmd，接收上限 22040。payload 皆含 cmd 4B。

| 項目 | 實測值 |
|---|---|
| Login 金鑰 / marker | `ISFHO`（5B）/ 0xff |
| Game 金鑰 / marker | `ISFHOSYS`（8B）/ 0x00 |
| S→C cmd5 magic | `Is Server For FHO Login`（payload 27）／`Is Server For FHO Game`（payload 26），server 主動送【推斷主動送】 |
| C→S cmd5 HELLO | `Is Player For FHO Online`（24B）+ 版本 3B，payload 31（Patch.ver 01 07 01，映射順序【推斷】） |
| S→C cmd6 | `chao`（4B，payload 8） |
| C→S cmd7 | id[20]+pw[20]，payload 44 |
| S→C cmd16 伺服器列表 | payload 5+72n，IP@筆+32、port u16@筆+64 |
| S→C cmd30 角色列表 | payload 76 = 2 槽×36B（name 區@0..15、byte@16/17 空槽判準） |
| 選角／創角／刪角 | cmd31 payload 5（slot）／cmd32 payload 41（slot+36B 筆）／cmd34 payload 5（slot）——AO 編號，與神劍相反 |
| C2S 內層（cmd50） | 66 opcode 100~177（有 176、無 171）；聊天 100（外層 12+len）、移動 101（16）、攻擊 102（12）、買 106/賣 107（12+4n） |
| S2C 內層（cmd51） | 114 opcode（含 0/1/51；200~365 有效 111，多 364/365）；210 payload 888、211 784、212 84、213 24、214 52、220 20+len、221 4+8n、232 12 |
| Game port | 2010【弱推斷保留，未實測】 |
| 出生圖 | 休息區 Map01 (100,100)【骨架推斷，出生圖未確認；校園新手區 Map03 為候選】 |

## 啟動

```sh
cd fho-lib
dotnet <NeolithSharp>/neolith-sharp.dll -f config.fho
# 或 dist 二進位：<NeolithSharp>/dist/linux-x64/neolith-sharp -f config.fho
# [fho] login :11041 game :2010 (SQLite /data/fho.db)
# [fho] www http://127.0.0.1:18084/ (wsproxy :5995)
python3 tools/fho_client_e2e.py   # 模擬 client 全流程（TCP）
python3 tools/fho_ws_e2e.py       # www/WS 全流程（HTTP+wsproxy）
python3 tools/convert_fho_assets.py --out www/assets  # 重產資產（只讀 client，不執行 exe）
python3 tools/convert_fho_sprites.py  # 重產 sprite 真幀（www/assets/sprites/ + sprite_manifest.json）
```

env：FHO_LOGIN_PORT / FHO_GAME_PORT / FHO_PUBLIC_IP /
FHO_WWW_PORT（預設 18084，0 停用）/ FHO_WS_PORT（預設 5995，
0 停用）/ FHO_AUTOREGISTER=1（測試自動註冊，預設關）。

## www client（瀏覽器免端）

1. 啟動 server（同上，www/wsproxy 預設開啟）。
2. 瀏覽器開 <http://127.0.0.1:18084/>，預填 hero/secret，
   登入→選伺服器（新宿區）→角色列表（可創角 cmd32/刪角 cmd34）→
   選角 cmd31 進圖（出生圖休息區【骨架推斷】，出生 100,100）。
3. 操作：點格子或方向鍵/WASD 移動、點怪物攻擊、點 NPC
   對話、聊天框 Enter 送出；sprite 真幀（.cd 幀表切分，
   `assets/sprite_manifest.json` 97 張/14,566 幀：玩家
   body2+head1 八向站/走、怪物 72 張依 def_id、NPC 21 張
   依 def_id 四向播幀，PNG 懶載入；未對映/未載入/全透明
   fallback 色點）、名稱與 HP 條、地圖 assets/map1.png+json、
   登入背景 assets/loginbg.png（LoginBG4_800 巫女裝，800×600）。
   背包/裝備/技能/勢力為骨架面板。def_id 公式【推斷】
   def=族基底(A0/B49/C99/D149)+編號（cache 值 1..14/
   50..76/100..119 段長恰等於 A/B/C 檔數 14/27/20，
   地圖語意佐證；D 150..160 外推、NPC def=編號推斷）。
4. 區網開啟：server 設 `FHO_PUBLIC_IP=<區網IP>`，並以該 IP
   開頁（wsproxy 白名單 127.0.0.1/localhost/FHO_PUBLIC_IP
   × login/game 實際 port）。port 覆寫時頁面可用
   `?ws=<ws_port>&loginPort=<login_port>` 指定。

## 內容種子（萃取來源）

- 地圖名 21 張：`Message.cat` 地圖名段（GM房間/休息區/低窪區/
  校園新手區/公園區/商業區/住宅區/後山/原宿區/女子學院/
  中華城/北神社及夜版），見 `data/seed.json`。
- NPC：販賣機/體力販賣機/醫療販賣機/陣營登錄機
  （`NPCClientData.cat` 766 段對話命名；名稱/座標不在
  client，座標【推斷種子】）；種子怪物：屍體怪1/屍體怪2
  （def105/106=M_C006/M_C007 貼圖名，def 公式【推斷】見上；
  MonsterCache 462 條目值 1..119；HP/exp/掉落【推斷】）。
  content.json 怪物名已改為 def 對應貼圖名（與 sprite
  label 對齊，含 name_big5_hex 下發）。
- 物品/技能樣本：`Item.ctn`（有名 4,308，沙士/西打/可樂…）、
  `Skill.ctn`（有名 128，劍道技巧/拳擊技巧…），
  見 `data/seed.json`、`data/fho_data.json`；
  技能格數/cap【佔位推斷】（`Skill.dat` 256×216B 未解析）。
- 販賣機商店：`NPCClientData.cat` 體力販賣機對話種子，
  價格推斷，貨幣金錢（金幣為商城幣、另計，`Message.cat`）。
- 陣營：市民陣營/邪惡陣營、市民階級新市民→市長
  （語彙萃取自 `Message.cat`，門檻【推斷】）；
  公會登錄（收集 50 本「環保概念」）、市長信物待後批。

## 誠實保留

真 client 未實測（未執行原版 exe、無抓包）；Game port 2010 為
弱推斷；狀態訊息碼逐項語意、角色筆欄位語意（level@20 為骨架
填位）、210/211 擴充區（888/784 中骨架補零部分，name@8、
x/y@96/98 沿 mori 骨架偏移【推斷】）、C2S 176 與 S2C 364/365
及未量項語意、cmd33 長度皆未驗證；cmd38/39 結果訊息語意、
分頁摘要 op246/265/266 與地面物品 op280 形狀仍為骨架推斷
（與實測推進量 246=4、265/266=4+4n 不符，待後批校準）；
www client 瀏覽器未實測（JS 語法檢查 + WS e2e 驗證協定面）；
出生圖/座標、NPC 名稱與座標、blk 格值 2/3/4 語意未解析；
sprite def_id 公式/NPC def/方向列序為推斷（目測合成驗證，
未經真 client 校準），M_B021..023 txb 僅單層部件 stand
循環閃爍、npc_021 原圖全黑 fallback 色點、MC_* 變色版
70 張未轉；HP/MP 與怪物 HP server 未下發
（www 顯示骨架預設/只畫框）；Patch server（11043）未做；伺服器列表名稱「新宿區」以
utf-8 下發（真 client 預期 Big5 未校準，www 可讀）。

## 內容深化（2026-12-26）

`tools/build_content.py` 可重跑產 `data/content.json`：NPC 對話
766 段事件鏈（市政27/公會13/商店165/任務23/一般528 等分類推斷，
`/dialogue id`）、物品 4,308 五商店全表（`/shops`、`/buyitem id`，
價格推斷）、技能 128（slots=Skill.dat header byte3【推斷】）、
怪物 892 隻 18 圖分佈（MonsterCache 462 條目，座標推斷 blk 真格，
AOI 依地圖）。公會：收集 50 本環保概念登記（`/guild deposit`、
`/guild create 名稱`）；市政：市民階級、菁英推薦函（`/city comm`）、
秘書長 lv60+9推薦函/副市長 lv70+1000萬/市長四天王信物申請
（`/city apply`，條件依對話原文）、市長稅率 5-9/領稅收
（`/city tax|gold|showgold`）。推導文件見
`../內容推導補充-論壇官方.md`。
