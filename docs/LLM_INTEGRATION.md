> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](en/LLM_INTEGRATION.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](../AGENTS.md)

# 独自 LLM アーキテクチャ統合ガイド (BYO-LLM Integration)

`SatisfactoryAI` は特定の LLM ベンダーやエージェントフレームワークに依存しない **Neuro-Symbolic 実行・プランニングレイヤー** として設計されています。

開発者は **独自の LLM アーキテクチャ**（マルチエージェント、ReAct、ツリー探索、LangGraph、CrewAI、AutoGen、Claude、GPT、Gemini、ローカル Ollama/vLLM、強化学習ポリシーなど）をそのまま維持しつつ、本リポジトリの **決定論的工場数理プランナー + 3D 衝突回避レイアウトコンパイラ + セーブ保護ブリッジ** だけをプラグイン層として差し込めます。

---

## 1. アーキテクチャ境界: 何を自作し、何をこのレイヤーに任せるか

```mermaid
flowchart TB
    subgraph UserBrain["Your Custom LLM Architecture (ご自身の開発領域)"]
        direction LR
        Policy["戦略判断 / 長期計画 / メモリ / マルチエージェント協調\n(OpenAI · Anthropic · Gemini · Ollama/vLLM · LangGraph · CrewAI · Custom)"]
    end

    subgraph Layer["SatisfactoryAI Execution & Planning Layer (本リポジトリ)"]
        direction TB
        Kit["SatisfactoryToolkit\n(OpenAI/Anthropic JSON Schema · Python Callables · Safe Tool Dispatcher)"]
        Planners["決定論的シンボリックプランナー\nProductionChainPlanner · SpatialLayoutPlanner · GridPathfinder"]
        Skills["SkillLibrary (中レベル複合スキル)\nensure_power_capacity · build_production_line · complete_milestone"]
        Bridge["GameBridge Protocol + SaveFileGuard\ncreate_bridge('mock' | 'mcp' | 'frm' | 'sml')"]
        Kit --> Planners
        Kit --> Skills
        Kit --> Bridge
        Skills --> Bridge
    end

    subgraph World["Game Environment"]
        Mock["MockSatisfactoryBridge\n(高速オフラインシミュレータ)"]
        Live["Satisfactory 1.2+ Live\n(FRM :8080 + SatisfactoryMCP :8898)"]
    end

    UserBrain <-->|"Tool Calls / AgentDirective / JSON"| Layer
    Bridge <-->|"同一インターフェース (コード変更不要)"| Mock
    Bridge <-->|"5〜30ms バックグラウンド純粋 HTTP API"| Live
```

### なぜこのレイヤーを間に挟むべきか
1. **ハルシネーションの排除**: LLM 単体に 3D 座標の衝突回避、スプリッター/マージャーのトポロジ、電柱 4 ポート上限、オーバークロック非線形電力式を暗算させると失敗率が跳ね上がります。LLM は**「何を毎分いくつ作るか」**に集中し、数理・幾何計算は決定論的プランナーに委譲します。
2. **Sim-to-Real コード無変更**: `SatisfactoryToolkit.from_mode("mock")` でオフライン反復開発・評価を行い、本番接続時に `"mcp"` へ 1 行切り替えるだけで Satisfactory 1.2+ 実ゲームへ展開できます。
3. **常に安全な返り値**: `toolkit.invoke_tool()` は未捕捉例外を LLM ループへ投げず、必ず JSON シリアライズ可能な `{"ok": bool, ...}` を返却します。

---

## 2. 4つの統合パターン

### パターン A: `SatisfactoryToolkit` による Tool-Calling 統合（最も汎用的・推奨）

ご自身の LLM ループに **14 種類の標準ツール** をそのまま登録します。

#### A-1. OpenAI SDK / Ollama / vLLM / OpenAI 互換 API

```python
import json
from openai import OpenAI
from satisfactory_ai import SatisfactoryToolkit

# オフライン検証は "mock"、実ゲーム接続時は "mcp" に変更するだけ
kit = SatisfactoryToolkit.from_mode("mock")
tools = kit.openai_tool_schemas()

client = OpenAI()  # Ollama / vLLM の場合は base_url="http://localhost:11434/v1" を指定
messages = [
    {"role": "system", "content": "You are an autonomous Satisfactory factory engineer."},
    {"role": "user", "content": "現在のワールド状態を確認し、iron_plate 20/min の工場を設計してください。"},
]

for _ in range(10):
    resp = client.chat.completions.create(
        model="gpt-4o",
        messages=messages,
        tools=tools,
    )
    msg = resp.choices[0].message
    messages.append(msg)

    if not msg.tool_calls:
        print(msg.content)
        break

    for tc in msg.tool_calls:
        # JSON 文字列引数も自動パースされ、エラー時は {"ok": False, "error": ...} を返却
        result = kit.invoke_tool(tc.function.name, tc.function.arguments)
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False),
            }
        )
```

#### A-2. Anthropic Claude SDK

