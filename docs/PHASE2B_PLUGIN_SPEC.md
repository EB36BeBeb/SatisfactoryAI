> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](en/PHASE2B_PLUGIN_SPEC.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](../AGENTS.md)

# Phase 2b カスタム C++ プラグイン引き継ぎ仕様書（Tier 0 〜 軌道エレベータ Phase 5 エンディング全設備対応）

このドキュメントは、**チートなし・OS キーボード/マウス無干渉（100% バックグラウンド HTTP API）**で Satisfactory 1.2+ を **Tier 0 から軌道エレベータ Phase 5（エンディング）まで完走させるために必要な SML C++ プラグイン拡張（`ksooad/satisfactory-mcp` v1.2.0 MIT フォーク）の完全仕様と引き継ぎ手順**をまとめたものです。

---

## 1. 引き継ぎ背景と現在検証済みのベースライン

### なぜ本タスクを引き継ぐのか
- SML 3.12.x C++ プラグイン（`.dll`）のコンパイルには、開発マシン 1 台あたり **約 45〜65 GB の空きディスク容量とビルド環境**（Visual Studio 2022 C++、CSS カスタム Unreal Engine 5.6 バイナリ、SML 3.12 Starter Project）が必要です。
- 現在の開発元 PC にはその容量・計算リソースの余裕がないため、**Python AI コア・プランナー・戦闘/脅威回避ロジック・検証スイート・全設備 C++ RPC 仕様までを完全に整えた状態**で引き継ぎます。
- **重要な利点**: ビルド環境が必要なのはコンパイルする PC 1 台のみです。一度ビルドした `SatisfactoryMCP-Windows.zip`（約 2〜5 MB）を GitHub Release に配置すれば、他の PC や LLM 実行環境は `uv run satisfactory-ai setup-mods` の 1 コマンドだけで導入できます。

### 実ゲーム検証 (`uv run satisfactory-ai tier1-verify`) で確認済みの現状

| 検証領域 | 現在のステータス | 実測エビデンス |
| :--- | :---: | :--- |
| **オフライン物理シミュレータ (`MockSatisfactoryBridge`)** | **100% 完走** | チートゼロで Tier 1 全3種（`Base Building` / `Logistics` / `Field Research`）・ホグ戦闘（ゼノ・ザッパー）・低体力戦術撤退・脅威回避 A\*・Phase 1 まで完全クリア（`pytest` 21/21 通過） |
| **実ゲーム 建設・配線・ベルト・レシピ・鉱脈紐付け** | **稼働確認済み** | `SatisfactoryMCP v1.2.0`（30ツール、`resource_node(fix_miner=True)`・`wire_chain` 確認済み）+ `FRM 1.5.6` にて 5〜30 ms バックグラウンド API 操作を検証済み |
| **実ゲーム 敵レーダー・ストレージ在庫・セーブ保護** | **稼働確認済み** | FRM `/getCreatures`・`/getStorageInv` 実装済み、`SaveFileGuard` により既存セーブ 130/130 ファイル SHA-256 無改変・OS 入力奪取ゼロを確認済み |
| **実ゲーム チート完全禁止 (`allow_cheats=False`) での自力クリア** | **Phase 2b 待ち** | バニラ `?skipOnboarding` 起動時の初期インベントリは **`ゼノ・ザッパー x1` のみ**（資材 0）。エンジンの正規ホログラムが `FGCDUnaffordable` で建設を拒否するため、採集・手作業・移動・燃料投入・戦闘・HUB/軌道エレベータ納品の C++ RPC が必須 |

---

## 2. 徹底調査: 「初期 6 RPC」だけではエンディング（Phase 5）に到達できない 9 つの技術的ブロッカー

