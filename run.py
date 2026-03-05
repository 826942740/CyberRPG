"""
赛博朋克 RPG - n8n 逻辑模拟器

"""

import asyncio
import json
import logging
import sys
import os
from datetime import datetime
from typing import Dict, Any, List, Union
from dataclasses import dataclass, field, asdict

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(level=logging.WARNING)

# ==================== 数据模型 (严格适配输入文件) ====================
@dataclass
class PlayerAttributes:
    strength: int = 0
    agility: int = 0
    intelligence: int = 0
    health_points: int = 100

@dataclass
class InventoryItem:
    item_id: int
    item_name: str
    item_effect: str
    quantity: int = 1
    quality: str = "普通"
    item_type: str = "杂物"

@dataclass
class Modification:
    body_part: str
    mod_name: str = ""
    mod_quality: str = ""
    mod_effect: str = ""
    is_slot_free: bool = True

@dataclass
class NPC:
    npc_id: int
    npc_name: str
    npc_role: str
    description: str
    status: str = ""
    relationship_status: str = "" 

@dataclass
class Currency:
    credits: int = 0

@dataclass
class GameState:
    user_input: str = ""
    player_name: str = "Jason"
    player_attributes: PlayerAttributes = field(default_factory=PlayerAttributes)
    inventory: List[InventoryItem] = field(default_factory=list)
    installed_modifications: List[Modification] = field(default_factory=list)
    currency: Currency = field(default_factory=Currency)
    current_npcs: List[NPC] = field(default_factory=list)
    created_npcs: List[NPC] = field(default_factory=list)
    story_history: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_input": self.user_input,
            "player_name": self.player_name,
            "player_attributes": asdict(self.player_attributes),
            "inventory": [asdict(item) for item in self.inventory],
            "installed_modifications": [asdict(mod) for mod in self.installed_modifications],
            "currency": asdict(self.currency),
            "current_npcs": [asdict(npc) for npc in self.current_npcs],
            "created_npcs": [asdict(npc) for npc in self.created_npcs],
            "story_history": self.story_history,
        }

# ==================== LLM 客户端 ====================
try:
    from llm_client import NodeLLMClients
except ImportError:
    print(" 错误: 找不到 llm_client.py")
    exit(1)

# ==================== 工作流节点 ====================