```python
import json
import anthropic
from satisfactory_ai import SatisfactoryToolkit

kit = SatisfactoryToolkit.from_mode("mock")
client = anthropic.Anthropic()

messages = [{"role": "user", "content": "ワールドを観測して iron_plate 20/min の生産計画を計算してください。"}]

resp = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    tools=kit.anthropic_tool_schemas(),
    messages=messages,
)

for block in resp.content:
    if block.type == "tool_use":
        result = kit.invoke_tool(block.name, block.input)
        print(block.name, "->", json.dumps(result, ensure_ascii=False)[:200])
```

#### A-3. LangGraph / LangChain / CrewAI / AutoGen / Google GenAI

`kit.callable_tools()` は型アノテーションと docstring が完備された 12 個の純粋 Python 関数リストを返します。

```python
from satisfactory_ai import SatisfactoryToolkit

kit = SatisfactoryToolkit.from_mode("mock")
py_tools = kit.callable_tools()

# 例 1) LangGraph ReAct エージェント
# from langgraph.prebuilt import create_react_agent
# graph = create_react_agent(llm, tools=py_tools)

# 例 2) Google GenAI (google-genai SDK)
# response = client.models.generate_content(
#     model="gemini-2.5-pro",
#     contents="ワールドを観測して iron_plate 20/min の生産計画を立ててください。",
#     config={"tools": py_tools},
# )

# 例 3) Python 関数として直接呼び出し
summary = py_tools[0](max_nearest_nodes=5)  # get_world_summary
```

---

### パターン B: 内蔵オーケストレータ (`SatisfactoryAgent`) の頭脳 (`StrategicPlanner`) のみ差し替え

`SatisfactoryAgent` が持つ **観測 → メモリ要約 → スキル実行 → 連続失敗監視ループ** をそのまま活かし、意思決定部分（`StrategicPlanner`）だけを独自の LLM / RAG / 探索ロジックに差し替えます。

```python
from typing import Any
from satisfactory_ai import (
    AgentDirective,
    GameCatalog,
    SatisfactoryAgent,
    create_bridge,
)


class MyCustomLLMPlanner:
    """StrategicPlanner プロトコル実装: decide(context) -> AgentDirective を実装するだけ。"""

    def decide(self, context: dict[str, Any]) -> AgentDirective:
        # context には power_grid, available_stock, free_resource_nodes, next_milestone,
        # completed_milestones, goal_milestone_id, active_factory_lines, recent_events が格納されます。
        grid = context["power_grid"]
        if grid["is_tripped"] or grid["total_capacity_mw"] < 30.0:
            return AgentDirective(
                intent="expand_power",
                target_capacity_mw=60.0,
                rationale="発電容量の確保",
            )
        # ここに独自 LLM API 呼び出し + 構造化出力パースを組み込みます
        return AgentDirective(
            intent="build_factory",
            target_item="iron_plate",
            target_rate_per_min=20.0,
            rationale="鉄板の自動化ライン建設",
        )


bridge = create_bridge("mock")
agent = SatisfactoryAgent(
    bridge=bridge,
    catalog=GameCatalog.load_default(),
    strategic_planner=MyCustomLLMPlanner(),
)
report = agent.run_until_milestone("tier1_logistics", max_steps=15)
print(report.goal_achieved, report.steps_taken)
```

`AgentDirective.intent` の対応一覧:
- `"expand_power"` / `"recover_power"`: `target_capacity_mw` までバイオマス発電機を増設・給油・ヒューズ復旧
- `"build_factory"`: `target_item` @ `target_rate_per_min` の生産計算 → 3D レイアウト生成 → 一括建設
- `"produce_and_collect"`: `wait_duration_sec` 秒間稼働させてコンテナから出力を回収
- `"complete_milestone"`: `target_milestone_id` の不足資材確保・納品・打ち上げ

---

### パターン C: マルチエージェント / RL / 独自ループから各モジュールを直接組み合わせる

```python
from satisfactory_ai import GameCatalog, create_bridge
from satisfactory_ai.planners import (
    GridPathfinder,
    ProductionChainPlanner,
    SpatialLayoutPlanner,
)
from satisfactory_ai.skills import SkillLibrary

catalog = GameCatalog.load_default()
bridge = create_bridge("mock", catalog=catalog)  # 実ゲームは "mcp"

snapshot = bridge.get_world_snapshot()
prod_plan = ProductionChainPlanner(catalog).plan(
    {"smart_plating": 2.0},
    completed_milestones=set(catalog.milestones.keys()),
)
layout = SpatialLayoutPlanner(catalog).compile_layout(prod_plan, snapshot)
waypoints = GridPathfinder(catalog).find_path(
    snapshot.player.position,
    layout.anchor,
    snapshot,
)
skills = SkillLibrary(bridge, catalog)
```

---

### パターン D: 非 Python エージェント連携 (TypeScript / Go / Rust / n8n 等)

1. **決定論的プランナー CLI (JSON 標準出力)**:
   ```powershell
   satisfactory-ai plan --item smart_plating --rate 2.0 --json
   ```
   `production_plan` と `layout_plan`（全建物の 3D 座標・回転・レシピ・ベルト・送電線・BOM）を標準 JSON で出力します。
