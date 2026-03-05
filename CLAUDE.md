# CyberRPG - 赛博朋克文字跑团游戏

## 项目概述

基于 xAI Grok API 的赛博朋克 2077 风格文字 RPG 游戏。核心架构是一个**多节点 LLM 工作流**（源自 n8n 工作流的 Python 移植），通过多次并行 LLM 调用实现游戏逻辑判定、剧情生成和状态更新。

- **后端**: Python + FastAPI + aiohttp（异步）
- **前端**: 单文件 React 应用（cyber.html），Tailwind CSS + 赛博朋克风格 UI
- **LLM**: xAI Grok API（grok-4-1-fast-non-reasoning / grok-4-1-fast-reasoning / grok-3）
- **启动**: `python server.py` → FastAPI 服务（默认端口 8765）→ 浏览器访问

## 文件说明

| 文件 | 角色 | 说明 |
|------|------|------|
| `test.py` | **主工作流（最新版）** | 全员 JSON 统一版，包含 Prompts + 数据模型 + 业务节点 + 工作流编排。server.py 导入此文件 |
| `server.py` | **Web 服务器** | FastAPI 应用，SSE 流式端点 `/api/game/stream` + 兼容端点 `/api/game`，serve cyber.html |
| `llm_client.py` | **LLM 客户端** | GrokClient（普通/JSON解析）、GrokStreamClient（SSE流式）、NodeLLMClients（各节点专用方法） |
| `cyber.html` | **前端 UI** | 单文件 React 18 应用，游戏界面、状态面板、天气系统、打字机效果 |
| `prompts.py` | **Prompts（旧版）** | 早期 Prompt 文件，被 main.py/run.py 引用。test.py 已内置自己的 Prompts |
| `main.py` | **旧版工作流** | 最早版本，使用 dataclass 返回值 |
| `run.py` | **中间版工作流** | n8n 逻辑模拟器，从 prompts.py 导入 |
| `rpg.json` | **测试输入** | 游戏状态示例 JSON |
| `output.json` | **运行输出** | 工作流执行结果 |
| `script.txt` | **Prompt 设计原稿** | n8n 工作流各节点的完整 Prompt 原文（参考用） |
| `.env` | **环境变量** | 存放 `XAI_API_KEY` |
| `背景/` | **天气背景图** | 4 种天气背景图片 |
| `rpg/`、`venv/` | **Python 虚拟环境** | 不含业务代码 |

## 核心架构：工作流管线

一次玩家行动触发以下管线（`test.py` → `CyberpunkRPGWorkflow.run()`）：

```
[玩家输入]
    │
    ▼
Node 1: 加载玩家数据 (node_load_player_data)  ── JSON → GameState dataclass
    │
    ▼
Node 2: 世界观检查 (node_worldview_check)  ── 串行，拦截魔法/注入/违规输入
    │ valid=false → 返回赛博风格错误描述
    ▼
Node 3-8: 6 个判断节点 ── **asyncio.gather 全部并行**
    ├── 背包判断     (node_inventory_check)         → 物品使用合法性
    ├── 义体判断     (node_modification_check)       → 义体能力匹配
    ├── 属性判断     (node_attribute_check)          → 数值检定（难度阈值 vs 玩家值）
    ├── NPC 判断     (node_npc_check)                → NPC 交互检测
    ├── 金钱收益判断 (node_currency_check)           → 出售/任务收益
    └── 金钱购买判断 (node_currency_purchase_check)  → 购买扣费
    │
    ▼
Node 9: 整合判断结果 (node_merge_check_results)  ── 汇总判定 + 失败列表
    │
    ▼
Node 10: 剧情生成 (node_story_generation)  ── 基于判定报告生成第二人称沉浸式剧情
    │
    ▼
Node 11-16: 6 个更新节点 + 选项 ── **asyncio.gather 全部并行**
    ├── 背包变更     (node_inventory_update)    → 获得/失去的物品
    ├── 义体变更     (node_modification_update)  → 新安装的义体
    ├── 属性变更     (node_attribute_update)     → HP/STR/AGI/INT 变动
    ├── NPC 更新     (node_npc_update)           → NPC 关系图更新
    ├── 金币变更     (node_currency_update)      → 剧情类收益（上限50000）
    └── 选项生成     (node_options_generation)   → 3 个行动选项（6 种类型池）
    │
    ▼
[返回结果] → response(剧情) + three_options + 各更新数据 + execution_trace
```

## 数据模型 (GameState)

```
PlayerAttributes: strength, agility, intelligence, health_points (0-100)
InventoryItem:    item_id, item_name, item_effect, quantity, quality, item_type
Modification:     body_part (眼睛/左臂/右臂/生殖器/腿部/皮肤), mod_name, mod_quality, mod_effect, is_slot_free
NPC:              npc_id, npc_name, npc_role, description, status, relationship_status
Currency:         credits (信用点)
GameState:        以上所有 + user_input + player_name + story_history
```

## LLM 模型分配

| 节点 | 模型 |
|------|------|
| 世界观/背包/NPC/金钱/剧情/选项 | grok-4-1-fast-non-reasoning |
| 义体/属性判断 | grok-4-1-fast-reasoning |
| NPC 更新 | grok-3 |

## 前端架构 (cyber.html)

单文件 React 18 应用（CDN: React + Babel + Tailwind）。

**核心组件**:
- `CyberpunkGame` — 主组件，管理全部游戏状态，处理 API 通信
- `WeatherBg` / `WeatherEffect` — 天气系统（clear/rain/storm/snow 循环），背景图从 `/bg/` 加载
- `StatBar` — 属性条（数字滚动动画 useCounter + 浮动 +/- 弹出）
- `CreditsDisplay` — 信用点显示（滚动动画）
- `processGameResult()` — 核心函数，解析后端返回数据并更新前端 gameState

**通信**: SSE 流式 → `story_chunk`(逐字) → `story_done` → `updates`(状态更新包)

**持久化**: `localStorage` 自动保存/加载 state + logs + options

## 服务器流式架构 (server.py)

5 阶段 SSE 推送：
1. 加载状态 → 解析请求 JSON
2. 世界观检查 → 串行拦截
3. 6 判断并行 → asyncio.gather
4. **剧情流式生成** → GrokStreamClient 逐字推送（用户秒级可见）
5. 6 更新 + 选项并行 → 前端渲染剧情的同时后台处理

## 版本演进

1. `main.py` — 最早版本，dataclass 返回
2. `run.py` — n8n 模拟版，加入 execution_trace，从 prompts.py 导入
3. `test.py` — **当前版本**，Prompts 内置、全 JSON 统一、新增购买判定节点、选项类型修复
4. `server.py` — Web 层，导入 test.py

## 开发注意

- 修改 Prompt → **改 test.py 中的常量**（不是 prompts.py）
- 无 API Key → 自动 mock 模式（llm_client.py `_mock_chat`）
- 货币单位统一为"信用点"/"Credits"，Prompts 禁止"eb"
- 前端 API 地址由 server.py 注入 `LOCAL_API` 变量
- 选项类型池固定 6 种：战斗选项/金钱选项/桃色选项/探索选项/改造选项/整蛊选项