class WorkflowNodes:
    def __init__(self, llm_clients: NodeLLMClients):
        self.llm = llm_clients
        self.execution_logs = []

    def clear_logs(self):
        self.execution_logs = []

    def _log_node(self, node_name: str, inputs: Any, system_prompt: str, user_prompt: str, output: Any):
        # 记录完整日志，供 output.json 中的 execution_trace 使用
        log_entry = {
            "node_name": node_name,
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "input_data": inputs,
            "prompts": {"system": system_prompt, "user": user_prompt},
            "output_data": output
        }
        self.execution_logs.append(log_entry)

    # --- Node 1: 加载 ---
    def node_load_player_data(self, raw_input: Union[str, Dict, GameState]) -> GameState:
        if isinstance(raw_input, GameState): return raw_input
        state = GameState()
        data = raw_input if isinstance(raw_input, dict) else {}
        if isinstance(raw_input, str):
            try: data = json.loads(raw_input) 
            except: data = {"user_input": raw_input}
            
        state.user_input = data.get('user_input', '')
        state.story_history = data.get('story_history', '') 

        # 严格按照 rpg (4).json 结构加载
        if 'player_attributes' in data: state.player_attributes = PlayerAttributes(**data['player_attributes'])
        if 'inventory' in data: state.inventory = [InventoryItem(**i) for i in data.get('inventory', [])]
        if 'installed_modifications' in data: state.installed_modifications = [Modification(**m) for m in data.get('installed_modifications', [])]
        if 'currency' in data: state.currency = Currency(credits=data['currency'].get('credits', 0))
        if 'current_npcs' in data: state.current_npcs = [NPC(**n) for n in data.get('current_npcs', [])]
        if 'created_npcs' in data: state.created_npcs = [NPC(**n) for n in data.get('created_npcs', [])]
        
        self._log_node("加载玩家数据", "Raw Input", "", "", state.to_dict())
        return state

    # --- Node 2-7: 判断阶段 ---
    
    async def node_worldview_check(self, state: GameState):
        from prompts import WORLDVIEW_CHECK_PROMPT
        # 格式化 Prompt，注入 user_input
        fmt_prompt = WORLDVIEW_CHECK_PROMPT.format(user_input=state.user_input)
        res = await self.llm.worldview_check(fmt_prompt, "") 
        self._log_node("世界观DM判断", {"user_input": state.user_input}, WORLDVIEW_CHECK_PROMPT, fmt_prompt, res)
        return res

    async def node_inventory_check(self, state: GameState):
        from prompts import INVENTORY_CHECK_PROMPT
        inv_str = json.dumps([asdict(i) for i in state.inventory], ensure_ascii=False)
        fmt_prompt = INVENTORY_CHECK_PROMPT.format(inventory=inv_str, user_input=state.user_input)
        res = await self.llm.inventory_check(fmt_prompt, "")
        self._log_node("背包判断", {"inventory": [i.item_name for i in state.inventory], "user_input": state.user_input}, INVENTORY_CHECK_PROMPT, fmt_prompt, res)
        return res

    async def node_modification_check(self, state: GameState):
        from prompts import MODIFICATION_CHECK_PROMPT
        mod_str = json.dumps([asdict(m) for m in state.installed_modifications], ensure_ascii=False)
        fmt_prompt = MODIFICATION_CHECK_PROMPT.format(installed_modifications=mod_str, user_input=state.user_input)
        res = await self.llm.modification_check(fmt_prompt, "")
        self._log_node("改造判断", {"mods": [m.mod_name for m in state.installed_modifications], "user_input": state.user_input}, MODIFICATION_CHECK_PROMPT, fmt_prompt, res)
        return res

    async def node_attribute_check(self, state: GameState):
        from prompts import ATTRIBUTE_CHECK_PROMPT
        attr_str = json.dumps(asdict(state.player_attributes), ensure_ascii=False)
        fmt_prompt = ATTRIBUTE_CHECK_PROMPT.format(player_attributes=attr_str, user_input=state.user_input)
        res = await self.llm.attribute_check(fmt_prompt, "")
        self._log_node("属性判断", {"attr": asdict(state.player_attributes), "user_input": state.user_input}, ATTRIBUTE_CHECK_PROMPT, fmt_prompt, res)
        return res

    async def node_npc_check(self, state: GameState):
        from prompts import NPC_CHECK_PROMPT
        ctx = state.story_history[-1000:]
        cur_npcs = json.dumps([asdict(n) for n in state.current_npcs], ensure_ascii=False)
        cre_npcs = json.dumps([asdict(n) for n in state.created_npcs], ensure_ascii=False)
        
        fmt_prompt = NPC_CHECK_PROMPT.format(story_context=ctx, user_input=state.user_input, current_npcs=cur_npcs, created_npcs=cre_npcs)
        res = await self.llm.npc_check(fmt_prompt, "")
        self._log_node("NPC库判断", {"history_tail": ctx[-100:], "user_input": state.user_input}, NPC_CHECK_PROMPT, fmt_prompt, res)
        return res

    async def node_currency_check(self, state: GameState):
        from prompts import CURRENCY_CHECK_PROMPT
        inv_str = json.dumps([asdict(i) for i in state.inventory], ensure_ascii=False)
        ctx = state.story_history[-1000:]
        fmt_prompt = CURRENCY_CHECK_PROMPT.format(user_input=state.user_input, inventory=inv_str, story_context=ctx)
        res = await self.llm.currency_check(fmt_prompt, "")
        self._log_node("金钱判断", {"credits": state.currency.credits, "user_input": state.user_input}, CURRENCY_CHECK_PROMPT, fmt_prompt, res)
        return res

    # --- Node 8: 整合 ---
    def node_merge_check_results(self, state, wv, inv, mod, attr, npc, curr):
        failures = []
        if not wv.get('valid', True): failures.append(wv.get('reason'))
        if inv.get('item_id') == 0 and '未拥' in inv.get('effect', ''): failures.append(inv.get('effect'))
        if attr.get('need_check') and not attr.get('success'): failures.append(attr.get('description'))
        
        merged = {
            "user_input": state.user_input,
            "story_history": state.story_history,
            "player_attributes": asdict(state.player_attributes),
            "inventory_check": inv,
            "modification_check": mod,
            "attribute_check": attr,
            "npc_check": npc,
            "currency_check": curr,
            "failures": failures
        }
        self._log_node("Code-整合判断结果", "Merged Data", "", "", merged)
        return merged

    # --- Node 9: 剧情生成 ---
    async def node_story_generation(self, merged) -> str:
        from prompts import STORY_GENERATION_PROMPT
        fmt_prompt = STORY_GENERATION_PROMPT.format(
            user_input=merged['user_input'],
            story_context=merged['story_history'][-1000:],
            health_points=merged['player_attributes']['health_points'],
            inventory_check=json.dumps(merged['inventory_check'], ensure_ascii=False),
            currency_check=json.dumps(merged['currency_check'], ensure_ascii=False),
            attribute_check=json.dumps(merged['attribute_check'], ensure_ascii=False),
            modification_check=json.dumps(merged['modification_check'], ensure_ascii=False),
            npc_check=json.dumps(merged['npc_check'], ensure_ascii=False)
        )
        story = await self.llm.story_generation(fmt_prompt, "")
        self._log_node("剧情生成", "Merged State", STORY_GENERATION_PROMPT, fmt_prompt, story)
        return story

    # --- Node 10-14: 变更阶段 (Updates) ---
    
    async def node_inventory_update(self, story: str):
        from prompts import INVENTORY_UPDATE_PROMPT
        fmt_prompt = INVENTORY_UPDATE_PROMPT.format(text=story)
        res = await self.llm.inventory_check(fmt_prompt, "")
        self._log_node("背包变更", {"text": story[:50]}, INVENTORY_UPDATE_PROMPT, fmt_prompt, res)
        return res

    async def node_modification_update(self, story: str, state: GameState):
        from prompts import MODIFICATION_UPDATE_PROMPT
        mod_str = json.dumps([asdict(m) for m in state.installed_modifications], ensure_ascii=False)
        fmt_prompt = MODIFICATION_UPDATE_PROMPT.format(text=story, installed_modifications=mod_str)
        res = await self.llm.modification_check(fmt_prompt, "")
        self._log_node("改造变更", {"text": story[:50]}, MODIFICATION_UPDATE_PROMPT, fmt_prompt, res)
        return res

    async def node_attribute_update(self, story: str):
        from prompts import ATTRIBUTE_UPDATE_PROMPT
        fmt_prompt = ATTRIBUTE_UPDATE_PROMPT.format(latest_story_text=story)
        res = await self.llm.attribute_check(fmt_prompt, "")
        self._log_node("属性变更", {"text": story[:50]}, ATTRIBUTE_UPDATE_PROMPT, fmt_prompt, res)
        return res

    async def node_npc_update(self, story: str, state: GameState):
        from prompts import NPC_UPDATE_PROMPT
        cre_npcs = json.dumps([asdict(n) for n in state.created_npcs], ensure_ascii=False)
        fmt_prompt = NPC_UPDATE_PROMPT.format(created_npcs=cre_npcs, latest_story_text=story)
        res = await self.llm.npc_check(fmt_prompt, "")
        self._log_node("NPC更新", {"text": story[:50]}, NPC_UPDATE_PROMPT, fmt_prompt, res)
        return res

    async def node_currency_update(self, story: str):
        from prompts import CURRENCY_UPDATE_PROMPT
        fmt_prompt = CURRENCY_UPDATE_PROMPT.format(text=story)
        res = await self.llm.currency_check(fmt_prompt, "")
        self._log_node("金币变更", {"text": story[:50]}, CURRENCY_UPDATE_PROMPT, fmt_prompt, res)
        return res

    # --- Node 15: 选项生成 ---
    async def node_options_generation(self, merged, story) -> List[Dict]:
        from prompts import OPTIONS_GENERATION_PROMPT
        fmt_prompt = OPTIONS_GENERATION_PROMPT.format(
            story=story,
            user_input=merged['user_input'],
            inventory_check=json.dumps(merged['inventory_check'], ensure_ascii=False),
            has_npc=merged['npc_check']['has_npc']
        )
        res = await self.llm.options_generation(fmt_prompt, "")
        self._log_node("选项生成", {"story": story[:50]}, OPTIONS_GENERATION_PROMPT, fmt_prompt, res)
        return res


