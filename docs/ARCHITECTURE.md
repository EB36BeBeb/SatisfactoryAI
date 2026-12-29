> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](en/ARCHITECTURE.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](../AGENTS.md)

# SatisfactoryAI システムアーキテクチャ

## 1. アーキテクチャ概要

Satisfactory の完全自律プレイでは、**長期的な技術ツリー計画（数時間〜数日）** と **厳密なエンジニアリング制約（毎分流量保存、3D AABB 衝突回避、コンベアポート整合、電力容量・電柱 4 接続制限）** を同時に満たす必要があります。

本プロジェクトは **階層型 Neuro-Symbolic（神経-記号統合）アーキテクチャ** を採用し、さらに任意の外部 LLM アーキテクチャからツールとして呼び出せる `SatisfactoryToolkit` ファサード層を備えています。

```mermaid
flowchart TD
    LLM["戦略頭脳 (Your Custom LLM / StrategicPlanner)"]
    KIT["BYO-LLM ファサード (SatisfactoryToolkit)"]
    MEM["エピソードワールドメモリ (EpisodicWorldMemory)"]
    ORCH["エージェントオーケストレータ (SatisfactoryAgent)"]
    PROD["生産チェーンプランナー (ProductionChainPlanner)"]
    LAYOUT["3D 空間・配線プランナー (SpatialLayoutPlanner)"]
    NAV["2.5D A* 経路探索 (GridPathfinder)"]
    SKILLS["実行スキルライブラリ (SkillLibrary)"]
    BRIDGE["抽象ブリッジ契約 (GameBridge Protocol + SaveFileGuard)"]
    MOCK["オフラインシミュレータ (MockSatisfactoryBridge)"]
    LIVE["実ゲーム純粋 API ブリッジ (FRM :8080 + SatisfactoryMCP :8898)"]
    SML["独自 TCP ソケットクライアント (SmlSocketBridgeClient :15777)"]

    LLM <-->|"OpenAI / Anthropic / Callable Tools"| KIT
    MEM -->|"トークン圧縮 JSON 状態要約"| LLM
    LLM -->|"構造化 AgentDirective"| ORCH
    KIT --> PROD
    KIT --> LAYOUT
    KIT --> NAV
    KIT --> SKILLS
    KIT --> BRIDGE
    ORCH --> PROD
    PROD -->|"ProductionPlan (台数, MW, BOM)"| LAYOUT
    LAYOUT -->|"LayoutPlan (3D 座標, ベルト, 電柱)"| SKILLS
    NAV --> SKILLS
    ORCH --> SKILLS
    SKILLS -->|"原子的コマンド / 結果検証"| BRIDGE
    BRIDGE --> MOCK
    BRIDGE --> LIVE
    BRIDGE --> SML
    BRIDGE -->|"WorldSnapshot"| MEM
```

---

## 2. 層ごとの責務境界 (LLM vs 決定論的コード)

| 領域 | 担当モジュール | 理由 |
| :--- | :--- | :--- |
| マイルストーン優先順位・ボトルネック判断 | 独自 LLM または `agent/llm_provider.py` | 柔軟な高レベル意思決定と状況に応じたリカバリ判断に強い |
| BYO-LLM ツール提供 & 安全ディスパッチ | `kit.py` (`SatisfactoryToolkit`) | 任意の LLM SDK へ 12 ツールを提供し、例外を JSON エラーへ正規化 |
| レシピ比率・共有中間材合算・消費電力(MW) | `planners/production_planner.py` | トポロジカル DAG 計算により誤差 0% を保証（`smart_plating` の `screw` 複数需要など） |
| 建物 3D 座標・AABB 衝突検査・ポート対応 | `planners/layout_planner.py` | Unreal 座標系での重なりゼロ配置と入出力ポートの正確な結線を保証 |
| 電柱接続上限（`Power Pole Mk.1 = 4`）管理 | `planners/layout_planner.py` & `skills/library.py` | 電柱あたり設備 2 台 + 幹線 2 接続ルールと自動スパイン増設で無限拡張 |
| 資源採集・再帰手作業クラフト・一括建設 | `skills/library.py` | BOM 不足分を事前計算・確保してからトランザクション的に建設 |
| ゲーム状態観測・無干渉実行・セーブ保護 | `bridge/` (`mock`, `frm`, `mcp`, `save_guard`) | オフラインシミュレータと実ゲーム Satisfactory 1.2+ でコードを 100% 再利用 |

---

## 3. 自律プレイ閉ループ (Closed-Loop) サイクル

```mermaid
sequenceDiagram
    participant B as GameBridge (Mock / MCP+FRM)
    participant M as EpisodicWorldMemory
    participant P as StrategicPlanner (LLM)
    participant C as Symbolic Planners
    participant S as SkillLibrary

    B->>M: get_world_snapshot()
    M->>P: build_llm_context() (電力網, 空き資源ノード, 在庫, 不足資材)
    P-->>C: AgentDirective (例: build_factory, smart_plating, 2.0/min)
    C-->>S: ProductionPlan + LayoutPlan (総 BOM, 3D 座標, マニホールド, 電柱)
    S->>B: ensure_inventory_items(BOM) -> place_building -> connect_conveyor -> connect_power
    B-->>M: ActionResult & 最新 WorldSnapshot
```

---

## 4. コアエンジニアリング不変条件 (Invariants)

1. **電力スパイン拡張不変条件**:
   - `Power Pole Mk.1` の最大接続数は `4` です。
   - 幹線上の電柱は常に最低 1 スロットの拡張余地を残し、空きが 1 つ（`degree == 3`）になった段階で自動的に新しい電柱を増設・連結してから設備を接続します。
2. **技術アンロック認識型ロジスティクス合成**:
   - `Tier 1 - Logistics` 未解放時はスプリッター/マージャーを使わず `1:1` 直結ラインを合成します。
   - 解放後は複数生産設備を `Merger` カスケードで統合し、複数消費設備へ `Splitter` マニホールドを自動生成します。
3. **座標単位の統一**:
   - `satisfactory_ai.domain` および `SatisfactoryMCP` v1.1.0 は **メートル (`m`)** 単位です。
   - `FicsitRemoteMonitoring` の生データ（Unreal センチメートル `cm`）は `FrmLiveGameBridge` が自動的にメートルへ正規化します（`1 m = 100 cm`）。
4. **公式 `Docs.json` 拡張互換性**:
   - Satisfactory インストールフォルダ内の `CommunityResources/Docs/Docs.json` を `data/satisfactory_v1_core.json` スキーマへ変換すれば、Tier 3〜9 および代替レシピ（Alternate Recipes）も同一プランナーでそのまま扱えます。