Satisfactory 1.2（`CL-588266`）公式 `CommunityResources/Docs/en-US.json`（全 **115 NativeClass / 547 建物 / 872 レシピ / 574 スキーム / 17 装備 / 8 乗り物**）および `ksooad/satisfactory-mcp` v1.2.0 の `McpTools.cpp`（全 3,313 行）を突き合わせて監査した結果、**Tier 1 向けの基本 6 RPC だけでは中盤〜終盤で必ず詰まる 9 つの具体的なコード上の穴**を特定しました。

| # | 詰まる段階 | 該当設備・クラス (`Docs/en-US.json`) | `SatisfactoryMCP v1.2.0` (`McpTools.cpp`) の具体的な欠陥・未対応点 |
| :-: | :--- | :--- | :--- |
| **1** | **Tier 3 石炭発電〜Tier 9 量子（全流体）** | `Pipeline Mk.1/2`, `PipelinePump Mk.1/2`, `Valve`, `FluidBuffer`, `PipelineJunction`, `WaterPump`, `OilPump`, `Refinery`, `Packager`, `Blender`, `Coal/Fuel/Nuclear Generator`, `Converter`, `QuantumEncoder` | **`McpTools.cpp:1831` (`ToolBuildBelt`) と `1629` (`ToolBuild` スナップ) が固体ベルト用の `UFGFactoryConnectionComponent` のみを探索しており、流体ポートの `UFGPipeConnectionComponentBase` を一切認識しない。** 結果、パイプ敷設・ポンプ/バルブのスナップ・流体ソケット座標取得・パイプフラッシュがすべて不可。 |
| **2** | **Tier 3 揚水 / Tier 5 原油 / Tier 6 地熱 / Tier 8 窒素ガス** | `Build_WaterPump_C`, `Build_OilPump_C`, `Build_GeneratorGeoThermal_C`, `Build_FrackingSmasher_C` (資源井加圧器), `Build_FrackingExtractor_C` (資源井抽出器) | **`McpTools.cpp:1313` (`ToolResourceNode`) が `Cast<AFGResourceNode>(N)` を要求しているため、`AFGResourceNodeBase` 継承である窒素ガス井（`AFGResourceNodeFrackingCore` / `Satellite`）が即エラーで弾かれる。** また `Water Extractor` は `AFGWaterVolume` 水面判定が必要。 |
| **3** | **多層工場・段差地形（全 Tier）** | `Build_ConveyorLiftMk1_C` 〜 `Mk6_C`, `Build_PipeHyper_C` | `AFGConveyorLiftHologram` は底面→上面の 2 ステップ縦方向ホログラムであり、1 点 `ToolBuild` でも水平 `ToolBuildBelt` でも接続できない。 |
| **4** | **Tier 5 代替レシピ / Tier 7 アルミ / Tier 8-9 量子機械** | `Build_HadronCollider_C` (粒子加速器), `Build_Converter_C` (コンバーター), `Build_QuantumEncoder_C` (量子エンコーダ) + 全代替レシピ | `AFGBuildableManufacturerVariablePower` は `AFGBuildableManufacturer` 継承のため `SetRecipe` 自体は通るが、**`McpTools.cpp:473` (`ToolSetRecipe`) が「生産物の表示名」で先頭一致検索するため、同一生産物を持つ代替レシピ（純鉄・希釈燃料・リサイクルプラスチック等）を選択不能。** さらに **クロック速度 (`SetPendingPotential`: 1%〜250%)・パワーシャード・サマースループ（2倍生産増幅）設定 RPC が皆無**。 |
| **5** | **Tier 5 石油〜Tier 9 副産物デッドロック防止** | `Build_ConveyorAttachmentSplitterSmart_C`, `Programmable`, `PriorityMerger`, `Build_Valve_C`, `Build_ResourceSink_C` | 石油（重油残渣/ポリマー樹脂）・アルミ（水循環/シリカ）・量子（ダークマター残渣）は出力が 1 つ詰まると工場全体が永久停止する。**スマートスプリッターの `Overflow` → `AWESOME Sink` 分岐ルール設定と、バルブの流量上限設定 RPC が必須。** |
| **6** | **全 4 進行管理システム（エンディング到達）** | `Build_TradingPost_C` (HUB), `Build_SpaceElevator_C` (軌道エレベータ), `Build_Mam_C` (MAM), `AFGDropPod` (墜落ポッド/ハードドライブ), `Build_ResourceSinkShop_C` (AWESOME ショップ) | HUB のみでは Tier 2 で止まる。**軌道エレベータ Phase 1〜5 納品・発射 (`StepPhase`)**、**MAM 研究**（カテリウム=スマートスプリッター、硫黄=ノーベリスク/弾薬、菌糸=フィルター、異星技術=次元デポ/サマースループ）、**ハードドライブ解析・選択**、**AWESOME ショップ交換**のすべてが必要。 |
| **7** | **電力網ヒューズ復旧（全 Tier、特に Tier 8-9 可変電力）** | `UFGPowerCircuit`, `Build_PowerSwitch_C`, `Build_PriorityPowerSwitch_C` | `Particle Accelerator` / `Quantum Encoder` 等の瞬間ピーク電力で一度でもヒューズが飛ぶと、**`ResetFuse` RPC が無いため工場全体が永久停止**する。 |
| **8** | **長距離輸送（ボーキサイト・ウラン・SAM・窒素は 1〜3.5 km 遠方）** | `Build_RailroadTrack_C`, `Build_TrainStation_C`, `Build_TrainDockingStation_C` / `Liquid`, `Build_DroneStation_C`, `Build_TruckStation_C` | `v1.2.0` には列車時刻表 RPC しかなく、**線路敷設・信号機・機関車/貨物車両配置・貨物プラットフォームの `Load` ↔ `Unload` 切替 (`SetIsInLoadMode` — 初期値が `Load` のため荷下ろし不可!)・ドローンポート間ペアリング (`SetPairedStation`)** が欠落。 |
| **9** | **5 部位装備・毒ガス/放射能対策・岩破壊・遠距離戦闘** | 17 装備 (`ES_ARMS` / `ES_BACK` / `ES_BODY` / `ES_HEAD` / `ES_LEGS`): `Xeno-Basher`, `Rebar Gun`, `Rifle`, `Chainsaw`, `Nobelisk Detonator`, `Gas Mask`, `Hazmat Suit`, `Blade Runners`, `Jetpack`, `Hoverpack`, `Inhaler` | **Tier 8 ウラン/プルトニウム放射能は `ES_BODY` に防護服 (`Hazmat Suit`) + ヨウ素フィルターが無いと数秒で即死**。純カテリウム/SAM 鉱脈を塞ぐひび割れ岩 (`AFGDestructibleActor`) や毒ガス柱は **ノーベリスク爆破**が必須。高所/空中のハッチャー・スピッター戦は遠距離武器＋回復が必要。 |

