> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](README.en.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](AGENTS.md)

# SatisfactoryAI

**Satisfactory 1.2+ をバックグラウンド純粋APIで制御するための、階層型 Neuro-Symbolic 実行・プランニングレイヤー & BYO-LLM SDK** です。

ご自身の LLM アーキテクチャ（OpenAI、Anthropic Claude、Gemini、Ollama/vLLM、LangGraph、CrewAI、AutoGen、マルチエージェント、RL など）をそのまま維持しながら、**決定論的な生産チェーン数理プランナー + 3D 衝突回避レイアウトコンパイラ + セーブ保護付き無干渉ゲームブリッジ（FRM + SatisfactoryMCP）**をプラグイン層として組み込めます。

---

## 🤖 お使いの LLM エージェントに丸投げしてデプロイする (1-Prompt Deploy)

Claude Code / Codex / Cursor / Antigravity / Devin などのコーディングエージェントに以下のプロンプトをそのまま渡すだけで、環境構築・検証・独自 LLM への組み込みまで自律的に進められます。

```text
このリポジトリの AGENTS.md と docs/DEPLOYMENT.md、docs/LLM_INTEGRATION.md を読んで、
1) Python 環境のセットアップとオフラインテスト（pytest / custom_llm_integration.py）を実行し、
2) ローカルに Satisfactory がある場合は `satisfactory-ai doctor` の結果に応じて Mod 導入と `live-test` まで確認し、
3) SatisfactoryToolkit を使って私の既存 LLM エージェントにツールとして組み込んでください。
```

---

## 主な特徴

1. **BYO-LLM プラグイン SDK (`SatisfactoryToolkit`)**
   - `openai_tool_schemas()`（OpenAI / Ollama / vLLM）、`anthropic_tool_schemas()`（Claude）、`callable_tools()`（LangGraph / CrewAI / AutoGen / Google GenAI）、`invoke_tool()`（例外を送出せず常に `{"ok": bool, ...}` JSON を返す安全なディスパッチャ）を提供
   - 内蔵オーケストレータ（`SatisfactoryAgent`）の `StrategicPlanner` プロトコルだけを差し替えて独自の推論頭脳を接続可能
2. **Sim-to-Real 同一インターフェース (`create_bridge`)**
   - `"mock"`（高速オフラインシミュレータ）と `"mcp"`（実ゲーム Satisfactory 1.2+ 純粋 HTTP API、レイテンシ 5〜30 ms）を **コード1行** で切り替え
3. **決定論的シンボリックプランナー (`planners/`)**
   - `ProductionChainPlanner`: レシピ DAG 逆算、共有中間材の需要合算、機械台数・アンダークロック率・消費電力(MW)・BOM 算出
   - `SpatialLayoutPlanner`: 3D AABB 衝突検査、スプリッター/マージャー・マニホールド自動合成、電柱 Mk.1（最大4接続）デイジーチェーン配線設計
   - `GridPathfinder`: 既存設備の障害物を回避する 2.5D A* 経路探索
4. **別 PC でも 5 分デプロイ & 無干渉セーフティガード (`deploy.py`, `save_guard.py`)**
   - Steam カスタムドライブ（`libraryfolders.vdf` 解析）および Epic Games Store を自動検出、`satisfactory-ai doctor` / `satisfactory-ai setup-mods` によるワンクリック Mod 導入
   - どの PC でも既存のユーザーセーブ・ブループリントを自動検出し、実行中の誤アクセスを遮断 + 実行前後の SHA-256 改ざん検証を実施
   - **OS キーボード・マウス・ウィンドウフォーカスの奪取ゼロ**（`allow_os_input=False`、最小化バックグラウンド API 操作）

---

## 10行で独自 LLM に組み込む

