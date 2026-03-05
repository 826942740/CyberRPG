"""
赛博朋克 RPG - FastAPI 服务器（流式优化版）
架构：SSE流式推送 + 更新节点与选项并行
"""

import asyncio
import json
import os
import sys
import socket
import time
from pathlib import Path

# ── 依赖检查 ──────────────────────────────────────────────────────────────────
def check_and_install(package, import_name=None):
    import_name = import_name or package
    try:
        __import__(import_name)
    except ImportError:
        print(f" 正在安装 {package}...")
        ret = os.system(f"{sys.executable} -m pip install {package} -q")
        if ret != 0:
            print(f" 自动安装失败，请手动运行: pip install {package}")
            sys.exit(1)

check_and_install("fastapi")
check_and_install("uvicorn")
check_and_install("python-multipart")

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

# ── 加载游戏工作流 ────────────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

try:
    from test import CyberpunkRPGWorkflow, STORY_GENERATION_PROMPT
    from llm_client import GrokStreamClient
    workflow = CyberpunkRPGWorkflow()
    WORKFLOW_LOADED = True
    WORKFLOW_ERROR = None
    print("游戏工作流加载成功（流式版）")
except Exception as e:
    WORKFLOW_LOADED = False
    WORKFLOW_ERROR = str(e)
    print(f"  工作流加载失败: {e}")

# ── 读取前端 HTML ──────────────────────────────────────────────────────────────
HTML_FILE = Path(__file__).parent / "cyber.html"
BG_DIR = Path(__file__).parent / "背景"

def build_frontend_html(api_base_url: str) -> str:
    if not HTML_FILE.exists():
        return "<h1>找不到 cyber.html</h1>"

    html = HTML_FILE.read_text(encoding="utf-8")

    # 只注入 LOCAL_API 地址，其余逻辑已内置在 cyber.html 中
    injection = f"""
// ── AUTO-INJECTED BY server.py ───────────────────────────────────────────────
const LOCAL_API = "{api_base_url}/api/game/stream";
// ─────────────────────────────────────────────────────────────────────────────
"""
    html = html.replace('<script type="text/babel">', '<script type="text/babel">\n' + injection)
    return html


# ── FastAPI 应用 ──────────────────────────────────────────────────────────────
app = FastAPI(title="赛博朋克 RPG Server (Streaming)")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 挂载背景图静态目录
if BG_DIR.exists():
    app.mount("/bg", StaticFiles(directory=str(BG_DIR)), name="backgrounds")


@app.get("/", response_class=HTMLResponse)
async def serve_frontend(request: Request):
    base = str(request.base_url).rstrip("/")
    html = build_frontend_html(base)
    return HTMLResponse(content=html)


