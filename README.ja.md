# Game Mod Doctor

[English](README.md) | [简体中文](README.zh-CN.md) | **日本語** | [한국어](README.ko.md)

**Google Antigravity**（および [Agent Skills](https://agentskills.io/) オープン標準）向けのゲーム Mod トラブルシューティング・依存関係解決・可逆トランザクション修復・オフライン静的マルウェア検査スキルです。**Python 3.13+ の標準ライブラリのみ**で動作し、外部パッケージは不要です。

## 主な機能

- **読み取り専用の証跡・依存関係診断（`discover`, `scan`）**
  - 複数の Steam ライブラリ（別ドライブの Workshop フォールバックを含む）およびリダイレクトされた Windows「ドキュメント」フォルダを自動検出。
  - ダウンロード済み・インストール済み・設定上の有効状態・起動ログ上の実読み込みを分離して判定し、前提 Mod 欠落、無効化依存、バージョン不一致、重複 ID、循環依存、初回致命的エラーを特定します。
- **可逆トランザクション修復とロールバック（`plan`, `apply`, `history`, `restore`, `bisect`, `record`）**
  - すべての設定変更は `plan` のダイジェスト確認（`apply --confirm <digest>`）を必須とし、起動中のゲーム／Mod マネージャー検知、事前・事後のハッシュ検証、`%LOCALAPPDATA%\GameModDoctor` へのジャーナル保存により、いつでも安全に復元できます。
  - 依存関係を保った二分探索グループ生成（`bisect`）および複数回の試行履歴比較（`record` / `history`）に対応。
- **オフライン静的マルウェア／トロイの木馬監査（`audit`, `scan --audit`）**
  - 完全読み取り専用：検査対象を実行・インポート・自動削除せず、シンボリックリンク／ジャンクションを回避し、ファイルサイズ上限と Zip Bomb 対策を備えます。
  - 二重拡張子偽装、画像・テキスト内に偽装された `MZ`/`PE` ヘッダ、PE/.NET アセンブリ（ASCII/UTF-8 および UTF-16LE `#US` 文字列ヒープ）、`.zip` / `.jar`（`.class` 定数）/ `.tmod`（内蔵 `.dll`）内の埋め込みペイロード、Lua/Shell スクリプト、Noita のサンドボックス解除フラグを静的解析します。
  - 深刻度別（`critical` / `high` / `medium` / `info`）にサニタイズ済み証跡、SHA-256、VirusTotal ハッシュ照会用 URL を出力します（ローカルファイルは一切アップロードしません）。
- **非破壊の独立互換パッチ生成（`--patch`, `export-patch`）**
  - バニラや元 Mod を書き換えずに、Barotrauma 用アイテム XML マージパッチおよび Stardew Valley Content Patcher 2.x 独立パックを生成できます。

## 対応ゲーム

### 専用アダプター（15 タイトル）

| ゲーム | AppID | モード | 主な対応内容 |
| --- | --- | --- | --- |
| **Barotrauma** | `602960` | 読取 + 可逆書込 | `config_player.xml` の通常パッケージ並び替え・有効化切替・アイテム XML パッチ |
| **Kenshi** | `233860` | 読取 + 可逆書込 | `data/mods.cfg` の順序調整・有効化切替 |
| **Slay the Spire 2** | `2868840` | 読取 + 可逆書込 | Steam アカウント別 `settings.save`、マスタースイッチ、依存関係・Godot ログ検査 |
| **Stardew Valley** | `413150` | 読取 + 可逆切替 | SMAPI `manifest.json`、ドット接頭辞による有効切替（Vortex 管理ディレクトリ保護）、Content Patcher 出力 |
| **tModLoader** | `1281930` | 読取 + 可逆切替 | 標準ライブラリによる `.tmod` バイナリ `Info` 依存解析、複数バージョン Workshop 選択、`enabled.json` |
| **Slay the Spire** | `646570` | 読取 + 可逆書込 | ModTheSpire `mod_lists.json` プロファイル、`.jar` 内 `ModTheSpire.json` 依存解決 |
| **Project Zomboid** | `108600` | 読取 + 可逆書込 | Build 41 / Build 42 `mod.info` 両対応、`default.txt` およびセーブ `mods.txt` の `mods { ... }` ブロック安全更新 |
| **The Binding of Isaac: Rebirth** | `250900` | 読取 + 可逆切替 | `metadata.xml`、Repentance 系 `options.ini` の `EnableMods` 確認、`disable.it` のトランザクション切替 |
| **Noita** | `881100` | 読取 + 可逆書込 | `mod.xml` / `mod_id.txt` / `compatibility.xml`、スロット別 `mod_config.xml` の順序・切替 |
| **Darkest Dungeon** | `262060` | 読み取り専用診断 | `project.xml`、アセット競合確認、バイナリセーブ保護 |
| **Elin** | `2135150` | 読み取り専用診断 | `package.xml` の `loadPriority`、`loadorder.txt`、BepInEx・Unity ログ解析 |
| **Don't Starve Together** | `322330` | 読み取り専用診断 | `modinfo.lua` の静的字句解析、`Master`/`Caves` 間 `modoverrides.lua` 不整合チェック |
| **Stellaris** | `281990` | 読み取り専用診断 | `dlc_load.json` と `.mod` の実体欠損（ゴーストパス）検出、下位優先順序、`replace_path` 競合 |
| **VPet Simulator** | `1920960` | 読み取り専用診断 | `info.lps`・`Setting.lps`（`onmod` / `passmod`）、未許可コード DLL 警告 |
| **Probably Stolen** | `4348910` | 読み取り専用診断 | ネイティブ Unity `manifest.xml`、`<Prerequisites>`、`<Assemblies>` DLL 整合・同名衝突、`<Capabilities>` 権限、`[ModLoader]`/`[ModSteamGuard]` ログ |

### 強化版汎用モード（`generic`）
- 上記以外の Steam／カスタム導入ゲームに対しても、`BepInEx`（`doorstop_config.ini` 経由の Workshop 版を含む）、`MelonLoader`、`info.ini`、`manifest.json`、`mod.xml`、`workshop.json` および主要ログを読み取り専用で解析します。

## インストール（Google Antigravity）

### グローバルスキル（推奨）

```powershell
git clone https://github.com/kannazuki114/game-mod-doctor.git "$env:USERPROFILE\.gemini\config\skills\game-mod-doctor"
```

次のターンから `~/.gemini/config/skills/game-mod-doctor/SKILL.md` が自動的に読み込まれます（Antigravity App / CLI / IDE 共通）。自然言語での依頼または `/game-mod-doctor` で呼び出せます。

### ワークスペーススキル
特定リポジトリのみで使用する場合は、`<workspace-root>/.agents/skills/game-mod-doctor/` に配置してください。

## クイックスタート（Windows PowerShell）

**Windows** と **Python 3.13+**（`py -3`）が必要です。スキルディレクトリへ `__pycache__` を生成しないよう、常に `-B` を付与してください。

```powershell
$doctor = Join-Path $env:USERPROFILE '.gemini\config\skills\game-mod-doctor\scripts\doctor.py'

# 1. インストール済み Steam ゲームの検出
py -3 -B $doctor discover

# 2. 読み取り専用スキャン（依存・ロード順・最新ログの診断）
py -3 -B $doctor scan --game 'tmodloader'

# 3. オフライン静的ウイルス監査（導入済みゲーム／導入前アーカイブ）
py -3 -B $doctor audit --game 'sts'
py -3 -B $doctor audit --path 'D:\Downloads\new-mod.zip'

# 4. 可逆変更のプレビュー・適用と履歴確認
$preview = py -3 -B $doctor plan --game 'kenshi' --before 'Base.mod' 'Patch.mod' | ConvertFrom-Json
if ($LASTEXITCODE -eq 0) {
    py -3 -B $doctor apply --game 'kenshi' --before 'Base.mod' 'Patch.mod' --confirm $preview.digest
}
py -3 -B $doctor history --game 'kenshi'
```

## ディレクトリ構成

```text
game-mod-doctor/
├── SKILL.md                  # Antigravity メインスキル定義
├── references/
│   ├── diagnosis.md          # 診断・ログ解析・ローカルルール指針
│   ├── repair.md             # 可逆修復・ロールバック・二分探索手順
│   ├── security.md           # 静的マルウェア監査・ハッシュ照会・逆アセンブル連携指針
│   └── games/                # 15 タイトル別リファレンス
└── scripts/
    ├── doctor.py             # CLI エントリポイント（UTF-8 JSON 出力）
    ├── discovery.py          # マルチライブラリ Steam / Windows フォルダ検出
    ├── diagnostics.py        # 依存・バージョン・重複・アセット競合検査
    ├── load_order.py         # 安定トポロジカルソート・二分探索閉包
    ├── logs.py               # 有界・機密マスク対応ログ解析
    ├── security.py           # オフライン静的セキュリティ監査エンジン
    ├── recovery.py           # ハッシュ検証付きトランザクション適用・復元
    ├── patches.py            # 独立 XML / Content Patcher パッチ生成
    ├── knowledge.py          # バージョン紐付けルール・履歴管理
    ├── models.py             # 共通データモデル
    └── adapters/             # 15 ゲーム専用アダプター + 汎用アダプター
```

## 安全性とプライバシー

- **デフォルト読み取り専用**：`discover`、`scan`、`audit` は設定やセーブデータを一切書き換えません。
- **サイレント変更の禁止**：`apply` は `plan` の最新ダイジェスト一致・プロセス停止確認・ファイル指紋検証を通過した場合のみ実行されます。
- **完全オフライン・非送信**：静的監査でローカルファイル、ログ、Steam ID を外部サービスへアップロードすることはありません。
