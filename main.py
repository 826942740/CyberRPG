"""
赛博朋克 RPG 工作流 - Python 终极修复版
"""

import asyncio
import json
import logging
import sys
import os
from datetime import datetime
from typing import Dict, Any, Optional, List, Union
from dataclasses import dataclass, field, asdict

# 尝试导入 dotenv
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ==================== 配置日志 ====================
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s | %(levelname)s | %(name)s | %(message)s',
    datefmt='%H:%M:%S'
)

logger_main = logging.getLogger("主流程")
logger_load = logging.getLogger("加载数据")
logger_worldview = logging.getLogger("世界观判断")
logger_inventory = logging.getLogger("背包判断")
logger_modification = logging.getLogger("改造判断")
logger_attribute = logging.getLogger("属性判断")
logger_npc = logging.getLogger("NPC判断")
logger_money = logging.getLogger("金钱判断")
logger_merge = logging.getLogger("整合结果")
logger_story = logging.getLogger("剧情生成")
logger_options = logging.getLogger("选项生成")
logger_update = logging.getLogger("状态更新")
logger_output = logging.getLogger("最终输出")


# ==================== 数据模型 ====================
@dataclass
class PlayerAttributes:
    strength: int = 65
    agility: int = 80
    intelligence: int = 70
    health_points: int = 100

@dataclass
class InventoryItem:
    item_id: int
    item_name: str
    item_effect: str
    quantity: int
    quality: str
    item_type: str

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
    credits: int = 5000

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

# ==================== 判断结果模型 ====================
@dataclass
class WorldviewCheckResult:
    valid: bool = True
    reason: str = ""
    description: str = ""

@dataclass
class InventoryCheckResult:
    item_id: int = 0
    name: str = ""
    effect: str = "此行为无需使用物品"

@dataclass
class ModificationCheckResult:
    mod_name: str = ""
    effect: str = ""
    description: str = "此行为可用普通人肢体完成"

@dataclass
class AttributeCheckResult:
    need_check: bool = False
    attribute: str = ""
    required: int = 0
    player_value: int = 0
    success: bool = True
    description: str = "该操作不涉及肉体属性检查，直接成功"

@dataclass
class NPCCheckResult:
    npc_name: str = ""
    interaction_type: str = ""
    description: str = "未与任何已知npc交互"
    has_npc: bool = False

@dataclass
class CurrencyCheckResult:
    cost: int = 0
    purpose: str = ""
    description: str = "用户未发生购买行为"


# ==================== LLM 客户端导入 ====================
try:
    from llm_client import GrokClient, NodeLLMClients, LLMConfig, init_clients
except ImportError:
    print("错误: 找不到 llm_client.py")
    exit(1)


# ==================== 工作流节点 ====================