```python
from satisfactory_ai import SatisfactoryToolkit

# オフライン開発は "mock"、実ゲーム (FRM + SatisfactoryMCP) 接続は "mcp" に1行変更するだけ
kit = SatisfactoryToolkit.from_mode("mock")

# 1) お使いの LLM フレームワーク向けツール定義を取得
openai_tools = kit.openai_tool_schemas()        # OpenAI / Ollama / vLLM
claude_tools = kit.anthropic_tool_schemas()     # Anthropic Claude
python_tools = kit.callable_tools()             # LangGraph / CrewAI / AutoGen / Google GenAI

# 2) LLM からのツール呼び出しを実行 (常に JSON シリアライズ可能な {"ok": bool, ...} を返却)
summary = kit.invoke_tool("get_world_summary", {"max_nearest_nodes": 5})
plan = kit.invoke_tool("plan_production_chain", {"item_id": "iron_plate", "rate_per_min": 20.0})
```

全4パターンの統合例（Tool-Calling / カスタム `StrategicPlanner` 注入 / 低レベルプランナー直接利用 / 非 Python CLI・HTTP 連携）は [カスタム LLM 連携ガイド (`docs/LLM_INTEGRATION.md`)](docs/LLM_INTEGRATION.md) および実行可能な [examples/custom_llm_integration.py](examples/custom_llm_integration.py) をご覧ください。

---

## クイックスタート (別 PC デプロイ)

```powershell
# 1. 依存関係インストール & .env 作成
uv sync --extra dev
Copy-Item .env.example .env

# 2. オフライン動作確認 & BYO-LLM デモ (ゲーム未インストール環境・Linux/macOS/WSL2 でも動作)
uv run satisfactory-ai plan --item smart_plating --rate 2.0 --json
uv run satisfactory-ai simulate --goal phase1_project_assembly
uv run python examples/custom_llm_integration.py

# 3. ローカル PC 診断 (Steam/Epic 自動検出・Mod 導入状況・保護対象セーブ一覧を確認)
uv run satisfactory-ai doctor

# 4. 必須 Mod 3種を自動導入 (SML + FicsitRemoteMonitoring + SatisfactoryMCP)
uv run satisfactory-ai setup-mods

# 5. バックグラウンド無干渉での実ゲーム API 操作 & ノーチート Tier 1 監査 & セーブ SHA-256 整合性検証
uv run satisfactory-ai live-test
uv run satisfactory-ai tier1-verify
```

---

## 🔧 Phase 2b カスタム C++ プラグイン引き継ぎ仕様（エンディング Phase 5 全設備網羅版）

現在の実ゲーム検証（`uv run satisfactory-ai tier1-verify`、`SatisfactoryMCP v1.2.0` + `FRM 1.5.6`、OS 入力奪取ゼロ・チート完全禁止）により、以下が実証されています：
- **オフライン物理シミュレータ**: Tier 1 全 3 種マイルストーン・ゼノ・ザッパー戦闘・低体力戦術撤退・脅威回避 A\*・軌道エレベータ Phase 1 まで **チートゼロで 100% 完走**（`pytest` 21/21 通過）。
- **実ゲームバックグラウンド API**: 建設・ベルト・送電線・レシピ・採掘機ノード紐付け・敵レーダー(`/getCreatures`)・在庫監視(`/getStorageInv`)は 5〜30 ms で稼働。ただし **OS 入力なし・チートなしで Tier 0 → Phase 5 エンディングまで自力完走するには、SML 3.12 C++ プラグイン（`ksooad/satisfactory-mcp` MIT フォーク）への 18 RPC 拡張**（流体パイプ `UFGPipeConnectionComponentBase`・垂直リフト・窒素ガス井・代替レシピ・スマートスプリッター・ヒューズ復旧・5 部位装備/防護服・MAM・列車/ドローン・HUB/軌道エレベータ発射等）が必要です。

ビルド環境（VS 2022 + CSS Unreal Engine 5.6、約 45〜65 GB）を持つマシンでの引き継ぎ開発に向け、全 115 NativeClass 監査結果と C++ 実装ブループリントを **[Phase 2b C++ プラグイン引き継ぎ仕様書 (`docs/PHASE2B_PLUGIN_SPEC.md`)](docs/PHASE2B_PLUGIN_SPEC.md)** に完全整理しています。

Steam カスタムドライブ・Epic Games 対応や、Windows ゲーム PC + Linux/WSL2 GPU サーバーの SSH トンネル分離構成については [デプロイガイド (`docs/DEPLOYMENT.md`)](docs/DEPLOYMENT.md) を参照してください。

