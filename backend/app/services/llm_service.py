from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from app.config import settings
from app.core.logger import get_logger
from app.services.stats_service import record_llm_usage
from typing import AsyncGenerator

logger = get_logger("llm_service")


class LLMService:
    """LLM 服务封装 - 基于 LangChain ChatOpenAI

    兼容 OpenAI 格式 API，提供流式/非流式对话、链路分析、Wiki 生成。
    所有 LLM 调用均会记录 token 消耗（用于统计）。
    """

    def __init__(self):
        self.llm = ChatOpenAI(
            model=settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_API_BASE,
            max_tokens=settings.LLM_MAX_TOKENS,
            temperature=settings.LLM_TEMPERATURE,
            streaming=False,
        )
        self.streaming_llm = ChatOpenAI(
            model=settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_API_BASE,
            max_tokens=settings.LLM_MAX_TOKENS,
            temperature=settings.LLM_TEMPERATURE,
            streaming=True,
            stream_usage=True,
        )

    async def chat_stream(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        """流式对话"""
        lc_messages = self._convert_messages(messages)
        async for chunk in self.streaming_llm.astream(lc_messages):
            if chunk.content:
                yield chunk.content
        # 最后一个 chunk 携带 usage（stream_usage=True），流结束后记录
        if getattr(chunk, "usage_metadata", None):
            await record_llm_usage("chat", chunk.usage_metadata, settings.LLM_MODEL)

    async def chat(self, messages: list[dict]) -> str:
        """非流式对话"""
        lc_messages = self._convert_messages(messages)
        response = await self.llm.ainvoke(lc_messages)
        await record_llm_usage("chat", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
        return response.content

    async def analyze_chain(self, chain_context: str) -> str:
        """分析调用链路"""
        messages = [
            SystemMessage(content="你是一个代码分析专家。请分析以下代码调用链路，给出清晰的技术解释。"),
            HumanMessage(content=f"请分析以下代码调用链路：\n\n{chain_context}"),
        ]
        response = await self.llm.ainvoke(messages)
        await record_llm_usage("chain_analyze", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
        return response.content

    async def generate_wiki(self, api_info: str, chain_context: str) -> str:
        """生成 Wiki 文档（含接口出入参描述与内部执行逻辑）"""
        messages = [
            SystemMessage(content=(
                "你是一个技术文档专家。请根据接口信息和调用链路图，生成结构化的中文 Wiki 文档。\n"
                "文档必须按顺序包含以下章节：\n"
                "## 接口概述\n"
                "简要说明接口路径、HTTP 方法、所属模块与核心功能。\n"
                "## 请求参数\n"
                "基于入口函数的签名、注解与代码逐行分析入参：以表格列出参数名、类型、是否必填、说明；"
                "路径参数、查询参数、请求体参数需分别说明；无参数时明确说明。\n"
                "## 响应结果\n"
                "基于返回值与调用链分析出参：说明返回结构、字段名、类型及含义；必要时给出响应示例（JSON）。\n"
                "## 内部执行逻辑\n"
                "按调用链路图的执行顺序，分步骤（1. 2. 3. ...）描述接口内部处理流程，"
                "覆盖 Controller -> Service -> DAO/Mapper/外部调用 等各层，说明每一步做了什么。\n"
                "## 调用链路\n"
                "以列表或缩进形式列出关键节点及调用方式（direct/mybatis/feign 等）。\n"
                "## 关键代码\n"
                "摘录入口函数与核心节点的关键代码片段并加以说明。\n\n"
                "要求：所有内容必须基于提供的代码事实推断，不得臆造不存在的参数或逻辑；"
                "无法确定的信息标注\"待确认\"。\n"
            )),
            HumanMessage(content=f"接口信息：\n{api_info}\n\n调用链路图上下文：\n{chain_context}"),
        ]
        # 打印 LLM 入参
        logger.info("===== Wiki 生成 LLM 入参 =====")
        for msg in messages:
            logger.info("[%s]\n%s", type(msg).__name__, msg.content)
        logger.info("=============================")
        response = await self.llm.ainvoke(messages)
        await record_llm_usage("wiki_generate", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
        # 打印 LLM 出参
        logger.info("===== Wiki 生成 LLM 出参 =====\n%s\n=============================", response.content)
        return response.content

    async def generate_module_semantics(self, modules: list[dict]) -> dict:
        """为架构模块归纳业务命名与描述。

        modules: [{id, dir, dirs: [合并的其他目录], repo, classes: [类名], annotations: str}]
        返回 {id: {"name": 业务名, "description": 一句话描述}}，解析失败返回空 dict。
        按 id 关联而非目录名：跨仓库同目录、图聚类合并模块都不会互相覆盖。
        """
        import json
        lines = []
        for i, m in enumerate(modules, 1):
            classes = ", ".join((m.get("classes") or [])[:10])
            extra_dirs = m.get("dirs") or []
            merged_hint = f"；由多个目录合并（含 {'、'.join(extra_dirs[:5])}），命名应体现业务领域而非目录" if extra_dirs else ""
            lines.append(
                f"{i}. id: {m['id']}；主目录: {m['dir']}（仓库: {m['repo']}）{merged_hint}；"
                f"代表类: {classes or '无'}；注解特征: {m.get('annotations') or '无'}"
            )
        messages = [
            SystemMessage(content=(
                "你是软件架构专家。请根据模块目录、代表类名与注解特征，为每个模块归纳业务语义。\n"
                "严格输出 JSON 数组（不要输出其他内容），每项格式：\n"
                '[{"id": "模块id", "name": "业务模块名(2-6个字)", "description": "一句话功能描述(30字内)"}]\n'
                "id 必须与输入一致；name 不得直接照抄目录名。"
            )),
            HumanMessage(content="\n".join(lines)),
        ]
        # 打印 LLM 入参
        logger.info("===== 架构模块语义归纳 LLM 入参 =====")
        for msg in messages:
            logger.info("[%s]\n%s", type(msg).__name__, msg.content)
        logger.info("=============================")
        try:
            response = await self.llm.ainvoke(messages)
            await record_llm_usage("arch_semantics", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
            content = response.content.strip()
            # 去掉可能的 markdown 代码围栏
            if content.startswith("```"):
                content = content.strip("`").lstrip("json").strip()
            data = json.loads(content)
            return {
                item["id"]: {"name": item.get("name", ""), "description": item.get("description", "")}
                for item in data if isinstance(item, dict) and item.get("id")
            }
        except Exception as e:
            logger.warning(f"模块语义归纳失败，回退目录名: {e}")
            return {}

    async def generate_graph_summary(self, graph_type: str, context: str) -> str:
        """为架构图/数据流向图生成整体摘要"""
        kind_desc = (
            "领域架构组成（模块划分、分层、模块间依赖与跨仓库调用）"
            if graph_type == "architecture" else "数据流向（入口、处理层、存储与中间件）"
        )
        messages = [
            SystemMessage(content=(
                f"你是软件架构专家。请根据以下{kind_desc}的结构化数据，"
                "用中文写一段 150 字以内的整体摘要，概括系统架构特点与关键数据流。"
                "只输出摘要正文。"
            )),
            HumanMessage(content=context),
        ]
        # 打印 LLM 入参
        logger.info("===== 架构图摘要生成 LLM 入参（%s）=====", graph_type)
        for msg in messages:
            logger.info("[%s]\n%s", type(msg).__name__, msg.content)
        logger.info("=============================")
        try:
            response = await self.llm.ainvoke(messages)
            await record_llm_usage("arch_summary", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
            return response.content.strip()
        except Exception as e:
            logger.warning(f"图摘要生成失败: {e}")
            return ""

    async def generate_feature_flow_narrative(self, context: str) -> dict:
        """为功能流程切片生成结构化叙事（阶段划分/数据流/模块交互说明）。

        返回 {title, summary, phases: [{name, description, modules}], dataFlow, moduleInteractions}，
        解析失败返回空 dict（调用方降级展示切片事实）。
        """
        import json
        messages = [
            SystemMessage(content=(
                "你是软件架构专家。请根据功能流程切片数据（入口锚点、调用边、模块归属、流转实体），"
                "归纳该功能的内部架构流程。\n"
                "严格输出 JSON 对象（不要输出其他内容），格式：\n"
                "{\n"
                '  "title": "功能名称(10字内)",\n'
                '  "summary": "功能整体描述(80字内)",\n'
                '  "phases": [{"name": "阶段名(如 参数校验/库存预占/订单落库)", '
                '"description": "该阶段做什么(40字内)", "modules": ["涉及模块名"]}],\n'
                '  "dataFlow": "关键数据实体如何在流程中流转、在哪里持久化(80字内)",\n'
                '  "moduleInteractions": "模块/服务间如何交互、通过什么方式(80字内)"\n'
                "}\n"
                "要求：phases 按执行顺序 2-6 个；所有内容必须基于切片数据事实，"
                "禁止臆造切片中不存在的类、方法或调用关系；modules 用输入中的模块名。"
            )),
            HumanMessage(content=context),
        ]
        logger.info("===== 功能流程叙事 LLM 入参 =====")
        for msg in messages:
            logger.info("[%s]\n%s", type(msg).__name__, msg.content)
        logger.info("===============================")
        try:
            response = await self.llm.ainvoke(messages)
            await record_llm_usage("feature_flow", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
            content = response.content.strip()
            if content.startswith("```"):
                content = content.strip("`").lstrip("json").strip()
            data = json.loads(content)
            if not isinstance(data, dict):
                return {}
            data["phases"] = [
                p for p in (data.get("phases") or [])
                if isinstance(p, dict) and p.get("name")
            ][:8]
            return data
        except Exception as e:
            logger.warning(f"功能流程叙事生成失败，降级为纯切片展示: {e}")
            return {}

    @staticmethod
    def _convert_messages(messages: list[dict]) -> list:
        """将 OpenAI 格式消息列表转为 LangChain 消息对象"""
        from langchain_core.messages import SystemMessage as SM, HumanMessage as HM, AIMessage as AM
        mapping = {"system": SM, "user": HM, "assistant": AM}
        result = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            cls = mapping.get(role, HM)
            result.append(cls(content=content))
        return result
