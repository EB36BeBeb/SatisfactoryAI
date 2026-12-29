> 🌐 **言語 / Language**: **日本語 (デフォルト)** | [English](en/BRIDGE_PROTOCOL.md) | [🤖 AGENTS.md (LLMエージェント用手順書)](../AGENTS.md)

# ゲームブリッジプロトコル仕様書 (Live FRM + SatisfactoryMCP & SML TCP RPC)

`SatisfactoryAI` は単一の抽象インターフェース `GameBridge` の背後に、以下の 3 種類の実ゲーム通信プロトコル（およびオフライン `MockSatisfactoryBridge`）を統合しています。

---

## 1. 座標系・単位変換ルール

| 項目 | `satisfactory_ai` ドメイン | SatisfactoryMCP v1.1.0 | FicsitRemoteMonitoring (FRM) / UE | 変換式 |
| :--- | :--- | :--- | :--- | :--- |
| 長さ単位 | メートル (`m`, `float`) | メートル (`m`, `float`) | センチメートル (`cm`) | `UE_cm = AI_m * 100.0` |
| 垂直軸 | `+Z` Up | `+Z` Up | `+Z` Up | 同一（Unreal KillZ = `-20.0 m`） |
| 回転角 | `yaw_deg` (度, `0〜360°`) | `yawDegrees` / `yaw` | `location.rotation` | 同一 |

---

## 2. 稼働中のライブ純粋 API プロトコル (Phase 2a — 推奨)

OS キーボード・マウス入力を一切使わず、**5〜30 ms** の低遅延バックグラウンド HTTP 通信のみで観測と操作を完結します。

### 2-1. 観測側: FicsitRemoteMonitoring (FRM) HTTP REST

- **デフォルトエンドポイント**: `http://127.0.0.1:8080`
- **実装クラス**: `FrmLiveGameBridge` (`src/satisfactory_ai/bridge/frm_bridge.py`)
- **主な読み取りエンドポイント (`GET`)**:
  - `/getSessionInfo` — アクティブセッション名（`SaveFileGuard` 保護対象との照合に使用）
  - `/getPlayer` — プレイヤー位置(`cm`)・向き・HP・インベントリ
  - `/getResourceNode` — 全資源ノードの座標・純度・採掘機設置有無
  - `/getFactory`, `/getExtractor`, `/getGenerators` — 稼働中の工場設備一覧
  - `/getPower` — 電力サーキット容量・消費・最大需要・ヒューズ状態
  - `/getSchematics`, `/getModList` — 解放済みマイルストーンおよび導入 Mod 一覧

### 2-2. 操作側: SatisfactoryMCP v1.1.0 HTTP JSON-RPC 2.0

- **デフォルトエンドポイント**: `POST http://127.0.0.1:8898/mcp`
- **認証ヘッダ**: `Authorization: Bearer <mcp_token>`（`mcp_token.txt` 自動検出または `SATISFACTORY_MCP_TOKEN` 環境変数）
- **実装クラス**: `McpLiveGameBridge` (`src/satisfactory_ai/bridge/mcp_bridge.py`)
- **主要 MCP ツール (`tools/call`)**:
  - `get_game_info`, `get_player_state`, `get_ground_z`, `get_machine_status`
  - `teleport_player` — キャラクター座標移動（実測 ~6 ms）
  - `build` — ホログラム検証および建物建設（実測 ~29 ms）
  - `set_recipe` — 機械のレシピ設定（ローカライズ表示名対応、実測 ~11 ms）
  - `wire` — 電力ソケット間の送電線接続（実測 ~18 ms）
  - `build_belt` — 入出力ソケット間のコンベアベルト接続（実測 ~25 ms）
  - `dismantle` — 指定位置近傍の建物解体（実測 ~29 ms）
  - `give_item`, `set_phase` — サンドボックス検証用ヘルパー

> **SatisfactoryMCP v1.1.0 実装上の重要注意点**:
> - `build` で実際に建設する際は `"dry_run"` キーを**省略**してください（`"dry_run": false` を明示送信すると v1.1.0 側で dryRun 扱いになります）。`McpLiveGameBridge.place_building()` はこれを自動処理し、`"built" in payload` を厳格検証します。
> - Unreal KillZ（`-20.0 m`）未満への配置を避けるため、常に `get_ground_z` で `gz > -15.0 m` を確認してください。

---

## 3. カスタム SML C++ TCP ソケットプロトコル (Phase 2b 拡張規格)

手作業クラフト・燃料投入・HUB 納品まで完全カバーする独自 C++ プラグイン向けの TCP JSON-RPC 2.0 規格です。

- **実装クライアント**: `SmlSocketBridgeClient` (`src/satisfactory_ai/bridge/sml_client.py`)
- **トランスポート**: 改行区切り (`\n`) UTF-8 JSON-RPC 2.0 over TCP（デフォルト `127.0.0.1:15777`）
- **Unreal スレッディング規約**: ソケット受信は `FRunnable` ワーカースレッドで行い、`UWorld` / `AActor` / `AFGBuildable` 操作は必ず `ENamedThreads::GameThread` へマーシャリングして応答します。

| カテゴリ | RPC メソッド |
| :--- | :--- |
| 観測 | `world.get_snapshot`, `world.wait_and_snapshot` |
| 移動・採集・手作業 | `player.move_to`, `player.harvest_node`, `player.gather_foliage`, `player.hand_craft` |
| 建設・配線・在庫 | `factory.place_building`, `factory.set_recipe`, `factory.connect_conveyor`, `factory.connect_power`, `power.reset_fuse`, `inventory.transfer_to_building`, `inventory.collect_from_building`, `factory.dismantle` |
| HUB / 軌道エレベータ | `hub.select_milestone`, `hub.submit_items`, `hub.launch_pod` |

---

## 4. 標準レスポンス & エラーコード (`ActionResult`)

すべての `GameBridge` アクションは統一モデル `ActionResult` を返します。

```json
{
  "ok": true,
  "code": "OK",
  "message": "Built Desc_SmelterMk1_C (mcp_smelter_1) via MCP API in 28.9 ms",
  "entity_id": "mcp_smelter_1",
  "payload": {}
}
```

失敗時は `ok: false` と共に以下の `BridgeErrorCode` を返し、上位のスキル層・LLM が自動リカバリできます。

- `CONNECTION_ERROR` / `INVALID_TARGET` / `OUT_OF_RANGE` / `NODE_OCCUPIED`
- `COLLISION_DETECTED`（ホログラム干渉 — 別座標リトライ）
- `INSUFFICIENT_ITEMS`（資材不足 — ブートストラップ採集・製作を誘発）
- `LOCKED_TECH` / `INVALID_RECIPE`
- `PORT_ALREADY_CONNECTED` / `INVALID_PORT`
- `POWER_CONNECTION_LIMIT`（電柱 4 接続超過 — 電柱スパイン増設を誘発）
- `POWER_TRIPPED`（電力過負荷 — 発電機増設 + ヒューズ復旧を誘発）