class CyberpunkRPGWorkflow:
    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.environ.get("XAI_API_KEY", "")
        self.llm_clients = NodeLLMClients(self.api_key) if self.api_key else NodeLLMClients("")
        self.nodes = WorkflowNodes(self.llm_clients)
    
    async def run(self, input_data: Union[str, Dict, GameState]) -> Dict[str, Any]:
        self.nodes.clear_logs()
        
        # 1. 加载
        state = self.nodes.node_load_player_data(input_data)
        
        # 2. 判断阶段
        wv_res = await self.nodes.node_worldview_check(state)
        # 如果世界观不通过，也尽量返回标准格式
        if not wv_res.get('valid', True):
             return [{
                 "response": wv_res.get('description'), 
                 "execution_trace": self.nodes.execution_logs
             }]

        inv_res, mod_res, attr_res, npc_res, curr_res = await asyncio.gather(
            self.nodes.node_inventory_check(state),
            self.nodes.node_modification_check(state),
            self.nodes.node_attribute_check(state),
            self.nodes.node_npc_check(state),
            self.nodes.node_currency_check(state),
        )
        
        # 3. 整合与剧情
        merged = self.nodes.node_merge_check_results(state, wv_res, inv_res, mod_res, attr_res, npc_res, curr_res)
        story = await self.nodes.node_story_generation(merged)
        
        # 4. 变更阶段
        inv_up, mod_up, attr_up, npc_up, curr_up = await asyncio.gather(
            self.nodes.node_inventory_update(story),
            self.nodes.node_modification_update(story, state),
            self.nodes.node_attribute_update(story),
            self.nodes.node_npc_update(story, state),
            self.nodes.node_currency_update(story)
        )

        # 5. 选项生成
        options = await self.nodes.node_options_generation(merged, story)

        # 6. 构造 Fang Result 格式输出 (Array wrapping an Object)
        # 严格对应 fang_result.json 的 Key 命名
        result_object = {
            "response": story,
            "three_options": options,
            "player_attributes_update": attr_up,
            "currency_update_2": curr_up,         # 赚取的钱 (Update)
            "inventory_update_2": inv_up,         # 搜刮的物品 (Update)
            "currency_update_1": curr_res,        # 检查的钱 (Check)
            "inventory_update_1": inv_res,        # 检查的物品 (Check)
            "installed_modifications_update": mod_up, # 义体变更 (中文 Key)
            "created_npcs_update": npc_up,        # NPC 变更
            "execution_trace": self.nodes.execution_logs # 完整日志
        }

        # 返回数组格式
        return [result_object]

