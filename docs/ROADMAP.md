> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](en/ROADMAP.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](../AGENTS.md)

# SatisfactoryAI 開発ロードマップ

---

## Phase 1: 基礎アーキテクチャ & オフライン自律プレイ基盤（完了）

- [x] Python 3.11+ / `uv` プロジェクト基盤および `satisfactory-ai` CLI
- [x] Satisfactory 3D 空間ドメイン（`Vec3`, `Transform`, `AABB3D`, UE `cm` 変換）およびカタログ
- [x] `GameBridge` 抽象契約およびオフラインティックシミュレータ（`MockSatisfactoryBridge`）
- [x] トポロジカル DAG `ProductionChainPlanner` & 3D マニホールド/電柱 `SpatialLayoutPlanner` & 2.5D A* `GridPathfinder`
- [x] 採集・再帰手作業クラフト・発電所拡張/ヒューズ復旧・生産ライン建設・マイルストーン達成スキル
- [x] 空ワールド → 軌道エレベータ Phase 1（`Smart Plating` 50個納品）の完全自律クリア E2E テスト

---

## Phase 2a: 実ゲーム Satisfactory 1.2+ 純粋 API 接続 & BYO-LLM SDK（完了・検証済み）

- [x] `ficsit-cli` による `SML` + `FicsitRemoteMonitoring` + `SatisfactoryMCP` ワンクリック導入（`satisfactory-ai setup-mods`）
- [x] 動的セッション自動発見 + SHA-256 整合性検証 `SaveFileGuard` およびバックグラウンド最小化 `live-test`（OS 入力奪取ゼロ）
- [x] `McpLiveGameBridge` + `FrmLiveGameBridge` による 5〜30 ms 実ゲーム操作検証（キャラクター移動・製錬機建設・多言語レシピ設定・送電線・コンベアベルト・解体）
- [x] Steam カスタムドライブ / Epic Games 自動検出（`deploy.py`, `satisfactory-ai doctor`）およびリモート SSH トンネル分離運用対応
- [x] `SatisfactoryMCP v1.2.0` 自動オーバーレイ（`resource_node(fix_miner=True)`・`wire_chain`）、FRM `/getCreatures`・`/getStorageInv` 連携、脅威回避 A\*、戦闘/戦術撤退スキル、ノーチート Tier 1 検証 (`satisfactory-ai tier1-verify`)
- [x] 独自 LLM 組み込み用 `SatisfactoryToolkit`（14ツール）、`plan --json`、実行可能デモ、`AGENTS.md`、日英ドキュメントおよび Phase 2b 全設備引き継ぎ仕様書整備

---

## Phase 2b: SML C++ プラグイン拡張 — Tier 0 〜 Phase 5 エンディング全設備完全対応（引き継ぎ対象）

> 詳細な全 115 NativeClass 監査・クラッシュ回避規約・18 RPC ブループリントは **[Phase 2b C++ プラグイン引き継ぎ仕様書 (`docs/PHASE2B_PLUGIN_SPEC.md`)](PHASE2B_PLUGIN_SPEC.md)** を参照してください。

- [ ] **P0（序盤〜Phase 1 / 7 RPC）**: `player_move`, `harvest_world`, `hand_craft`, `transfer_inventory`, `manage_equipment`, `combat_and_demolition`, `hub_and_elevator`
- [ ] **P1（中盤 流体・垂直輸送・スマート物流 / 6 RPC）**: `build_pipeline`（`UFGPipeConnectionComponentBase` 対応）, `build_lift_or_hypertube`, `claim_extractor_site`（窒素ガス資源井含む）, `configure_machine`（代替レシピ厳密指定・クロック・サマースループ）, `configure_smart_splitter`, `power_circuit_control`（`ResetFuse`）
- [ ] **P2（終盤 MAM・列車・ドローン・量子 Phase 5 / 5 RPC）**: `mam_and_hard_drive`, `awesome_shop_and_depot`, `build_railway_and_consist`（`Load`/`Unload` 切替）, `configure_drone_and_truck`, `configure_portal_and_blueprint`

---

## Phase 3: 3D 地形適応・土台 (Foundation) グリッド・流体パイプライン

1. **ワールドグリッド土台自動舗装スキル**: 起伏ある地形上に `8m x 8m` 土台プラットフォームを自動敷設し、完全平坦な工場床を確保
2. **3D スプラインベルト & コンベアリフト経路設計**: 勾配・曲率制約を考慮した立体配管・垂直リフトの自動生成
3. **流体 (Fluid) & パイプラインプランナー**: 揚水ポンプ・石炭発電機・精製所向けの流量（`m³/min`）および揚程（Head Lift）計算

---

## Phase 4: 中後半の大規模物流・代替レシピ最適化・鉄道/ドローン

1. **公式 `Docs.json` フルインポータ**: `CommunityResources/Docs/Docs.json` から Tier 0〜9 の全アイテム・建物・代替レシピを自動取り込み
2. **LP / MILP 代替レシピソルバー**: 副産物循環ループ（重油残渣・リサイクルプラスチック/ゴム・アルミスクラップ水循環）の最適配分
3. **長距離輸送ネットワーク**: トラック経路・鉄道信号/時刻表・ドローンポート燃料供給の自動化

---

## Phase 5: 探索・戦闘・ハードドライブ回収・リアルタイム管制 UI

1. **自律探索・生存スキル**: 敵対生物回避・回復アイテム使用・墜落ポッドからのハードドライブ回収と MAM 解析
2. **リアルタイム Web ダッシュボード**: LLM の思考ログ、工場 2D/3D ミニマップ、電力・生産効率の時系列可視化
