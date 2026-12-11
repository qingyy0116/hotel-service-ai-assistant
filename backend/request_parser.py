"""住客请求解析契约。解析器不持有数据库连接，也不执行动作。"""
from dataclasses import dataclass, field
import re
from typing import Protocol

from backend.language import NEGATION, RULES, knowledge, service

DEPARTMENTS = {category: dept for category, dept, _ in RULES}
CLAIMED_ROOM = re.compile(r"(?:房号\s*|房间\s*)(\d{3,4})|(\d{3,4})\s*(?:号房|房间|房)")
SEPARATOR = re.compile(r"(?:[，,；;。]?\s*(?:另外|然后|同时|但是|但(?=空调|还|请|要)|并且|并(?=修|送|打扫)))|[；;。]|[，,](?=(?:再|请送|帮我打扫|空调))")


@dataclass(frozen=True)
class ParseContext:
    room: str
    previous_outcome: str
    pending: tuple[tuple[str, str], ...]  # 本人本次入住待接单的 (编号, 类别)
    cards: dict


@dataclass(frozen=True)
class Action:
    kind: str
    text: str
    category: str = ""
    params: dict = field(default_factory=dict)
    priority: str = "normal"
    outcome: str = ""
    card_ids: tuple[str, ...] = ()
    ticket_id: str = ""


@dataclass(frozen=True)
class ParseResult:
    actions: tuple[Action, ...]


class RequestParser(Protocol):
    def parse_request(self, text: str, context: ParseContext) -> ParseResult: ...


class RuleParser:
    def parse_request(self, text: str, context: ParseContext) -> ParseResult:
        actions = []
        for part in filter(None, map(str.strip, SEPARATOR.split(text))):
            info = service(part)
            category = info["category"] if info else ""
            if re.search(NEGATION, part):
                if not category and re.search("水.*不用送|水.*别送", part):
                    category = "bottled_water"
                matches = [tid for tid, kind in context.pending if kind == category]
                actions.append(Action("cancel_ticket", part, category, ticket_id=matches[0] if len(matches)==1 else ""))
                continue
            answer, ids = knowledge(part, context.cards, context.previous_outcome)
            if answer:
                actions.append(Action("answer_question", part, outcome=answer, card_ids=tuple(ids)))
                if category == "human_support":
                    actions.append(Action("create_ticket", part, category, info["params"], info["priority"]))
            elif info:
                actions.append(Action("create_ticket", part, category, info["params"], info["priority"]))
            else:
                actions.append(Action("clarify", part))
        return ParseResult(tuple(actions) or (Action("clarify",text),))


RULE_PARSER = RuleParser()


def parse(text, context, parser):
    """先验证整组动作，再交给业务层。外部适配器应将不可用错误转为 ConnectionError。"""
    if parser is RULE_PARSER:
        return parser.parse_request(text, context)
    try:
        result = parser.parse_request(text, context)
        if not isinstance(result, ParseResult) or not result.actions:
            raise ValueError("缺少动作")
        for a in result.actions:
            if not isinstance(a, Action) or not isinstance(a.text,str) or not a.text or a.text not in text:
                raise ValueError("动作缺少原文")
            if a.kind == "create_ticket":
                if a.category not in DEPARTMENTS or a.priority not in ("normal","urgent") or not isinstance(a.params,dict):
                    raise ValueError("工单结构无效")
                if any(not isinstance(k,str) or type(v) not in (str,int) for k,v in a.params.items()):
                    raise ValueError("参数结构无效")
            elif a.kind == "cancel_ticket":
                matches = [tid for tid,kind in context.pending if kind==a.category]
                if a.ticket_id and matches != [a.ticket_id]:
                    raise ValueError("撤回目标不明确")
            elif a.kind == "answer_question":
                if a.outcome not in ("answered","handoff","destination","no_answer") or any(k not in context.cards for k in a.card_ids):
                    raise ValueError("引用无效")
                if a.outcome in ("answered","handoff") and not a.card_ids:
                    raise ValueError("回答缺少引用")
            elif a.kind != "clarify":
                raise ValueError("未知动作")
        return result
    except (ValueError, TypeError, TimeoutError, ConnectionError):
        return RULE_PARSER.parse_request(text, context)
