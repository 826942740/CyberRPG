"""
赛博朋克 RPG - LLM 客户端
支持 xAI Grok API 真实调用
"""

import os
import json
import asyncio
import aiohttp
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
import logging

logger = logging.getLogger(" LLM")


@dataclass
class LLMConfig:
    """LLM 配置"""
    api_key: str = ""
    base_url: str = "https://api.x.ai/v1"
    
    # 模型配置 - 与 n8n 工作流一致
    default_model: str = "grok-4-1-fast-non-reasoning"  # 默认模型
    reasoning_model: str = "grok-4-1-fast-reasoning"     # 推理模型（用于属性判断等）
    story_model: str = "grok-4-1-fast-non-reasoning"     # 剧情生成模型
    npc_update_model: str = "grok-3"                      # NPC更新模型
    
    max_tokens: int = 4096
    temperature: float = 0.7
    timeout: int = 300  # 超时时间


class GrokClient:
    """
    xAI Grok API 客户端 - 真实调用版本
    """
    
    def __init__(self, config: Optional[LLMConfig] = None, api_key: Optional[str] = None):
        self.config = config or LLMConfig()
        
        # 优先使用传入的 api_key
        if api_key:
            self.config.api_key = api_key
        # 其次从环境变量读取
        elif not self.config.api_key:
            self.config.api_key = os.environ.get("XAI_API_KEY", "")
        
        if not self.config.api_key:
            logger.warning(" 未设置 API Key，请通过参数或环境变量 XAI_API_KEY 设置")
            self._mock_mode = True
        else:
            self._mock_mode = False
            # 隐藏 API Key 显示
            masked_key = self.config.api_key[:8] + "..." + self.config.api_key[-4:] if len(self.config.api_key) > 12 else "***"
            logger.info(f"✓ Grok API 客户端初始化完成")
            logger.info(f"  API Key: {masked_key}")
            logger.info(f"  默认模型: {self.config.default_model}")
    
    async def chat(
        self,
        system_prompt: str,
        user_message: str,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        """
        发送聊天请求到 xAI Grok API
        
        Args:
            system_prompt: 系统提示词
            user_message: 用户消息
            model: 模型名称（可选，默认使用 grok-4-1-fast-non-reasoning）
            temperature: 温度（可选）
            max_tokens: 最大 token 数（可选）
        
        Returns:
            模型响应文本
        """
        if self._mock_mode:
            logger.warning("使用模拟模式（未设置 API Key）")
            return await self._mock_chat(system_prompt, user_message)
        
        model = model or self.config.default_model
        temperature = temperature if temperature is not None else self.config.temperature
        max_tokens = max_tokens or self.config.max_tokens
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.api_key}"
        }
        
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        
        logger.info(f" 调用 API: {model}")
        logger.debug(f"  System Prompt: {system_prompt}...")
        logger.debug(f"  User Message: {user_message}...")
        
        proxy = os.environ.get("https_proxy") or os.environ.get("http_proxy") or None
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.config.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    proxy=proxy,
                    timeout=aiohttp.ClientTimeout(total=self.config.timeout, connect=30, sock_read=120)
                ) as response:
                    response_text = await response.text()
                    
                    if response.status != 200:
                        logger.error(f" API 错误: {response.status}")
                        logger.error(f"   响应: {response_text}")
                        raise Exception(f"API Error: {response.status} - {response_text}")
                    
                    data = json.loads(response_text)
                    content = data["choices"][0]["message"]["content"]
                    
                    # 统计 token 使用
                    usage = data.get("usage", {})
                    prompt_tokens = usage.get("prompt_tokens", 0)
                    completion_tokens = usage.get("completion_tokens", 0)
                    
                    logger.info(f" 收到响应: {len(content)} 字符 (tokens: {prompt_tokens}+{completion_tokens})")
                    logger.debug(f"  响应内容: {content}...")
                    
                    return content
                    
        except asyncio.TimeoutError:
            logger.error(f" API 请求超时 ({self.config.timeout}秒)")
            raise
        except aiohttp.ClientError as e:
            logger.error(f" 网络错误: {e}")
            raise
        except json.JSONDecodeError as e:
            logger.error(f" JSON 解析错误: {e}")
            raise
        except Exception as e:
            logger.error(f" API 请求失败: {e}")
            raise
    
    async def chat_json(
        self,
        system_prompt: str,
        user_message: str,
        default_schema: Dict[str, Any],
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        发送聊天请求并解析 JSON 响应
        
        Args:
            system_prompt: 系统提示词
            user_message: 用户消息
            default_schema: 默认返回结构（解析失败时使用）
            model: 模型名称（可选）
        
        Returns:
            解析后的 JSON 对象
        """
        response = await self.chat(system_prompt, user_message, model=model)
        
        # 尝试解析 JSON
        try:
            # 清理可能的 markdown 代码块
            clean_response = response.strip()
            if clean_response.startswith("```json"):
                clean_response = clean_response[7:]
            if clean_response.startswith("```"):
                clean_response = clean_response[3:]
            if clean_response.endswith("```"):
                clean_response = clean_response[:-3]
            clean_response = clean_response.strip()
            
            # 尝试找到 JSON 对象或数组
            # 有时候模型会在 JSON 前后添加额外文本
            json_start = -1
            json_end = -1
            
            # 查找 { 或 [
            for i, char in enumerate(clean_response):
                if char in '{[':
                    json_start = i
                    break
            
            if json_start >= 0:
                # 从后向前查找对应的 } 或 ]
                bracket_map = {'{': '}', '[': ']'}
                target_end = bracket_map[clean_response[json_start]]
                for i in range(len(clean_response) - 1, json_start - 1, -1):
                    if clean_response[i] == target_end:
                        json_end = i + 1
                        break
            
            if json_start >= 0 and json_end > json_start:
                json_str = clean_response[json_start:json_end]
                return json.loads(json_str)
            else:
                return json.loads(clean_response)
                
        except json.JSONDecodeError as e:
            logger.warning(f" JSON 解析失败: {e}")
            logger.warning(f"   原始响应: {response}...")
            return default_schema
    
    async def _mock_chat(self, system_prompt: str, user_message: str) -> str:
        """
        模拟模式 - 用于测试（无 API Key 时使用）
        """
        await asyncio.sleep(0.1)  # 模拟网络延迟
        
        # 根据 prompt 内容返回不同的模拟响应
        if "世界观" in system_prompt or "判定法则" in system_prompt:
            return json.dumps({
                "valid": True,
                "reason": "",
                "description": ""
            }, ensure_ascii=False)
        
        elif "背包" in system_prompt or "Inventory" in system_prompt:
            return json.dumps({
                "item_id": 0,
                "name": "",
                "effect": "此行为无需使用物品"
            }, ensure_ascii=False)
        
        elif "义体" in system_prompt or "Cyberware" in system_prompt:
            return json.dumps({
                "mod_name": "",
                "effect": "",
                "description": "此行为可用普通人肢体完成"
            }, ensure_ascii=False)
        
        elif "属性" in system_prompt and "Arbiter" in system_prompt:
            return json.dumps({
                "need_check": False,
                "attribute": "",
                "required": 0,
                "player_value": 0,
                "success": True,
                "description": "该操作不涉及肉体属性检查，直接成功"
            }, ensure_ascii=False)
        
        elif "NPC" in system_prompt and "Interaction" in system_prompt:
            return json.dumps({
                "npc_name": "",
                "interaction_type": "",
                "description": "未与任何已知npc交互",
                "has_npc": False
            }, ensure_ascii=False)
        
        elif "金钱" in system_prompt or "Asset" in system_prompt:
            return json.dumps({
                "cost": 0,
                "purpose": "",
                "description": "用户未发生购买行为"
            }, ensure_ascii=False)
        
        elif "选项" in system_prompt or "option" in system_prompt.lower():
            return json.dumps([
                {"option1": "继续探索周围环境", "description": "探索选项"},
                {"option2": "找个地方休息一下", "description": "金钱选项"},
                {"option3": "直接硬上，用拳头说话", "description": "战斗选项"}
            ], ensure_ascii=False)
        
        else:
            # 默认返回剧情文本
            return f"""霓虹灯在潮湿的空气中投下斑驳的光影。

你的动作干净利落——这个念头刚在脑海中闪过，身体就已经开始行动。在新巴比伦，犹豫就意味着死亡。

远处传来无人机的嗡鸣声和不知哪个巷子里的枪声。这就是日常，这就是生活。

你继续前行，目光警觉地扫视着四周的每一个角落。"""


# ==================== 节点专用客户端 ====================

class NodeLLMClients:
    """
    为每个节点提供专用的 LLM 客户端
    与 n8n 工作流中的模型配置一致
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.base_config = LLMConfig(api_key=api_key)
        
        # 创建不同配置的客户端
        self._default_client = GrokClient(self.base_config)
    
    @property
    def client(self) -> GrokClient:
        """获取默认客户端"""
        return self._default_client
    
    # ---- 世界观判断 ----
    async def worldview_check(self, system_prompt: str, user_message: str) -> Dict:
        """世界观判断 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat_json(
            system_prompt, 
            user_message,
            {"valid": True, "reason": "", "description": ""},
            model="grok-4-1-fast-non-reasoning"
        )
    
    # ---- 背包判断 ----
    async def inventory_check(self, system_prompt: str, user_message: str) -> Dict:
        """背包判断 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"item_id": 0, "name": "", "effect": "此行为无需使用物品"},
            model="grok-4-1-fast-non-reasoning"
        )
    
    # ---- 改造判断 ----
    async def modification_check(self, system_prompt: str, user_message: str) -> Dict:
        """改造判断 - 使用 grok-4-1-fast-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"mod_name": "", "effect": "", "description": "此行为可用普通人肢体完成"},
            model="grok-4-1-fast-reasoning"
        )
    
    # ---- 属性判断 ----
    async def attribute_check(self, system_prompt: str, user_message: str) -> Dict:
        """属性判断 - 使用 grok-4-1-fast-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"need_check": False, "attribute": "", "required": 0, "player_value": 0, "success": True, "description": ""},
            model="grok-4-1-fast-reasoning"
        )
    
    # ---- NPC判断 ----
    async def npc_check(self, system_prompt: str, user_message: str) -> Dict:
        """NPC判断 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"npc_name": "", "interaction_type": "", "description": "未与任何已知npc交互", "has_npc": False},
            model="grok-4-1-fast-non-reasoning"
        )
    
    # ---- 金钱判断 ----
    async def currency_check(self, system_prompt: str, user_message: str) -> Dict:
        """金钱判断 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"cost": 0, "purpose": "", "description": "用户未发生购买行为"},
            model="grok-4-1-fast-non-reasoning"
        )
    
    # ---- 剧情生成 ----
    async def story_generation(self, system_prompt: str, user_message: str) -> str:
        """剧情生成 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat(
            system_prompt,
            user_message,
            model="grok-4-1-fast-non-reasoning"
        )
    
    # ---- 选项生成 ----
    async def options_generation(self, system_prompt: str, user_message: str) -> List[Dict]:
        """选项生成 - 使用 grok-4-1-fast-non-reasoning"""
        result = await self._default_client.chat_json(
            system_prompt,
            user_message,
            [
                {"option1": "继续探索", "description": "探索选项"},
                {"option2": "休息一下", "description": "金钱选项"},
                {"option3": "战斗", "description": "战斗选项"}
            ],
            model="grok-4-1-fast-non-reasoning"
        )
        return result if isinstance(result, list) else [result]
    
    # ---- 背包变更 ----
    async def inventory_update(self, system_prompt: str, user_message: str) -> List[Dict]:
        """背包变更 - 使用 grok-4-1-fast-non-reasoning"""
        result = await self._default_client.chat_json(
            system_prompt,
            user_message,
            [],
            model="grok-4-1-fast-non-reasoning"
        )
        return result if isinstance(result, list) else []
    
    # ---- 改造变更 ----
    async def modification_update(self, system_prompt: str, user_message: str) -> List[Dict]:
        """改造变更 - 使用 grok-4-1-fast-non-reasoning"""
        result = await self._default_client.chat_json(
            system_prompt,
            user_message,
            [],
            model="grok-4-1-fast-non-reasoning"
        )
        return result if isinstance(result, list) else []
    
    # ---- 属性变更 ----
    async def attribute_update(self, system_prompt: str, user_message: str) -> Dict:
        """属性变更 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"strength": 0, "agility": 0, "intelligence": 0, "healthpoint": 0, "description": ""},
            model="grok-4-1-fast-non-reasoning"
        )
    
    # ---- NPC更新 ----
    async def npc_update(self, system_prompt: str, user_message: str) -> List[Dict]:
        """NPC更新 - 使用 grok-3"""
        result = await self._default_client.chat_json(
            system_prompt,
            user_message,
            [],
            model="grok-3"
        )
        return result if isinstance(result, list) else []
    
    # ---- 金币变更 ----
    async def currency_update(self, system_prompt: str, user_message: str) -> Dict:
        """金币变更 - 使用 grok-4-1-fast-non-reasoning"""
        return await self._default_client.chat_json(
            system_prompt,
            user_message,
            {"earn": 0, "description": ""},
            model="grok-4-1-fast-non-reasoning"
        )