class WorkflowNodes:
    def __init__(self, llm_clients: NodeLLMClients):
        self.llm = llm_clients
        
    def node_load_player_data(self, raw_input: Union[str, Dict]) -> GameState:
        logger_load.info("=" * 50)
        logger_load.info("开始加载玩家数据...")
        
        state = GameState()
        data = {}

        if isinstance(raw_input, dict):
            data = raw_input
        elif isinstance(raw_input, str):
            try:
                if raw_input.strip().startswith('{'):
                    data = json.loads(raw_input)
                else:
                    data = {"user_input": raw_input}
            except json.JSONDecodeError:
                data = {"user_input": raw_input}
        
        state.user_input = data.get('user_input', '')
        state.player_name = data.get('player_name', 'Jason')
        state.story_history = data.get('story_history', '')

        if 'player_attributes' in data:
            pa = data['player_attributes']
            state.player_attributes = PlayerAttributes(
                strength=pa.get('strength', 65),
                agility=pa.get('agility', 80),
                intelligence=pa.get('intelligence', 70),
                health_points=pa.get('health_points', 100)
            )

        if 'inventory' in data and isinstance(data['inventory'], list):
            state.inventory = []
            for item in data['inventory']:
                state.inventory.append(InventoryItem(
                    item_id=item.get('item_id', 0),
                    item_name=item.get('item_name', '未知物品'),
                    item_effect=item.get('item_effect', ''),
                    quantity=item.get('quantity', 1),
                    quality=item.get('quality', '普通'),
                    item_type=item.get('item_type', '杂物')
                ))

        if 'installed_modifications' in data and isinstance(data['installed_modifications'], list):
            state.installed_modifications = []
            for mod in data['installed_modifications']:
                state.installed_modifications.append(Modification(
                    body_part=mod.get('body_part', '未知'),
                    mod_name=mod.get('mod_name', ''),
                    mod_quality=mod.get('mod_quality', ''),
                    mod_effect=mod.get('mod_effect', ''),
                    is_slot_free=mod.get('is_slot_free', True)
                ))

        if 'currency' in data:
            state.currency = Currency(credits=data['currency'].get('credits', 5000))

        if 'current_npcs' in data and isinstance(data['current_npcs'], list):
            state.current_npcs = [NPC(**n) for n in data['current_npcs']]
        
        if 'created_npcs' in data and isinstance(data['created_npcs'], list):
            state.created_npcs = [NPC(**n) for n in data['created_npcs']]

        is_empty_state = (len(state.inventory) == 0 and len(state.installed_modifications) == 0)
        if is_empty_state and not state.story_history:
            logger_load.info("检测到空状态，初始化默认数据...")
            state = self._initialize_default_state(state)
        else:
            logger_load.info("✓ 成功从 JSON 还原游戏状态")

        return state
    
    def _initialize_default_state(self, state: GameState) -> GameState:
        state.player_attributes = PlayerAttributes(65, 80, 70, 78)
        state.inventory = [
            InventoryItem(1, "强尼银手的手枪", "传奇配枪", 1, "传奇", "装备"),
            InventoryItem(2, "高爆手雷", "范围伤害", 3, "高级", "消耗品"),
        ]
        state.currency = Currency(5000)
        return state

    # 节点 2-7
    async def node_worldview_check(self, state: GameState) -> WorldviewCheckResult:
        logger_worldview.info("开始世界观判断...")
        from prompts import WORLDVIEW_CHECK_PROMPT
        try:
            response = await self.llm.worldview_check(WORLDVIEW_CHECK_PROMPT, f"用户输入：{state.user_input}")
            return WorldviewCheckResult(
                valid=response.get("valid", True),
                reason=response.get("reason", ""),
                description=response.get("description", "")
            )
        except Exception:
            return WorldviewCheckResult()

    async def node_inventory_check(self, state: GameState) -> InventoryCheckResult:
        logger_inventory.info("开始背包判断...")
        from prompts import INVENTORY_CHECK_PROMPT
        inv_str = json.dumps([asdict(i) for i in state.inventory], ensure_ascii=False)
        try:
            response = await self.llm.inventory_check(INVENTORY_CHECK_PROMPT, f"背包:{inv_str}\n指令:{state.user_input}")
            return InventoryCheckResult(
                item_id=response.get("item_id", 0),
                name=response.get("name", ""),
                effect=response.get("effect", "此行为无需使用物品")
            )
        except Exception:
            return InventoryCheckResult()

    async def node_modification_check(self, state: GameState) -> ModificationCheckResult:
        logger_modification.info("开始改造判断...")
        from prompts import MODIFICATION_CHECK_PROMPT
        mod_str = json.dumps([asdict(m) for m in state.installed_modifications], ensure_ascii=False)
        try:
            response = await self.llm.modification_check(MODIFICATION_CHECK_PROMPT, f"义体:{mod_str}\n指令:{state.user_input}")
            return ModificationCheckResult(
                mod_name=response.get("mod_name", ""),
                effect=response.get("effect", ""),
                description=response.get("description", "此行为可用普通人肢体完成")
            )
        except Exception:
            return ModificationCheckResult()

    async def node_attribute_check(self, state: GameState) -> AttributeCheckResult:
        logger_attribute.info("开始属性判断...")
        from prompts import ATTRIBUTE_CHECK_PROMPT
        attr_str = json.dumps(asdict(state.player_attributes), ensure_ascii=False)
        try:
            response = await self.llm.attribute_check(ATTRIBUTE_CHECK_PROMPT, f"属性:{attr_str}\n指令:{state.user_input}")
            return AttributeCheckResult(
                need_check=response.get("need_check", False),
                attribute=response.get("attribute", ""),
                required=response.get("required", 0),
                player_value=response.get("player_value", 0),
                success=response.get("success", True),
                description=response.get("description", "该操作不涉及肉体属性检查")
            )
        except Exception:
            return AttributeCheckResult()

    async def node_npc_check(self, state: GameState) -> NPCCheckResult:
        logger_npc.info("开始NPC判断...")
        from prompts import NPC_CHECK_PROMPT
        ctx = state.story_history[-500:]
        try:
            response = await self.llm.npc_check(NPC_CHECK_PROMPT, f"上下文:{ctx}\n指令:{state.user_input}")
            return NPCCheckResult(
                npc_name=response.get("npc_name", ""),
                interaction_type=response.get("interaction_type", ""),
                description=response.get("description", "未与任何已知npc交互"),
                has_npc=response.get("has_npc", False)
            )
        except Exception:
            return NPCCheckResult()

    async def node_currency_check(self, state: GameState) -> CurrencyCheckResult:
        logger_money.info("开始金钱判断...")
        from prompts import CURRENCY_CHECK_PROMPT
        try:
            response = await self.llm.currency_check(CURRENCY_CHECK_PROMPT, f"余额:{state.currency.credits}\n指令:{state.user_input}")
            return CurrencyCheckResult(
                cost=response.get("cost", 0),
                purpose=response.get("purpose", ""),
                description=response.get("description", "用户未发生购买行为")
            )
        except Exception:
            return CurrencyCheckResult()

    # 节点 8
    def node_merge_check_results(self, state, wv, inv, mod, attr, npc, curr):
        logger_merge.info("整合判断结果...")
        failures = []
        if not wv.valid: failures.append({"type":"worldview", "reason": wv.reason})
        if inv.item_id == 0 and "未拥" in inv.effect: failures.append({"type": "inventory", "reason": inv.effect})
        if attr.need_check and not attr.success: failures.append({"type": "attribute", "reason": attr.description})
        
        return {
            "user_input": state.user_input,
            "story_history": state.story_history or "开场...",
            "player_attributes": asdict(state.player_attributes),
            "inventory_check": asdict(inv),
            "modification_check": asdict(mod),
            "attribute_check": asdict(attr),
            "npc_check": asdict(npc),
            "currency_check": asdict(curr),
            "has_failure": len(failures) > 0,
            "failures": failures
        }

    # 节点 9
    async def node_story_generation(self, merged) -> str:
        logger_story.info("生成剧情...")
        from prompts import STORY_GENERATION_PROMPT
        return await self.llm.story_generation(STORY_GENERATION_PROMPT, str(merged))

    # 节点 10
    async def node_options_generation(self, merged, story) -> List[Dict]:
        logger_options.info("生成选项...")
        from prompts import OPTIONS_GENERATION_PROMPT
        return await self.llm.options_generation(OPTIONS_GENERATION_PROMPT, story)

    # 节点 11
    async def node_state_updates(self, state, merged, story) -> Dict:
        logger_update.info("状态更新...")
        updates = {"currency_update": {"earn": 0}}
        if merged['attribute_check']['need_check'] and not merged['attribute_check']['success']:
            updates['attribute_update'] = {"healthpoint": -5, "description": "受轻伤"}
        return updates

    # 节点 12
    def node_final_output(self, state, merged, story, options, updates):
        logger_output.info("生成最终输出...")
        return {
            "response": story,
            "story_history": merged['story_history'] + "\n\n" + story,
            "three_options": options
        }


# ==================== 主工作流 ====================

class CyberpunkRPGWorkflow:
    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.environ.get("XAI_API_KEY", "")
        self.llm_clients = NodeLLMClients(self.api_key) if self.api_key else NodeLLMClients("")
        self.nodes = WorkflowNodes(self.llm_clients)
    
    async def run(self, input_data: Union[str, Dict]) -> Dict[str, Any]:
        state = self.nodes.node_load_player_data(input_data)
        wv_res = await self.nodes.node_worldview_check(state)
        if not wv_res.valid:
            return {"response": wv_res.description, "blocked": True}
        
        inv_res, mod_res, attr_res, npc_res, curr_res = await asyncio.gather(
            self.nodes.node_inventory_check(state),
            self.nodes.node_modification_check(state),
            self.nodes.node_attribute_check(state),
            self.nodes.node_npc_check(state),
            self.nodes.node_currency_check(state),
        )
        
        merged = self.nodes.node_merge_check_results(state, wv_res, inv_res, mod_res, attr_res, npc_res, curr_res)
        story = await self.nodes.node_story_generation(merged)
        options, updates = await asyncio.gather(
            self.nodes.node_options_generation(merged, story),
            self.nodes.node_state_updates(state, merged, story)
        )
        
        return self.nodes.node_final_output(state, merged, story, options, updates)


