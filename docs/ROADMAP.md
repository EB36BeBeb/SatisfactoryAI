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
- [x] 独自 LLM 組み込み用 `SatisfactoryToolkit`（OpenAI / Anthropic / Python Callables / `invoke_tool`）、`plan --json`、実行可能デモ、`AGENTS.md` および日英ドキュメント整備

---

## Phase 2b: SML C++ 書き込み拡張（手作業採集・燃料投入・HUB 納品 API）

- [ ] `docs/BRIDGE_PROTOCOL.md` の TCP JSON-RPC 拡張を実装する SML C++ プラグイン（または SatisfactoryMCP への PR/拡張）により、`harvest_node`・`hand_craft`・`transfer_to_building`・`submit_milestone_items`・`launch_milestone` まで完全 API 化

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