# ==================== 便捷函数 ====================

_default_client: Optional[GrokClient] = None
_node_clients: Optional[NodeLLMClients] = None


def init_clients(api_key: str):
    """初始化所有客户端"""
    global _default_client, _node_clients
    config = LLMConfig(api_key=api_key)
    _default_client = GrokClient(config)
    _node_clients = NodeLLMClients(api_key)
    return _node_clients


def get_client() -> GrokClient:
    """获取默认 LLM 客户端"""
    global _default_client
    if _default_client is None:
        _default_client = GrokClient()
    return _default_client


def get_node_clients() -> NodeLLMClients:
    """获取节点专用客户端"""
    global _node_clients
    if _node_clients is None:
        api_key = os.environ.get("XAI_API_KEY", "")
        _node_clients = NodeLLMClients(api_key)
    return _node_clients


# ==================== 测试 ====================

async def test_client():
    """测试 LLM 客户端"""
    import sys
    
    # 从命令行参数或环境变量获取 API Key
    api_key = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("XAI_API_KEY", "")
    
    if not api_key:
        print("请提供 API Key:")
        print("  python llm_client.py <your-api-key>")
        print("  或设置环境变量 XAI_API_KEY")
        return
    
    print("=" * 60)
    print("测试 xAI Grok API 客户端")
    print("=" * 60)
    
    client = GrokClient(LLMConfig(api_key=api_key))
    
    # 测试 1: 简单对话
    print("\n[测试 1] 简单对话...")
    try:
        response = await client.chat(
            "你是一个赛博朋克风格的AI助手，用简短的中文回复。",
            "你好，介绍一下新巴比伦这座城市。"
        )
        print(f"✓ 响应: {response}...")
    except Exception as e:
        print(f"✗ 失败: {e}")
    
    # 测试 2: JSON 解析
    print("\n[测试 2] JSON 响应解析...")
    try:
        response = await client.chat_json(
            """你是一个世界观判断系统。判断用户输入是否符合赛博朋克世界观。
输出JSON格式：{"valid": true/false, "reason": "原因", "description": "描述"}""",
            "我想使用魔法攻击敌人",
            {"valid": True, "reason": "", "description": ""}
        )
        print(f"✓ 响应: {json.dumps(response, ensure_ascii=False, indent=2)}")
    except Exception as e:
        print(f"✗ 失败: {e}")
    
    # 测试 3: 节点客户端
    print("\n[测试 3] 节点专用客户端...")
    try:
        node_clients = NodeLLMClients(api_key)
        response = await node_clients.worldview_check(
            """你是一个世界观判断系统。输出JSON：{"valid": true/false, "reason": "", "description": ""}""",
            "我走向42号楼"
        )
        print(f"✓ 世界观判断: {json.dumps(response, ensure_ascii=False)}")
    except Exception as e:
        print(f"✗ 失败: {e}")
    
    print("\n" + "=" * 60)
    print("测试完成!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(test_client())


# ==================== 流式聊天 ====================

class GrokStreamClient:
    """支持流式输出的 Grok 客户端"""

    def __init__(self, api_key: str, base_url: str = "https://api.x.ai/v1"):
        self.api_key = api_key
        self.base_url = base_url

    async def chat_stream(
        self,
        system_prompt: str,
        user_message: str,
        model: str = "grok-4-1-fast-non-reasoning",
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ):
        """
        流式聊天，返回异步生成器，每次 yield 一个文本片段
        """
        # 读取代理设置
        proxy = os.environ.get("https_proxy") or os.environ.get("http_proxy") or None

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                proxy=proxy,
                timeout=aiohttp.ClientTimeout(total=300, connect=30, sock_read=120),
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    raise Exception(f"Stream API Error {resp.status}: {err}")

                async for raw_line in resp.content:
                    line = raw_line.decode("utf-8").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = chunk["choices"][0].get("delta", {})
                        text = delta.get("content", "")
                        if text:
                            yield text
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue