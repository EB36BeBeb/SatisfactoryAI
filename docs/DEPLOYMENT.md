> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](en/DEPLOYMENT.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](../AGENTS.md)

# SatisfactoryAI 別 PC デプロイガイド (Cross-PC Deployment)

このドキュメントでは、**別の Windows PC** または **Windows ゲーム PC + リモート GPU/LLM サーバー（Linux / WSL2）の分離構成**に `SatisfactoryAI` を導入し、既存ユーザーセーブを一切傷つけずに安全に稼働させる手順を解説します。

> 🤖 **LLM エージェントで自動セットアップする場合**: リポジトリ直下の [AGENTS.md](../AGENTS.md) にエージェントがそのまま実行できる分岐手順書がまとまっています。

---

## 1. 動作要件

| 項目 | 要件 | 備考 |
| --- | --- | --- |
| **OS (ゲームホスト)** | Windows 10 / 11 (64-bit) | Mock シミュレータ・プランナーのみの利用は Linux / macOS / WSL2 でも動作 |
| **Satisfactory** | 1.2+ (Steam または Epic Games Store) | Steam カスタムドライブおよび EGS 実行ファイルを自動検出 |
| **Python** | Python 3.11 以上 | `uv` 利用時は自動管理可能 |
| **パッケージマネージャ** | `uv`（推奨）または `pip` | PowerShell: `irm https://astral.sh/uv/install.ps1 \| iex` |
| **必須 Mod** | `SML`, `FicsitRemoteMonitoring (FRM)`, `SatisfactoryMCP` | `satisfactory-ai setup-mods` で一括自動導入 |

---

## 2. 別 PC での 5 分セットアップ (Turnkey Quickstart)

### 2-1. クローンと Python 環境同期

```powershell
git clone https://github.com/EB36BeBeb/SatisfactoryAI.git
cd SatisfactoryAI

# uv で仮想環境 (.venv) と依存パッケージを構築
uv sync --extra dev

# 環境変数テンプレートをコピー
Copy-Item .env.example .env
```

> `uv` を使わず標準 `pip` で入れる場合:
> ```powershell
> python -m venv .venv
> .\.venv\Scripts\Activate.ps1
> pip install -e ".[dev]"
> ```

### 2-2. オフライン動作確認 (ゲーム未導入・未起動でも実行可能)

```powershell
# 1) カタログ確認
uv run satisfactory-ai catalog

# 2) 生産チェーン & 3D ブループリントの JSON 出力確認
uv run satisfactory-ai plan --item smart_plating --rate 2.0 --json

# 3) オフライン Mock シミュレータによる Phase 1 自律クリア検証
uv run satisfactory-ai simulate --goal phase1_project_assembly

# 4) BYO-LLM 統合デモ (API キー不要)
uv run python examples/custom_llm_integration.py
```

### 2-3. ローカル PC 診断 (`doctor`)

```powershell
uv run satisfactory-ai doctor
```

`doctor` はゲームフォルダを一切変更せず、以下を JSON で診断します。
- `game_install`: Steam（`libraryfolders.vdf` 解析 + 全ドライブ走査）および Epic Games Store のインストールパス自動検出結果
- `mods`: `SML`、`FicsitRemoteMonitoring`、`SatisfactoryMCP` の導入状態および `mcp_token.txt` の有無
- `save_guard`: `%LOCALAPPDATA%\FactoryGame\Saved\SaveGames` 内の保護対象ファイル数と自動抽出された既存セッション名一覧
- `ready_for_live_api`: ライブ API 実行の準備完了フラグ

> ゲームが非標準パスにある場合は `.env` に指定するか `--game-dir` を渡してください。
> ```dotenv
> SATISFACTORY_GAME_DIR=D:\Games\Satisfactory
> ```
> ```powershell
> uv run satisfactory-ai doctor --game-dir "D:\Games\Satisfactory"
> ```

### 2-4. 必須 Mod のワンクリック自動導入 (`setup-mods`)

```powershell
uv run satisfactory-ai setup-mods
```

自動的に以下を実行します。
1. `tools/ficsit.exe` が無い場合、GitHub 最新リリースから `ficsit-cli` をダウンロード
2. 検出されたゲームパスに `SatisfactoryAI` 専用プロファイルを作成
3. **SML + FicsitRemoteMonitoring + SatisfactoryMCP** の 3 Mod を自動インストール