---

## 3. エンディング（Phase 5）完全網羅 18 RPC 実装ブループリント

既存の `ksooad/satisfactory-mcp` v1.2.0（30ツール）に追加するだけで **全設備・全装備・全進行を 100% チートなしで完結できる 18 個の直交 RPC** です。3 段階のマイルストーン（P0 → P1 → P2）で段階的に実装・テストできます。

### マイルストーン P0: 序盤〜軌道エレベータ Phase 1（7 RPC / 目安 ~600 LOC C++）

| # | RPC ツール名 | 主な引数 | Unreal C++ 実装ターゲット & ノーチート検証ルール |
| :-: | :--- | :--- | :--- |
| 1 | `player_move` | `mode` (`walk`/`jetpack_fly`/`hover`/`parachute_glide`/`zipline`/`stop`/`jump`), `x, y, z`, `tolerance_m`, `timeout_sec`, `hover_z`, `wire_target_x/y/z` | `AFGCharacterPlayer::AddMovementInput` + `SetControlRotation` + `Jump()` のティック駆動に加え、**ジェットパック噴射/着地フレア (`mIsThrusting`)・ホバーパック 3D 浮遊/しゃがみ降下 (`100 MW` 電力余裕チェック付)・パラシュート空中展開/解除 (`mIsDeployed`)・ジップライン送電線滑走 (`Equip_Zipline_C::mWantToGrab`)** を統合制御。 |
| 2 | `harvest_world` | `mode` (`node`/`foliage`/`pickup`/`chainsaw`/`deploy_portable_miner`/`loot_portable_miner`/`pickup_portable_miner`), `x, y, z`, `radius_m`, `count`, `chainsaw_aoe` | 近接 `<= 8m` 検証後、`AFGResourceNode` 手動採掘・草木採集・ドロップ回収・チェーンソー伐採（`mIsAOEOn` 単体/範囲切替 + 固体バイオ燃料消費）に加え、**`AFGBuildable` ではない携帯採掘機 (`AFGPortableMiner` / `Equip_PortableMinerDispenser_C`) の設置・100個鉱石回収・インベントリ再回収**に対応。 |
| 3 | `hand_craft` | `recipe_class`, `count` | `<= 10m` 以内に HUB / `Build_WorkBench_C` / `Build_Workshop_C` があることを確認。解放済み `UFGRecipe` の材料をプレイヤー `UFGInventoryComponent` から厳密差引し生成物を追加。 |
| 4 | `transfer_inventory` | `direction` (`to_building`/`from_building`), `x, y, z`, `radius_m`, `slot_kind` (`fuel`/`input`/`output`/`potential`/`boost`), `item_class`, `count` | 建物の `GetComponents<UFGInventoryComponent>()` を列挙し、燃料投入・コンテナ回収・**パワーシャード(`potential`) / サマースループ(`boost`) 挿入**を一本化。 |
| 5 | `manage_equipment` | `action` (`equip`/`unequip`/`select_hand_slot`/`set_jetpack_fuel`/`set_ammo`/`reload`/`consume_heal`/`scan`/`deploy_cart`), `slot` (`arms`/`back`/`body`/`head`/`legs`), `hand_slot_index`, `item_class`, `fuel_or_ammo_class`, `scan_target` | 全 5 部位 `EEquipmentSlot`（`ES_ARMS` 最大 6 手スロット + `HEAD`/`BODY`/`BACK`/`LEGS` 同時着用）着脱、**ジェットパック 6 種燃料切替 (`mSelectedFuelType`)**、**武器・ノーベリスク弾種切替 (`SetDesiredAmmoClass`)**、リロード、回復消費、**オブジェクトスキャナ (`Equip_ObjectScanner_C`) / 資源スキャナ (`V`)**、ファクトリーカート設置/回収を網羅。 |
| 6 | `combat_and_demolition` | `mode` (`melee`/`ranged`/`nobelisk_throw`/`nobelisk_detonate`), `target_x, target_y, target_z`, `target_id`, `throw_charge` (`0.0〜1.0`) | 装備中武器の射程（近接 `<= 4.5m` / 鉄筋ガン・ライフル遠距離レイキャスト＋選択弾種 1 発消費）を検証して `AFGCreature` へ `ApplyDamage`。ノーベリスクは 2 段階（**投擲 `mMinThrowForce..mMaxThrowForce` → 起爆 `mDispensedProjectiles`**）または爆裂鉄筋で `AFGDestructibleActor`（ひび割れ岩・ガス柱）を破壊。 |
| 7 | `hub_and_elevator` | `action` (`hub_select`/`hub_pay_and_launch`/`elevator_pay`/`elevator_send`), `schematic_class` | `AFGSchematicManager` で Tier 0〜9 マイルストーン選択・インベントリ資材納品・ポッド発射。`AFGBuildableSpaceElevator` で **Phase 1〜5 納品およびエンディング発射 (`StepPhase`)** を実行。 |