# ==================== 入口函数 ====================

async def main():
    api_key = os.environ.get("XAI_API_KEY", "")
    if len(sys.argv) > 1 and not sys.argv[1].endswith('.json'):
        api_key = sys.argv[1]

    workflow = CyberpunkRPGWorkflow(api_key)
    
    json_file = None
    for arg in sys.argv:
        if arg.endswith('.json'):
            json_file = arg
            break
            
    if json_file:
        print(f"\n 读取状态文件: {json_file}")
        try:
            with open(json_file, 'r', encoding='utf-8') as f:
                file_content = json.load(f)
            
            # -------------------- 批量模式 (List) --------------------
            if isinstance(file_content, list):
                print(f"检测到列表，开始批量执行 {len(file_content)} 个测试用例...\n")
                all_results = [] # 用于收集所有结果
                
                for i, case in enumerate(file_content):
                    print(f"--- Case {i+1} ---")
                    result = await workflow.run(case)
                    all_results.append(result) # 收集结果
                    print(f"剧情: {result['response'][:50]}...\n")
                
                # 保存批量结果到 output.json
                with open('output.json', 'w', encoding='utf-8') as f:
                    json.dump(all_results, f, ensure_ascii=False, indent=4)
                print(f"\n 批量执行完毕！结果已保存至 output.json")

            # -------------------- 单次模式 (Dict) --------------------
            elif isinstance(file_content, dict):
                print(f"检测到完整状态对象，开始执行单次模拟...\n")
                result = await workflow.run(file_content)
                
                # 打印到控制台 
                print("="*60)
                print("生成剧情:")
                print(result['response'])
                print("-" * 40)
                print("生成选项:")
                
                options = result.get('three_options', [])
                if not options:
                    print("  (无选项生成)")
                else:
                    for i, opt in enumerate(options):
                        text = (opt.get('text') or opt.get(f'option{i+1}') or opt.get('option1') or "未知选项")
                        
                        raw_tag = (opt.get('label') or opt.get('type') or opt.get('category') or opt.get('description') or "")
                        
                        # 清洗标签逻辑
                        final_tag = "通用选项"
                        if "战斗" in raw_tag: final_tag = "战斗选项"
                        elif "金钱" in raw_tag: final_tag = "金钱选项"
                        elif "桃色" in raw_tag: final_tag = "桃色选项"
                        elif "探索" in raw_tag: final_tag = "探索选项"
                        elif "改造" in raw_tag: final_tag = "改造选项"
                        elif "整蛊" in raw_tag: final_tag = "整蛊选项"
                        elif final_tag == "通用选项":
                            if any(k in text for k in ["枪", "杀", "打", "击", "战", "攻"]): final_tag = "战斗选项"
                            elif any(k in text for k in ["搜", "找", "看", "查", "骇入", "破解"]): final_tag = "探索选项"
                            elif any(k in text for k in ["买", "卖", "钱", "贿赂"]): final_tag = "金钱选项"
                            elif any(k in text for k in ["色", "诱", "吻", "摸"]): final_tag = "桃色选项"
                        
                        print(f"[{i+1}] {text}  [{final_tag}]")
                
                print("="*60)

                # 保存单次结果到 output.json
                with open('output.json', 'w', encoding='utf-8') as f:
                    json.dump(result, f, ensure_ascii=False, indent=4)
                print(f"\n 执行完毕！完整结果已保存至 output.json")
                
        except Exception as e:
            print(f"读取或执行失败: {e}")
            import traceback
            traceback.print_exc()
    else:
        print("请提供 JSON 文件路径，例如: python main.py rpg.json")

if __name__ == "__main__":
    asyncio.run(main())