2. **実ゲーム HTTP API 直接連携**:
   - **観測 (FRM)**: `GET http://127.0.0.1:8080/getPlayer`, `/getFactory`, `/getPower`, `/getResourceNode`, `/getSessionInfo`
   - **操作 (SatisfactoryMCP)**: `POST http://127.0.0.1:8898/mcp`（`Authorization: Bearer <mcp_token>`、JSON-RPC 2.0 `tools/list`, `tools/call`）
   - 詳細仕様は [BRIDGE_PROTOCOL.md](BRIDGE_PROTOCOL.md) を参照してください。

---

## 3. `SatisfactoryToolkit` 提供ツール一覧 (14種)

| ツール名 | 階層 | 主な引数 | 機能 | Mock | Live (`mcp`) |
| --- | --- | --- | --- | :---: | :---: |
| `get_world_summary` | 観測 | `max_nearest_nodes` | プレイヤー・在庫・電力・建物数・最寄り資源ノード・最寄り敵生物要約 | O | O |
| `plan_production_chain` | プランナー | `item_id`, `rate_per_min`, `unlocked_all` | 機械台数・アンダークロック率・原鉱/分・電力予算算出 | O | O |
| `compile_factory_layout` | プランナー | `item_id`, `rate_per_min`, `anchor_*` | 3D 衝突回避ブループリント（建物・ベルト・電柱・BOM）生成 | O | O |
| `plan_navigation_path` | プランナー | `target_x`, `target_y`, `target_z` | 障害物・敵脅威回避 2.5D A* ウェイポイント算出 | O | O |
| `move_player` | 低レベル操作 | `x`, `y`, `z`, `tolerance` | 移動操作（`mcp` デフォルト `allow_cheats=False` では `teleport_player` をブロック） | O | Phase 2b* |
| `place_building` | 低レベル操作 | `building_type`, `x`, `y`, `z`, `yaw_deg`, `recipe_id` | 単体建物の建設・レシピ設定・`miner_mk1` ノード自動紐付け | O | O |
| `set_recipe` | 低レベル操作 | `building_id`, `recipe_id` | 設置済み機械のレシピ変更 | O | O |
| `connect_conveyor` | 低レベル操作 | `src_building_id`, `dst_building_id`, `belt_type` | 出力ポート → 入力ポートのコンベアベルト接続 | O | O |
| `connect_power` | 低レベル操作 | `entity_a_id`, `entity_b_id` | 建物/電柱間の送電線接続 | O | O |
| `dismantle_building` | 低レベル操作 | `building_id` | 設置済み建物の解体 | O | O |
| `ensure_power_capacity` | 中レベルスキル | `target_capacity_mw`, `biomass_per_burner` | 発電機増設・送電線配線・給油・ヒューズ復旧 | O | 一部* |
| `build_planned_factory` | 中レベルスキル | `item_id`, `rate_per_min`, `anchor_*` | 生産計画 → 3D 配置 → 工場一括建設 | O | 一部* |
| `equip_item` | 装備 | `item_id` | 装備・武器の装着（例: `xeno_zapper`） | O | Phase 2b* |
| `respond_to_threats` | 戦闘・回避スキル | `near_x`, `near_y`, `radius_m` | 敵生物検知・低体力時の戦術撤退またはゼノ・ザッパー交戦 | O | 検知のみ* |

> \* **Live (`mcp`) での Phase 2b 拡張について**: `SatisfactoryMCP v1.2.0` はデフォルトで `allow_cheats=False`（`give_item`/`set_phase`/`teleport_player` 禁止）になっています。物理歩行・採集・手作業・燃料投入・戦闘・流体パイプ・HUB/軌道エレベータ納品まで完全純粋 API 化する完全仕様は [Phase 2b C++ プラグイン引き継ぎ仕様書 (`PHASE2B_PLUGIN_SPEC.md`)](PHASE2B_PLUGIN_SPEC.md) を参照してください。

---

## 4. Sim-to-Real 開発ワークフロー

1. **ステップ 1 — オフライン開発 (`mode="mock"`)**: ゲーム未起動のまま LLM プロンプト・ツール呼び出し・長期記憶・エラーリカバリを高速反復検証。
2. **ステップ 2 — 環境・セーブ保護検証 (`doctor` + `live-test`)**: `satisfactory-ai doctor` と `live-test` で Mod 状態・API レイテンシ・既存セーブ SHA-256 保護を確認。
3. **ステップ 3 — 実ゲーム展開 (`mode="mcp"`)**: `SatisfactoryToolkit.from_mode("mock")` を `"mcp"` へ 1 行切り替えるだけ（必ず専用サンドボックスセッションで実行してください）。

---

## 5. 即実行できるデモスクリプト

[examples/custom_llm_integration.py](../examples/custom_llm_integration.py) は外部 API キー・実ゲーム不要でパターン A / B の両方を検証できます。

```powershell
uv run python examples/custom_llm_integration.py
```