@app.post("/api/game/stream")
async def game_stream_endpoint(request: Request):
    """
    SSE 流式端点
    事件类型:
      story_chunk  - 剧情文字片段（逐字推送）
      story_done   - 剧情完成
      updates      - 所有更新数据（选项/属性/背包/货币/义体/NPC）
      error        - 错误信息
    """
    if not WORKFLOW_LOADED:
        async def err_gen():
            yield f'data: {json.dumps({"type":"error","message":f"工作流未加载: {WORKFLOW_ERROR}"})}\n\n'
        return StreamingResponse(err_gen(), media_type="text/event-stream")

    body = await request.json()

    async def event_stream():
        try:
            nodes = workflow.nodes

            # ── 阶段1: 加载状态 ───────────────────────────────────────────
            t_total = time.time()
            state = nodes.node_load_player_data(body)
            action = body.get('user_input', '?')[:30]
            print(f"\n{'='*55}")
            print(f"  [ACTION] {action}")
            print(f"{'='*55}")

            # ── 阶段2: 世界观检查（串行，快速）───────────────────────────
            t0 = time.time()
            wv_res = await nodes.node_worldview_check(state)
            print(f"  [世界观检查]   {time.time()-t0:.1f}s")
            yield 'data: {"type":"progress","message":"世界观校验完成，正在并行判定..."}' + "\n\n"
            if not wv_res.get('valid', True):
                msg = wv_res.get("description", "世界观检定失败")
                yield f'data: {json.dumps({"type":"story_chunk","text":msg}, ensure_ascii=False)}\n\n'
                yield f'data: {json.dumps({"type":"story_done"})}\n\n'
                yield f'data: {json.dumps({"type":"updates","data":{}})}\n\n'
                return

            # ── 阶段3: 6个判断节点并行 ───────────────────────────────────
            t0 = time.time()
            inv_res, mod_res, attr_res, npc_res, curr_res, currency_purchase_res = \
                await asyncio.gather(
                    nodes.node_inventory_check(state),
                    nodes.node_modification_check(state),
                    nodes.node_attribute_check(state),
                    nodes.node_npc_check(state),
                    nodes.node_currency_check(state),
                    nodes.node_currency_purchase_check(state),
                )
            print(f"  [6判断并行]    {time.time()-t0:.1f}s  (背包/义体/属性/NPC/收益/购买)")
            yield 'data: {"type":"progress","message":"背包/义体/属性/NPC/经济判定完成"}' + "\n\n"
            yield 'data: {"type":"progress","message":"正在生成剧情，首字即将到达..."}' + "\n\n"

            merged = nodes.node_merge_check_results(
                state, wv_res, inv_res, mod_res, attr_res, npc_res, curr_res, currency_purchase_res
            )

            # ── 阶段4: 剧情流式生成（用户立刻看到文字）──────────────────
            combined_currency = {
                "purchase": merged.get('currency_purchase', {}),
                "earn": merged['currency_check']
            }
            story_prompt = STORY_GENERATION_PROMPT.format(
                user_input=merged['user_input'],
                story_context=merged['story_history'],
                health_points=merged['player_attributes']['health_points'],
                credits=merged.get('currency', {}).get('credits', merged['player_attributes'].get('credits', 0)),
                inventory_check=json.dumps(merged['inventory_check'], ensure_ascii=False),
                currency_check=json.dumps(combined_currency, ensure_ascii=False),
                attribute_check=json.dumps(merged['attribute_check'], ensure_ascii=False),
                modification_check=json.dumps(merged['modification_check'], ensure_ascii=False),
                npc_check=json.dumps(merged['npc_check'], ensure_ascii=False),
            )

            api_key = os.environ.get("XAI_API_KEY", "")
            stream_client = GrokStreamClient(api_key)
            story_text = ""

            t0 = time.time()
            t_first_chunk = None
            async for chunk in stream_client.chat_stream(story_prompt, ""):
                if t_first_chunk is None:
                    t_first_chunk = time.time()
                story_text += chunk
                yield f'data: {json.dumps({"type":"story_chunk","text":chunk}, ensure_ascii=False)}\n\n'

            yield f'data: {json.dumps({"type":"story_done"})}\n\n'
            t_story = time.time() - t0
            t_ttfb = (t_first_chunk - t0) if t_first_chunk else 0
            print(f"  [剧情生成]     {t_story:.1f}s  (首字 {t_ttfb:.1f}s, 共{len(story_text)}字)")

            # ── 阶段5: 6个更新 + 选项 全部并行（与前端渲染剧情同时进行）──
            t0 = time.time()
            inv_up, mod_up, attr_up, npc_up, curr_up, options = await asyncio.gather(
                nodes.node_inventory_update(story_text),
                nodes.node_modification_update(story_text, state),
                nodes.node_attribute_update(story_text),
                nodes.node_npc_update(story_text, state),
                nodes.node_currency_update(story_text),
                nodes.node_options_generation(merged, story_text),
            )
            print(f"  [6更新并行]    {time.time()-t0:.1f}s  (背包/义体/属性/NPC/货币/选项)")

            # 收益上限 50000
            if curr_up and isinstance(curr_up, dict) and curr_up.get("earn"):
                curr_up["earn"] = min(int(curr_up["earn"]), 50000)

            updates = {
                "three_options": options,
                "player_attributes_update": attr_up,
                "currency_update": curr_up,
                "inventory_update": inv_up,
                "currency_purchase": currency_purchase_res,
                "inventory_check": inv_res,
                "attribute_check": attr_res,
                "modification_check": mod_res,
                "npc_check": npc_res,
                "currency_check": curr_res,
                "installed_modifications_update": mod_up,
                "created_npcs_update": npc_up,
            }

            yield f'data: {json.dumps({"type":"updates","data":updates}, ensure_ascii=False)}\n\n'
            print(f"  {'─'*45}")
            print(f"  [总耗时]       {time.time()-t_total:.1f}s")
            print(f"  [用户体感]     ~{t_ttfb:.1f}s 开始看到文字")
            print(f"{'='*55}\n")

        except Exception as e:
            import traceback
            yield f'data: {json.dumps({"type":"error","message":str(e)})}\n\n'

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )


# 兼容旧的非流式端点
@app.post("/api/game")
async def game_endpoint(request: Request):
    if not WORKFLOW_LOADED:
        return JSONResponse(status_code=503, content={"error": f"工作流未加载: {WORKFLOW_ERROR}"})
    try:
        body = await request.json()
        result = await workflow.run(body)
        return JSONResponse(content=result)
    except Exception as e:
        import traceback
        return JSONResponse(status_code=500, content={"error": str(e), "trace": traceback.format_exc()})


@app.get("/health")
async def health():
    return {"status": "ok", "workflow_loaded": WORKFLOW_LOADED, "streaming": True}


# ── 启动入口 ──────────────────────────────────────────────────────────────────
def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

def print_banner(port: int):
    ip = get_local_ip()
    print("\n" + "="*60)
    print("    赛博朋克 RPG 服务器（流式优化版）")
    print("="*60)
    print(f"\n   本机访问:    http://127.0.0.1:{port}")
    print(f"   局域网访问:  http://{ip}:{port}")
    print(f"\n   流式端点:    POST /api/game/stream")
    print(f"   兼容端点:    POST /api/game")
    print("\n   分享方式:")
    print(f"     同WiFi: http://{ip}:{port}")
    print(f"     公网:   ngrok http {port}")
    print("\n    按 Ctrl+C 停止")
    print("="*60 + "\n")

if __name__ == "__main__":
    PORT = int(os.environ.get("PORT", 8765))
    print_banner(PORT)
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")