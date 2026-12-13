"""Use a frozen manager snapshot to build an evidence-linked shift report."""

from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
from ipaddress import ip_address
import json
import logging
import os
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from backend.service.constants import BEIJING

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Topic:
    key: str
    observation: str
    interpretation: str
    actions: tuple[str, str]
    evidence: list[dict]


def ref(metric, label, **filters):
    return {"metric": metric, "label": label, **filters}


def pretty(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def topics_for(overview):
    metrics = overview["metrics"]
    tickets = metrics["tickets"]["value"]
    requests = metrics["requests"]["value"]
    topics = []
    if tickets == 0:
        return [Topic(
            "volume", f"当前口径下有 {requests} 条请求，工单数为 0。",
            "没有可用于比较的工单样本。",
            ("核对日期和来源筛选。", "查看请求明细，检查是否主要为咨询或追问。"),
            [ref("requests", "请求明细"), ref("tickets", "工单明细")],
        )]
    if overview["categories"]:
        category = max(overview["categories"], key=lambda row: row["count"])
        name, count = category["label"], category["count"]
        topics.append(Topic(
            "demand", f"{name}有 {count} 张，占所选 {tickets} 张工单的 {pretty(category['share'])}%。",
            "该类别处于当前工单量首位。工单占比衡量事项数量，同一住客可能发起多次服务。",
            ("抽查该类别工单，辨别集中出现的服务事项。", "在服务需求图中按日期核查该类别的集中时段。"),
            [ref("tickets", f"{name}工单", category=category["key"]), ref("tickets", "全部工单")],
        ))
    delivered = metrics["delivered_pct"]
    change = ""
    if delivered["previous"] is not None:
        delta = delivered["value"] - delivered["previous"]
        change = (f" 与上一等长周期相差 {pretty(delta)} 个百分点。"
                  if delta != 0 else " 与上一等长周期持平。")
    topics.append(Topic(
        "delivery", f"当前已交付 {delivered['numerator']} 张，交付占比 {pretty(delivered['value'])}%。{change}",
        "已交付反映该批工单截至统计时的状态；近期新单可能仍在处理。",
        ("按工单状态检查该批服务的处理进度。", "抽查交付记录，核对最近一次交付后的状态。"),
        [ref("delivered_pct", "已交付工单"), ref("tickets", "全部工单")],
    ))
    timeouts = sum(dept["timeouts"] for dept in overview["departments"])
    if timeouts:
        topics.append(Topic(
            "timeouts", f"{timeouts} 张工单曾发生超时，占本期工单的 {pretty(100*timeouts/tickets)}%。",
            "这里统计曾超时的工单；其中有些工单随后可能已被接单或改派。",
            ("查看超时单的首次派单和接单事件，确定等待发生在哪一步。", "抽查超时后的改派和交付事件，确认跟进结果。"),
            [ref("timeouts", "曾超时工单"), ref("tickets", "全部工单")],
        ))
    response = metrics["response_minutes"]["value"]
    sample = sum(dept["response_samples"] for dept in overview["departments"])
    if response is None:
        observation = "没有可配对的首次派单与主动接单时间，未计算响应中位数。"
        interpretation = "当前数据无法判断响应速度。"
    else:
        observation = f"{sample} 张工单有有效响应时长，首次响应中位数为 {pretty(response)} 分钟。"
        bounds = overview.get("response_range")
        if bounds and bounds[0] == bounds[1]:
            interpretation = "有效样本的响应时长全部相同，无法据此比较部门快慢。"
        elif sample < 2:
            interpretation = "仅有一个有效样本，难以支持跨部门比较。"
        else:
            interpretation = "中位数描述已主动接单且事件完整的工单，未接单工单另计。"
    topics.append(Topic(
        "response", observation, interpretation,
        ("核对派单和接单时间，并查看无有效时长的排除原因。", "选择相同部门和来源复核响应样本。"),
        [ref("response_minutes", "响应时长样本"), ref("tickets", "全部工单")],
    ))
    return topics


def report_questions(topics):
    questions = {
        "focus": {
            "type": "choice",
            "instructions": "你是值班经理，根据本期指标和数据限制选择交班时最值得优先核查的主题。",
            "criteria": {t.key: t.observation for t in topics},
        }
    }
    for topic in topics:
        questions[topic.key] = {
            "type": "choice",
            "instructions": f"结合当前统计，为该主题选出更合适的核查动作：{topic.interpretation}",
            "criteria": {"detail": topic.actions[0], "compare": topic.actions[1]},
        }
    return questions


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def local_chat_plan(base_url, model, state, questions):
    parsed = urlsplit(base_url)
    host = parsed.hostname
    loopback = False
    try:
        loopback = host == "localhost" or (host and ip_address(host).is_loopback)
    except ValueError:
        pass
    # 允许本机模型（http）或外部 HTTPS 的 OpenAI 兼容端点（如 SiliconFlow）。
    # 外部端点必须 HTTPS，且不允许 URL 内嵌账号密码；密钥走环境变量。
    remote_https = parsed.scheme == "https" and host and not loopback
    if (not (loopback or remote_https) or parsed.scheme not in {"http", "https"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment or not model):
        raise ValueError("简报模型配置不完整（本机用 http，外部须 https）")
    prompt = (
        "你是酒店值班经理。请根据去标识的指标选取优先主题，并为每个主题选择核查建议。"
        "仅返回一个 JSON 对象，每个问题的键对应一个候选键字符串。"
        "必须覆盖所有问题，不输出其他字段、事实或建议。"
    )
    payload = {
        "model": model, "temperature": 0, "max_tokens": 240,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps({"snapshot": state, "questions": questions}, ensure_ascii=False)},
        ],
    }
    headers = {"Content-Type": "application/json"}
    # 外部端点用 OPENAI_API_KEY（也可复用 SPEECH_API_KEY 的 SiliconFlow key）。
    token = (os.getenv("HOTEL_REPORT_CHAT_KEY", "").strip()
             or os.getenv("OPENAI_API_KEY", "").strip()
             or os.getenv("SPEECH_API_KEY", "").strip())
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(base_url.rstrip("/") + "/chat/completions",
                      data=json.dumps(payload).encode(), headers=headers)
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=20) as response:
        raw = response.read(32769)
        if len(raw) > 32768:
            raise ValueError("模型输出过长")
    content = json.loads(raw)["choices"][0]["message"]["content"]
    return json.loads(content)