> **補足**: `SatisfactoryMCP` の認証トークン（`mcp_token.txt`）は Mod を有効にした状態で**ゲームを1回以上起動**すると `FactoryGame\Mods\SatisfactoryMCP\` 配下に自動生成されます。

### 2-5. バックグラウンド無干渉での実ゲーム API テスト (`live-test`)

起動中の Satisfactory があれば保存して終了した上で実行します。

```powershell
uv run satisfactory-ai live-test
```

このコマンドは**キーボード・マウス・ウィンドウフォーカスを一切奪わず（100% バックグラウンド）**に以下を検証します。
1. `%LOCALAPPDATA%\FactoryGame\Saved\SaveGames` 内の既存セーブ・ブループリント全ファイルを SHA-256 ハッシュロック（`runs/save_guard_manifest.json`）
2. `GameUserSettings.ini` をバックアップし FRM HTTP 自動起動を一時有効化 → 終了時に元バイト列を完全復元
3. 隔離されたサンドボックスセッション（`SatisfactoryAI_Sandbox`）で最小化（`SW_SHOWMINNOACTIVE`）起動
4. FRM（`127.0.0.1:8080`）+ SatisfactoryMCP（`127.0.0.1:8898/mcp`）の往復 API テスト:
   - キャラクター 40m API 移動（`teleport_player`）+ FRM 座標クロス検証
   - 製錬機建設（`build`）+ レシピ設定（`set_recipe`）+ 電柱建設 + 送電線接続（`wire`）+ コンベアベルト接続（`build_belt`）+ 解体（`dismantle`）
5. 一時サンドボックスセーブを削除し、既存セーブ全ファイルの SHA-256 整合性を再検証（`runs/live_connection_report.json`）

---

## 3. セーブ保護と無干渉セーフティ機構

1. **動的保護セッションの自動発見 (`SaveFileGuard.discover_protected_sessions`)**
   - `%LOCALAPPDATA%\FactoryGame\Saved\SaveGames` 配下の全 `.sav` ファイル（オートセーブ・日時サフィックス除去済み）および `blueprints/<セッション名>` を自動的に保護リストへ登録します。
   - 追加で保護したいセッション名があれば `.env` でカンマ区切り指定できます。
     ```dotenv
     SATISFACTORY_PROTECTED_SESSIONS=MyMainFactory,CoopWorld
     ```
2. **ランタイム強制停止**
   - `FrmLiveGameBridge` / `McpLiveGameBridge` は `get_world_snapshot()` 実行時にアクティブセッション名が保護リストと一致すると即座に `RuntimeError` を送出し、すべての書き込み操作を遮断します。
3. **OS 入力ハイジャックの完全無効化**
   - `FrmLiveGameBridge(allow_os_input=False)` がデフォルトであり、すべての移動・建設・配線は純粋 HTTP JSON-RPC（`SatisfactoryMCP`）のみで行います。

---

## 4. 分離デプロイ構成 (Windows ゲーム PC + リモート LLM / GPU サーバー)

Linux / WSL2 / コンテナ上の GPU サーバーで独自 LLM エージェントを動かし、**Windows ゲーム PC 上の Satisfactory だけを安全にリモート制御**できます。

```mermaid
flowchart LR
    subgraph Remote["Linux / macOS / WSL2 / GPU Server"]
        LLM["Your Custom LLM Architecture"]
        SDK["SatisfactoryAI (SatisfactoryToolkit)"]
        LLM <--> SDK
    end

    subgraph Tunnel["SSH Local Port Forward (127.0.0.1 維持)"]
        T1["8080 -> GamePC:8080 (FRM)"]
        T2["8898 -> GamePC:8898 (MCP)"]
    end

    subgraph WinPC["Windows Game Host PC"]
        Game["Satisfactory 1.2+ (SML)"]
        FRM["FRM HTTP :8080"]
        MCP["SatisfactoryMCP :8898"]
        Game --- FRM
        Game --- MCP
    end

    SDK --> T1 --> FRM
    SDK --> T2 --> MCP