---

## ディレクトリ構成

```text
SatisfactoryAI/
├── AGENTS.md                         # 外部 LLM / コーディングエージェント向け自律デプロイ手順書
├── README.md                         # 日本語ドキュメントトップ (デフォルト)
├── README.en.md                      # 英語ドキュメントトップ (English Option)
├── data/
│   └── satisfactory_v1_core.json     # Satisfactory アイテム/レシピ/建物/マイルストーンカタログ
├── docs/                             # 日本語ドキュメント (デフォルト)
│   ├── DEPLOYMENT.md                 # 別 PC デプロイ・ワンクリック Mod 導入・SSH トンネルガイド
│   ├── LLM_INTEGRATION.md            # 独自 LLM アーキテクチャ統合ガイド (4パターン + 12ツール仕様)
│   ├── ARCHITECTURE.md               # 5層 Neuro-Symbolic アーキテクチャ詳細
│   ├── BRIDGE_PROTOCOL.md            # FRM / SatisfactoryMCP / SML RPC プロトコル仕様
│   ├── ROADMAP.md                    # 開発ロードマップ
│   └── en/                           # 英語ドキュメント (English Option)
├── examples/
│   └── custom_llm_integration.py     # API キー不要で即実行できる BYO-LLM 統合デモ
├── src/satisfactory_ai/
│   ├── kit.py                        # SatisfactoryToolkit (OpenAI/Anthropic/Callable ファサード)
│   ├── deploy.py                     # Steam/Epic 自動検出・doctor 診断・ficsit-cli Mod 自動導入
│   ├── live_test.py                  # バックグラウンド無干渉ライブ API & セーブ保護検証ランナー
│   ├── config.py                     # .env ベース設定ローダー
│   ├── cli.py                        # `satisfactory-ai` CLI
│   ├── domain/                       # 3D 空間演算 (spatial)・エンティティ・カタログ
│   ├── bridge/                       # GameBridge, create_bridge(), Mock, FRM, MCP, SaveFileGuard
│   ├── planners/                     # 生産 DAG・3D マニホールド配置・2.5D A* 経路探索
│   ├── skills/                       # 採集/手作業ブートストラップ・発電所増設・工場建設・マイルストーン
│   └── agent/                        # エピソードメモリ・StrategicPlanner・オーケストレータ
└── tests/                            # ユニットテスト・デプロイ/SDK テスト・Phase 1 E2E テスト
```

---

## テスト & Lint

```powershell
uv run pytest -v
uv run ruff check src tests examples
```

---

## 詳細ドキュメント

- 🤖 [LLM エージェント向け自律デプロイ・統合プレイブック (`AGENTS.md`)](AGENTS.md)
- 🔧 [Phase 2b C++ プラグイン引き継ぎ仕様書 — エンディング Phase 5 全設備対応 (`docs/PHASE2B_PLUGIN_SPEC.md`)](docs/PHASE2B_PLUGIN_SPEC.md) | [English](docs/en/PHASE2B_PLUGIN_SPEC.md)
- 🚀 [別 PC デプロイ & リモート運用ガイド (`docs/DEPLOYMENT.md`)](docs/DEPLOYMENT.md) | [English](docs/en/DEPLOYMENT.md)
- 🧠 [独自 LLM アーキテクチャ統合ガイド (`docs/LLM_INTEGRATION.md`)](docs/LLM_INTEGRATION.md) | [English](docs/en/LLM_INTEGRATION.md)
- 🏗️ [システムアーキテクチャ詳細 (`docs/ARCHITECTURE.md`)](docs/ARCHITECTURE.md) | [English](docs/en/ARCHITECTURE.md)
- 🔌 [ブリッジプロトコル仕様 (`docs/BRIDGE_PROTOCOL.md`)](docs/BRIDGE_PROTOCOL.md) | [English](docs/en/BRIDGE_PROTOCOL.md)
- 🗺️ [開発ロードマップ (`docs/ROADMAP.md`)](docs/ROADMAP.md) | [English](docs/en/ROADMAP.md)