def generate_report(overview, decide=None):
    """Models select evidence-backed findings and actions. Statistics come only from the snapshot."""
    topics = topics_for(overview)
    plan = None
    model = "统计模板"
    notice = "当前使用按指标生成的统计摘要。"
    base = os.getenv("HOTEL_REPORT_CHAT_BASE_URL")
    if overview["metrics"]["tickets"]["value"] == 0:
        notice = "当前范围没有工单样本，显示统计摘要。"
    elif base or decide is not None:
        try:
            questions = report_questions(topics)
            state = "\n".join(t.observation + " " + t.interpretation for t in topics)
            if base:
                name = os.getenv("HOTEL_REPORT_CHAT_MODEL", "").strip()
                selected = local_chat_plan(base, name, state, questions)
            else:
                name = "JEV-9B"
                answer = decide(state, questions)
                if isinstance(answer, tuple):
                    name, answer = answer
                selected = {key: item["choice"] for key, item in answer.items()}
            if (not isinstance(selected, dict) or selected.keys() != questions.keys()
                    or any(not isinstance(value, str) or value not in questions[key]["criteria"]
                           for key, value in selected.items())):
                raise ValueError("模型选择包含未知证据或动作")
            plan = selected
            model = name
            notice = "模型根据指标选择优先核查项和建议，数值与引用取自本次快照。"
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RuntimeError, OSError, HTTPException):
            LOG.warning("运营简报模型调用或证据校验失败，返回统计摘要", exc_info=True)
            notice = "模型不可用或输出未通过证据校验，已显示本次快照的统计摘要。"
    if plan:
        topics.sort(key=lambda t: t.key != plan["focus"])
    return {
        "snapshot_id": overview["snapshot_id"], "as_of": overview["as_of"],
        "generated_at": datetime.now(BEIJING).isoformat(timespec="seconds"),
        "model": model, "mode": "ai" if plan else "summary", "notice": notice,
        "findings": [{"observation": t.observation, "interpretation": t.interpretation,
                      "recommendation": t.actions[1 if plan and plan[t.key] == "compare" else 0],
                      "evidence": t.evidence} for t in topics],
    }