### マイルストーン P1: 中盤 流体・垂直輸送・クロック・スマート物流（6 RPC + 既存 2 箇所修正 / 目安 ~650 LOC C++）

| # | RPC ツール名 | 主な引数 | Unreal C++ 実装ターゲット & 修正ポイント |
| :-: | :--- | :--- | :--- |
| 8 | `build_pipeline` | `from_x/y/z`, `to_x/y/z`, `query` (`Desc_Pipeline_C` / `Mk2`), `mode`, `via`, `flush` | `UFGPipeConnectionComponentBase` を探索し `AFGPipelineHologram` で配管敷設。**併せて `get_machine_status` に流体ソケット座標出力を追加し、`ToolBuild:1629` のアタッチメントスナップを `UFGPipeConnectionComponentBase` 対応に修正**（ポンプ・バルブ設置解禁）。`flush=true` で配管ネットワーク内流体をパージ。 |
| 9 | `build_lift_or_hypertube` | `kind` (`lift`/`hypertube`), `from_x/y/z`, `to_x/y/z`, `query`, `reverse` | 2 端点ホログラムで `Conveyor Lift Mk.1〜Mk.6`（`AFGConveyorLiftHologram`）および `Hypertube` を敷設。 |
| 10 | `claim_extractor_site` | `kind` (`miner`/`oil`/`water`/`geothermal`/`fracking_core`/`fracking_satellite`), `x, y, z`, `radius_m` | 既存 `resource_node` を `AFGResourceNodeBase` 全般へ拡張し、`Water Extractor`（水面トレース）・`Oil Extractor`・`Geothermal`・**窒素ガス資源井 (`AFGResourceNodeFrackingCore` / `Satellite`)** を完全対応。 |
| 11 | `configure_machine` | `x, y, z`, `radius_m`, `recipe_class`, `clock_speed` (`0.01〜2.50`), `standby`, `valve_flow_limit` | **`recipe_class` (`Recipe_Alternate_*_C`) 厳密指定による全代替レシピ選択**、`SetPendingPotential` によるクロック調整、稼働一時停止、`Build_Valve_C` 流量上限（`0〜600 m³/min`）設定。 |
| 12 | `configure_smart_splitter` | `x, y, z`, `radius_m`, `left_rule`, `center_rule`, `right_rule`, `priority_order` | `AFGBuildableSplitterSmart`（スマート/プログラマブルスプリッター）の左右中央ルール（`ItemClass` / `Any` / `AnyUndefined` / `Overflow`）および `Priority Merger` 優先度を設定。 |
| 13 | `power_circuit_control` | `action` (`reset_fuse`/`toggle_switch`/`set_priority_group`), `x, y, z`, `group`, `enabled` | `UFGPowerCircuit::ResetFuse()` による停電復旧、および `Power Switch` / `Priority Power Switch` 制御。 |

### マイルストーン P2: 終盤 MAM・ショップ・鉄道・ドローン・ポータル（5 RPC / 目安 ~550 LOC C++）

| # | RPC ツール名 | 主な引数 | Unreal C++ 実装ターゲット |
| :-: | :--- | :--- | :--- |
| 14 | `mam_and_hard_drive` | `action` (`research_node`/`open_drop_pod`/`scan_drive`/`claim_reward`), `tree_or_schematic`, `reward_index`, `x, y, z` | `AFGResearchManager` で MAM ツリー解放（資材差引）、`AFGDropPod` 墜落ポッド正規解錠、ハードドライブ解析と代替レシピ選択（`0`/`1`/リロール）。 |
| 15 | `awesome_shop_and_depot` | `action` (`print_coupons`/`buy_schematic`/`depot_withdraw`), `schematic_class`, `item_class`, `count` | `AFGResourceSinkSubsystem` クーポン発行・ショップ解放、および `FGCentralStorageContainer`（次元デポ）からインベントリへの取り出し。 |
| 16 | `build_railway_and_consist` | `action` (`lay_track`/`place_signal`/`spawn_train`/`set_platform_mode`), `from_x/y/z`, `to_x/y/z`, `load_mode` (`load`/`unload`), `wagons` | `AFGRailroadTrackHologram` 軌道敷設、ブロック/パス信号設置、機関車＋貨物車両配置（資材差引）、および **`AFGBuildableTrainPlatformCargo::SetIsInLoadMode`**（積み込み/荷下ろし切替）。 |
| 17 | `configure_drone_and_truck` | `action` (`spawn_drone`/`pair_drone_ports`/`set_truck_station_mode`), `home_port`, `target_port`, `load_mode` | `AFGBuildableDroneStation` へのドローン配置・名称設定・宛先ポートペアリング（`SetPairedStation`）およびトラックステーション荷役モード切替。 |
| 18 | `configure_portal_and_blueprint` | `action` (`link_portal`/`build_blueprint`), `main_portal`, `satellite_portal`, `blueprint_name`, `x, y, z`, `yaw` | Tier 9 `Main Portal` ↔ `Satellite Portal` 接続、および `AFGBlueprintHologram` による `.sbp` ブループリント一括建設（総 BOM 差引）。 |