# ==================== 入口 ====================
async def main():
    api_key = os.environ.get("XAI_API_KEY", "")
    workflow = CyberpunkRPGWorkflow(api_key)
    
    # 默认读取 rpg.json (你可以把 RPG输入文本.json 重命名为 rpg.json)
    json_file = "rpg.json" 
    
    # 支持命令行传参: python main.py RPG输入文本.json
    if len(sys.argv) > 1 and sys.argv[1].endswith('.json'):
        json_file = sys.argv[1]

    if not os.path.exists(json_file):
        # 尝试找 RPG输入文本.json 作为备选
        if os.path.exists("RPG输入文本.json"):
            json_file = "RPG输入文本.json"
        else:
            print(f" 错误: 找不到输入文件 {json_file}")
            return

    print(f" 读取输入: {json_file}")
    with open(json_file, 'r', encoding='utf-8') as f:
        input_data = json.load(f)

    print(" 开始模拟 n8n 工作流...")
    result_array = await workflow.run(input_data)
    
    # 保存结果
    output_file = "output.json"
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(result_array, f, ensure_ascii=False, indent=4)
    
    print(f" 执行完毕！结果已保存至 {output_file}")
    print("   (格式已严格对齐 result.json)")

if __name__ == "__main__":
    asyncio.run(main())