```

### 設定手順

1. **Windows ゲーム PC 側**:
   - Satisfactory をサンドボックスセッションで起動（FRM `:8080`、SatisfactoryMCP `:8898` 稼働）。
   - `FactoryGame\Mods\SatisfactoryMCP\...\mcp_token.txt` の中身をコピーします。
   - **セキュリティ推奨**: 8080/8898 ポートは外部公開せず `127.0.0.1` バインドのまま **SSH トンネル**で転送してください。

2. **LLM サーバー側 (Linux / macOS / WSL2)**:
   ```bash
   ssh -N -L 8080:127.0.0.1:8080 -L 8898:127.0.0.1:8898 <windows-user>@<game-pc-ip>
   ```
   LLM サーバー側の `.env` を以下のように設定します:
   ```dotenv
   SATISFACTORY_BRIDGE_MODE=mcp
   SATISFACTORY_FRM_HOST=127.0.0.1
   SATISFACTORY_FRM_PORT=8080
   SATISFACTORY_MCP_HOST=127.0.0.1
   SATISFACTORY_MCP_PORT=8898
   SATISFACTORY_MCP_TOKEN=<Windows PC の mcp_token.txt の内容>
   ```
   これで `SatisfactoryToolkit.from_mode("mcp")` を呼ぶだけで、ローカルに `mcp_token.txt` が無くても即座にリモート操作できます。

---

## 5. 多言語ゲーム UI への対応 (日本語 / 英語 / 韓国語など)

- **建設 (`build`)・アイテム付与 (`give_item`)**: Unreal 内部クラス名（`Desc_SmelterMk1_C`、`Desc_IronPlate_C` 等）を最優先で指定するため、ゲームの言語設定に依存せず安定動作します。
- **レシピ設定 (`set_recipe`)**: SatisfactoryMCP v1.1.0 はゲーム UI のローカライズ表示名で部分一致検索を行います。`src/satisfactory_ai/bridge/mcp_bridge.py` の `ITEM_DISPLAY_CANDIDATES` に **日本語・英語・韓国語** が標準登録済みです（例: `鉄のインゴット`, `鉄板`, `スマート・プレート`）。他言語 UI を使う場合は候補文字列を追記してください。

---

## 6. 環境変数リファレンス (`.env`)

| 変数名 | デフォルト値 | 説明 |
| --- | --- | --- |
| `SATISFACTORY_BRIDGE_MODE` | `mock` | ブリッジ種別: `mock`（オフライン）、`mcp`（実ゲーム読み書き）、`frm`（実ゲーム読み取り専用）、`sml`（独自 TCP ソケット） |
| `SATISFACTORY_GAME_DIR` | *(自動検出)* | Satisfactory インストール先（非標準パス時に指定） |
| `SATISFACTORY_FRM_HOST` / `PORT` | `127.0.0.1` / `8080` | FicsitRemoteMonitoring HTTP API 接続先 |
| `SATISFACTORY_MCP_HOST` / `PORT` | `127.0.0.1` / `8898` | SatisfactoryMCP JSON-RPC 接続先 |
| `SATISFACTORY_MCP_TOKEN` | *(自動探索)* | `mcp_token.txt` の手動上書き（リモート・コンテナ構成で必須） |
| `SATISFACTORY_PROTECTED_SESSIONS` | *(自動探索)* | 追加で保護するセーブセッション名（カンマ区切り） |
| `SATISFACTORY_LLM_PROVIDER` | `heuristic` | 内蔵 CLI `simulate` 用プランナー（`heuristic` / `openai_compatible`） |

---

## 7. トラブルシューティング

| 症状 | 原因 | 対処法 |
| --- | --- | --- |
| `Could not auto-detect Satisfactory installation` | 非標準パスにインストールされている | `.env` に `SATISFACTORY_GAME_DIR=<パス>` を設定し `satisfactory-ai doctor` を再実行 |
| `mcp_token.txt not found` | Mod 導入後にゲーム未起動、またはリモート環境 | ローカルは `live-test` またはゲームを1回起動。リモートは `.env` に `SATISFACTORY_MCP_TOKEN` を設定 |
| `Satisfactory is already running` | 既存セッション保護のため `live-test` が安全停止 | 既存ゲームを保存終了してから再実行（既にサンドボックス起動中なら `SatisfactoryToolkit.from_mode("mcp")` で直接接続） |
| `ABORT: Protected session ... detected` | 既存の個人セーブが開かれた状態で API が呼ばれた | セーフティ機構が正常作動しています。専用のサンドボックスセッションに切り替えてください |
| FRM (`127.0.0.1:8080`) 無応答 | 手動起動時に FRM Web サーバーが停止している | ゲーム内チャットで `/frm http start` を実行、または Mod 設定で `Autostart` を有効化 |
| `ConnectionRefusedError` (リモート構成) | SSH トンネル未確立またはポート不一致 | `ssh -N -L 8080:127.0.0.1:8080 -L 8898:127.0.0.1:8898 ...` の稼働を確認 |
