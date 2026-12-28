"""
统一消息构建器
将 service._handle_active_mode 与 AIBot.build_messages 的重复逻辑合并

上下文由群对话记录和用户画像/风格组成。
"""

from __future__ import annotations

from datetime import datetime

from joha.runtime.runtime_info import build_self_model_prompt


class MessageBuilder:

    def __init__(self, style_learner=None, group_conversation=None,
                 persona_manager=None, group_memory=None, working_memory=None,
                 long_term_memory=None, user_profile_manager=None):
        self._style_learner = style_learner
        self._group_conversation = group_conversation
        self._persona_manager = persona_manager
        self._group_memory = group_memory
        self._working_memory = working_memory
        self._long_term_memory = long_term_memory
        self._user_profile_manager = user_profile_manager

    def _profile_prompt(self, user_id: str) -> str:
        """当前发言人的用户档案摘要（昵称/活跃度/兴趣标签等）。"""
        upm = self._user_profile_manager
        if upm is None:
            from joha.managers.user_profile import user_profile_manager as upm
        try:
            return upm.build_profile_prompt(user_id) or ""
        except Exception:  # noqa: BLE001 - 档案注入失败不影响回复
            return ""

    @staticmethod
    def _scene_prompt() -> str:
        """当前时间/时段与聊天真实感规则。"""
        now = datetime.now()
        weekdays = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
        hour = now.hour
        if hour < 6:
            period = "凌晨"
        elif hour < 12:
            period = "上午"
        elif hour < 14:
            period = "午间"
        elif hour < 18:
            period = "下午"
        elif hour < 23:
            period = "晚上"
        else:
            period = "深夜"
        return (
            f"【当前场景 · 仅作背景】{now.strftime('%Y-%m-%d')} {weekdays[now.weekday()]} "
            f"{now.strftime('%H:%M')}（{period}）\n"
            "- 时间只作背景，自然贴合时段语气，不要主动报时间。\n"
            "- 像发微信一样说话：短句口语；不必每句追问、总结或安慰；避免客服腔。"
        )

    def _speaker_memories_prompt(self, user_id: str) -> str:
        """当前发言人的用户级长期记忆，不依赖关键词召回，每次稳定注入。"""
        lm = self._long_term_memory
        if lm is None:
            try:
                from joha.memory.long_term import long_term_memory as lm
            except Exception:  # noqa: BLE001
                return ""
        try:
            items = lm.list_user_items(str(user_id), limit=5)
        except Exception:  # noqa: BLE001 - 记忆不可用不影响回复
            return ""
        contents = [
            str(item.get("content", "")).strip()
            for item in (items or [])
            if item.get("content")
        ]
        contents = [c for c in contents if c]
        if not contents:
            return ""
        return (
            "【当前发言人的长期记忆 · 背景】\n"
            + "\n".join(f"- {c}" for c in contents)
            + "\n- 只在与当前话题自然相关时带出，不背记忆、不主动提“档案/记忆”。"
        )

    def _related_members_prompt(self, group_id: str, user_id: str, persona_name: str,
                                wm) -> str:
        """最近发言的其他群友的一行简档（昵称 + 兴趣/性格/标签/偏好）。"""
        try:
            snapshot = wm.snapshot(str(group_id), str(user_id), persona=persona_name)
        except Exception:  # noqa: BLE001
            return ""
        speakers = snapshot.get("speakers") if isinstance(snapshot, dict) else None
        if not isinstance(speakers, dict):
            return ""
        ordered = [
            str(uid)
            for uid, _ in sorted(speakers.items(), key=lambda kv: kv[1], reverse=True)
            if str(uid) != str(user_id) and str(uid).isdigit()
        ]
        if not ordered:
            return ""
        upm = self._user_profile_manager
        if upm is None:
            try:
                from joha.managers.user_profile import user_profile_manager as upm
            except Exception:  # noqa: BLE001
                return ""
        lines: list[str] = []
        for uid in ordered[:3]:
            try:
                profile = upm.peek(uid)
            except Exception:  # noqa: BLE001
                profile = None
            if profile is None:
                continue
            bits = []
            if profile.interests:
                bits.append("兴趣：" + "、".join(profile.interests[:3]))
            if profile.personality_traits:
                bits.append("性格：" + "、".join(profile.personality_traits[:2]))
            if profile.tags:
                bits.append("标签：" + "、".join(profile.tags[:2]))
            if profile.preferred_style:
                bits.append("偏好：" + profile.preferred_style)
            if not bits:
                continue
            name = profile.nickname or "未知昵称"
            lines.append(f"- {name}（QQ {uid}）：" + "；".join(bits))
        if not lines:
            return ""
        return (
            "【近期发言的群友 · 背景】\n" + "\n".join(lines)
            + "\n- 仅作认人背景，不必刻意提及；自然接话时再用。"
        )

    def build(
        self,
        user_id: str,
        message: str,
        images: list = None,
        persona_name: str = None,
        history: list = None,
        include_style: bool = True,
        history_limit: int = 30,
        group_id: str | None = None,
        include_profile: bool = True,
    ) -> list[dict]:
        images = images or []

        # 人设优先级：群绑定 > 显式指定 > 全局活跃人设
        if self._persona_manager:
            resolve = self._persona_manager.resolve_persona
        else:
            from joha.managers.persona_manager import resolve_persona as resolve
        persona = resolve(group_id, persona_name)
        system_prompt = persona.get("system_prompt",
            "你是一个真实的大学生，说话自然随意，像普通人聊天。回复简短自然，不超过20字。")

        if self._check_name_call(message):
            system_prompt += "\n\n【重要】用户正在称呼你的名字！你必须以第一人称明确回应自己的身份，表现出自我认同。例如：'对啊，我就是joha/马苏'、'嗯，我在呢'等自然的回应方式。"

        if '\n' in message:
            message_lines = [line.strip() for line in message.split('\n') if line.strip()]
            if len(message_lines) > 1:
                system_prompt += f"\n\n【注意】用户连续发送了{len(message_lines)}条消息，这些是同一时间段内的连续发言。请综合考虑所有消息的语境进行回复，不要逐条回应。"

        if include_style:
            sl = self._style_learner
            if sl is None:
                from joha.managers.style_learner import style_learner as sl
            style_prompt = sl.get_user_style_prompt(user_id)
            if style_prompt:
                system_prompt += "\n\n" + style_prompt

        # 当前发言人档案：昵称、活跃度、兴趣/性格标签等（让 AI 认识群友本人）
        if include_profile:
            profile_prompt = self._profile_prompt(user_id)
            if profile_prompt:
                system_prompt += "\n\n" + profile_prompt
            # 当前发言人的长期记忆：不依赖关键词召回，稳定注入
            memories_prompt = self._speaker_memories_prompt(user_id)
            if memories_prompt:
                system_prompt += "\n\n" + memories_prompt

        # 当前时间/时段 + 聊天真实感规则
        system_prompt += "\n\n" + self._scene_prompt()

        # 注入运行时自我模型（事实层 + 角色/事实分离），每轮都注入，
        # 让 LLM 稳定认知自身身份、模型与工具系统，而非靠人设“自己悟到”。
        # 身份名必须与本轮生效人设一致，否则会与人设产生身份冲突。
        self_model = build_self_model_prompt(
            agent_name=persona.get("display_name") or persona.get("name") or "joha",
        )
        if self_model:
            system_prompt += "\n\n" + self_model

        # 群长期记忆：话题、长期事实、群聊摘要（按当前人设隔离，仅在群聊中注入）
        if group_id:
            gm = self._group_memory
            if gm is None:
                from joha.managers.group_memory import group_memory_manager as gm
            memory_block = gm.get_memory_block(str(group_id), persona=persona.get("name") or "")
            if memory_block:
                system_prompt += "\n\n" + memory_block

            # 长期记忆：按当前消息召回相关的用户偏好 / 群约定
            lm = self._long_term_memory
            if lm is None:
                from joha.memory.long_term import long_term_memory as lm
            recall_block = lm.build_block(
                message, group_id=str(group_id), user_id=user_id,
            )
            if recall_block:
                system_prompt += "\n\n" + recall_block

            # 工作记忆：本轮谁说了什么、自己说了几条、哪些提问还没接住
            wm = self._working_memory
            if wm is None:
                from joha.memory.working_memory import working_memory as wm
            working_block = wm.build_block(
                str(group_id), user_id, persona=persona.get("name"),
            )
            if working_block:
                system_prompt += "\n\n" + working_block

            # 最近发言的其他群友：一行简档（认人，不查工具）
            related_block = self._related_members_prompt(
                str(group_id), str(user_id), persona.get("name"), wm,
            )
            if related_block:
                system_prompt += "\n\n" + related_block

        context_messages = [{"role": "system", "content": system_prompt}]

        if group_id:
            gc = self._group_conversation
            if gc is None:
                from joha.managers.group_conversation import group_conversation as gc
            # 只把当前人设自己说过的话当成本人发言，避免串味
            conv_context = gc.get_context(
                str(group_id), limit=history_limit,
                persona=persona.get("name"),
            )
            context_messages.extend(conv_context)

        # 个人历史（跨会话记忆）：按时间顺序注入为用户/助手消息，
        # 让 LLM 看到该用户此前说过什么，而不仅依赖群上下文。
        # 记录格式：{timestamp, group_id, message[, response]}
        if history:
            for rec in history:
                if not isinstance(rec, dict):
                    continue
                text = (rec.get("message") or "").strip()
                if text:
                    context_messages.append({"role": "user", "content": text})
                reply = (rec.get("response") or "").strip()
                if reply:
                    context_messages.append({"role": "assistant", "content": reply})

        if images:
            content_parts = []
            prompt_text = message if message else "看看这张图，用一句话描述你觉得有趣的地方"
            content_parts.append({
                "type": "text",
                "text": f"【当前用户主要请求开始】\n{prompt_text}\n【当前用户主要请求结束】",
            })
            for img_url in images:
                content_parts.append({"type": "image_url", "image_url": {"url": img_url}})
            context_messages.append({"role": "user", "content": content_parts})
        else:
            context_messages.append({
                "role": "user",
                "content": f"【当前用户主要请求开始】\n{message}\n【当前用户主要请求结束】",
            })

        return context_messages

    def build_system_prompt(self, user_id: str, persona_name: str = None,
                            include_style: bool = True, group_id: str | None = None) -> str:
        if self._persona_manager:
            resolve = self._persona_manager.resolve_persona
        else:
            from joha.managers.persona_manager import resolve_persona as resolve
        persona = resolve(group_id, persona_name)
        system_prompt = persona.get("system_prompt",
            "你是一个真实的大学生，说话自然随意，像普通人聊天。回复简短自然，不超过20字。")

        if include_style:
            sl = self._style_learner
            if sl is None:
                from joha.managers.style_learner import style_learner as sl
            style_prompt = sl.get_user_style_prompt(user_id)
            if style_prompt:
                system_prompt += "\n\n" + style_prompt

        profile_prompt = self._profile_prompt(user_id)
        if profile_prompt:
            system_prompt += "\n\n" + profile_prompt

        system_prompt += "\n\n" + self._scene_prompt()

        return system_prompt

    def _get_tool_descriptions(self) -> str:
        """获取工具描述文本"""
        try:
            from joha.runtime.tool_registry import get_tool_registry
            registry = get_tool_registry()
            return registry.get_tool_descriptions()
        except Exception:
            return ""

    def _check_name_call(self, message: str) -> bool:
        """检测用户是否称呼了AI的名字"""
        if not message:
            return False

        # 从配置中获取bot昵称列表
        from joha.decision.reply_config import reply_cfg
        bot_names = reply_cfg.bot_nicknames

        # 检查消息中是否包含任何bot昵称
        message_lower = message.lower()
        for name in bot_names:
            if name.lower() in message_lower:
                return True

        return False


message_builder = MessageBuilder()