### 3.5 全 18 種プレイヤー装備・ツール完全動作マトリクス (`Docs/en-US.json` 全数監査済み)

Satisfactory 1.0/1.2 では **`ES_HEAD`・`ES_BODY`・`ES_BACK`・`ES_LEGS` の 4 部位と `ES_ARMS`（最大 6 スロット）をすべて同時着用**できます。単にスロットに入れるだけでなく、各ツールの固有動作まで上記 RPC で 100% カバーします。

| スロット | 装備・ツール名 (`Equip_*_C`) | 必要な燃料 / 弾薬 / フィルター | 対応 RPC & 固有動作仕様 |
| :--- | :--- | :--- | :--- |
| **`ES_BACK`** *(排他 1 枠)* | **Jetpack** (`Equip_JetPack_C`) | 6種から選択: `Solid Biofuel` / `Liquid Biofuel` / `Fuel` / `Turbofuel` / `Rocket Fuel` / `Ionized Fuel` (`JFP_*`) | `manage_equipment(set_jetpack_fuel)` で `mSelectedFuelType` を切替、`player_move(mode="jetpack_fly")` でパルス噴射上昇・崖越え・着地前フレア減速（`mCurrentFuel` 監視）。 |
| **`ES_BACK`** | **Hoverpack** (`Equip_HoverPack_C`) | 周辺送電線/線路から **100 MW** 自動受電 (`mHasConnection`) | `player_move(mode="hover", hover_z=...)` で 3D 浮遊・しゃがみ降下・スローフォール。起動前に系統余裕 `>= 100 MW` を確認しヒューズ遮断を防止。 |
| **`ES_BACK`** | **Parachute** (`Equip_Parachute_C`) | なし（1.0+ 再利用可能） | `player_move(mode="parachute_glide")` で落下中に `mIsDeployed` 展開・滑空・着地解除（ジェットパック解放前の崖移動・落下死防止）。 |
| **`ES_LEGS`** | **Blade Runners** (`Equip_JumpingStilts_C`) | なし（パッシブ常時発動） | `manage_equipment(equip, slot="legs")` で装着のみ（スプリント速度・跳躍力上昇・落下ダメージ軽減、`Jetpack`/`Hoverpack` と同時併用可）。 |
| **`ES_HEAD`** | **Gas Mask** (`Equip_GasMask_C`) | `Desc_Filter_C` (ガスフィルター) | `manage_equipment(equip, slot="head")` で装着（毒ガス地帯でインベントリから自動消費）。 |
| **`ES_BODY`** | **Hazmat Suit** (`Equip_HazmatSuit_C`) | `Desc_HazmatFilter_C` (ヨウ素フィルター) | `manage_equipment(equip, slot="body")` で装着（Tier 8 ウラン/プルトニウム放射能地帯で必須、自動消費）。 |
| **`ES_ARMS`** *(最大 6 枠)* | **Zipline** (`Equip_Zipline_C`) | なし | `player_move(mode="zipline")` で頭上の `AFGBuildableWire`（電柱・送電塔ケーブル）を `mWantToGrab` 把持し渓谷を高速滑走。 |
| **`ES_ARMS`** | **Portable Miner** (`Equip_PortableMinerDispenser_C`) | なし（※`AFGBuildable` ではないため `build` 不可） | `harvest_world(deploy_portable_miner / loot_portable_miner / pickup_portable_miner)` で鉱脈へ直接設置・100鉱石回収・再回収（序盤高速化 & 採掘機素材）。 |
| **`ES_ARMS`** | **Object Scanner** (`Equip_ObjectScanner_C`) + 内蔵 **Resource Scanner (`V`)** | なし | `manage_equipment(action="scan")` で対象切替（ハードドライブ / スラグ / マーサースフィア / サマースループ / 回復植物 / 鉱脈）し `mClosestObject`（250m 圏内方向・距離）を取得。 |
| **`ES_ARMS`** | **Chainsaw** (`Equip_Chainsaw_C`) | `Solid Biofuel` (`mEnergyStored`) | `harvest_world(mode="chainsaw", chainsaw_aoe=true/false)` で `mIsAOEOn` 単体伐採 / 範囲伐採を切替（建設妨害木を除去しつつ回復木の実を温存）。 |
| **`ES_ARMS`** | **Xeno-Zapper** / **Xeno-Basher** (`Equip_ShockShank_C` / `Equip_StunSpear_C`) | なし | `combat_and_demolition(mode="melee")` で射程内 2 連スイング近接攻撃。 |
| **`ES_ARMS`** | **Rebar Gun** (`Equip_RebarGun_Projectile_C`) | 4弾種: `Iron` / `Stun` / `Shatter` / **`Explosive Rebar`** | `manage_equipment(set_ammo / reload)` + `combat_and_demolition(mode="ranged")`。`Explosive Rebar` なら遠距離から岩・ガス柱も破壊可能。 |
| **`ES_ARMS`** | **Rifle** (`Equip_Rifle_C`) | 3弾種: `Rifle Ammo` / **`Homing Rifle Ammo`** / `Turbo Ammo` | `manage_equipment(set_ammo / reload)` + `combat_and_demolition(mode="ranged")`。`Homing` 弾で飛行ハッチャー群を確実撃破。 |
| **`ES_ARMS`** | **Nobelisk Detonator** (`Equip_NobeliskDetonator_C`) | 5弾種: `Nobelisk` / `Pulse` / `Cluster` / `Gas` / `Nuke` | `combat_and_demolition(mode="nobelisk_throw", throw_charge=...)` → `nobelisk_detonate` で `AFGDestructibleActor`（鉱脈を塞ぐ岩・ガス柱）および森林・強敵を爆破。 |
| **`ES_ARMS`** | **回復アイテム** (`Equip_MedKit_C` / `BP_ConsumeableEquipment_C`) | `Medicinal Inhaler` (全快) / `Bacon Agaric` / `Paleberry` / `Beryl Nut` | `manage_equipment(action="consume_heal", item_class=...)` で即時回復。 |
| **`ES_ARMS`** | **Factory Cart** (`Equip_GolfCartDispenser_C`) | なし（燃料不要） | `manage_equipment(action="deploy_cart")` で土台上に配置・回収（探索/工場内移動用オプション）。 |

---

## 4. SML 3.12 C++ 実装時の必須安全規約（クラッシュ回避）

`ksooad/satisfactory-mcp v1.2.0` の C++ ソース分析で判明した **Satisfactory 1.2 ランタイム特有の注意点** です。

1. **ヘッダドリフトによる `ACCESS_VIOLATION` 回避**:
   - 公開 SML 3.12 ヘッダとゲーム出荷バイナリ間で一部サブクラス（`AFGBuildableStorage`, `AFGBuildableGeneratorFuel`, `IFGDismantleInterface` 等）の vtable オフセットがずれています。
   - **厳守**: サブクラスの仮想関数を直接 C++ 呼び出しせず、**`GetComponents<UFGInventoryComponent>()` によるコンポーネント列挙**および **`FindFunction(FName(...))` + `ProcessEvent(...)`** の Unreal リフレクション経由で呼び出してください（`McpTools.cpp` の `ToolDismantle` / `ToolListStorages` と同じ安全パターン）。
2. **GameThread マーシャリング**:
   - すべての `UWorld` / `AActor` / `UFGInventoryComponent` 読み書きは必ず `RunOnGameThread([&]() { ... })` 内で完結させてください。
3. **ノーチート整合性**:
   - 各 RPC 内で必ず近接距離・インベントリ資材差引・解放済みスキーム・弾薬消費を検証してください（`SatisfactoryAI` 側はデフォルト `allow_cheats=False` で `give_item` / `set_phase` / `teleport_player` をブロックします）。

---

## 5. 引き継ぎ先でのビルド・組み込み・検証手順

### 5-1. ビルド環境構築（初回のみ、約 45〜65 GB）
1. [Satisfactory Modding Docs (docs.ficsit.app)](https://docs.ficsit.app/satisfactory-modding/latest/Development/BeginnersGuide/dependencies.html) に従い以下を導入:
   - **Visual Studio 2022 Community**（ワークロード: `Desktop development with C++`, `Game development with C++`, `.NET Framework SDK`）
   - **Epic Games ↔ GitHub アカウント連携**後、**`UnrealEngine-CSS-Editor-Win64.exe`**（CSS カスタム UE 5.6 プリビルド）をインストール
   - **SatisfactoryModLoader (SML 3.12+) Starter Project** をクローン
2. **`ksooad/satisfactory-mcp` (MIT) をフォーク**し、Starter Project の `Mods/SatisfactoryMCP/` へ配置。

### 5-2. C++ 実装 & パッケージング（1回 15〜45 秒）
1. `Source/SatisfactoryMCP/Private/McpTools.cpp` に P0（7 RPC）から順に実装を追加。
2. Starter Project ルートで以下を実行して Shipping DLL をビルド:
   ```powershell
   RunUAT.bat -ScriptsForProject=FactoryGame.uproject PackagePlugin `
     -project=FactoryGame.uproject -clientconfig=Shipping -DLCName=SatisfactoryMCP `
     -build -platform=Win64 -nocompileeditor
   ```
3. 生成された `Mods/SatisfactoryMCP/`（`SatisfactoryMCP.uplugin`, `Binaries/Win64/*.dll`, `Content/Paks/*`）を `SatisfactoryMCP-Windows.zip` として GitHub Release に公開。

### 5-3. `SatisfactoryAI` Python 側との接続 & 自動検証
1. `src/satisfactory_ai/deploy.py` の `SATISFACTORY_MCP_V12_ZIP_URL` をフォーク版 Release ZIP URL に差し替え。
2. `src/satisfactory_ai/bridge/mcp_bridge.py` の `_not_supported` プレースホルダ（`move_to`, `harvest_node`, `gather_foliage`, `hand_craft`, `transfer_to_building`, `collect_from_building`, `equip_item`, `engage_creature`, `select_milestone`, `submit_milestone_items`, `launch_milestone`, `reset_power_fuse`）を新 RPC 呼び出しへ接続。
3. 以下の 2 コマンドで **キー/マウス無干渉・チートゼロ・既存セーブ SHA-256 無改変** のまま実ゲーム Tier 1 自律クリアを自動検証:
   ```powershell
   uv run pytest -v
   uv run satisfactory-ai tier1-verify
   ```
