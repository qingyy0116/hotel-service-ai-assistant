import logging
import re
from threading import Lock

from backend.language import knowledge, service
from backend.request_parser import Action, ParseResult, RULE_PARSER, SEPARATOR

LABELS = {
    "room_cleaning":"清洁房间或换床品", "repair":"维修设备、排水或电气故障",
    "amenity_supply":"补充用品", "bottled_water":"送饮用水", "special_pillow":"更换枕具",
    "room_service":"点餐送餐或订餐", "security_help":"请求安保",
    "front_assistance":"办理前台事务", "human_support":"明确要求联系真人",
    "cancel_ticket":"撤回服务", "other":"咨询、追问或无执行需求",
}
QUESTIONS = {
    "category":{"type":"choice","instructions":"判断住客当前要求的服务。注意否定。","criteria":LABELS},
    "priority":{"type":"choice","instructions":"判断是否存在正在发生的紧急安全风险。留意否定。","criteria":{"urgent":"紧急，如持续积水、电气过热、强行敲门","normal":"一般情况"}},
}

TUNED_QUESTIONS = {
    "category": {
        "type": "choice",
        "instructions": "选择住客实际需要办理的事项。前台回电属于前台事务。明确要人工但未指定事项时转人工。只说让人过来、改服务、再来一份，且没有具体对象时选 other 追问。拒绝派人或撤销服务选 cancel_ticket。",
        "criteria": {
            "room_cleaning": "清扫房间、倒垃圾、换床品",
            "repair": "设施故障、漏水或用电险情，需要工程处理",
            "amenity_supply": "补毛巾、纸巾等用品",
            "bottled_water": "送瓶装水、矿泉水或饮用水",
            "special_pillow": "更换或加送特定枕头",
            "room_service": "点餐、送餐、订餐位",
            "security_help": "陌生人骚扰、安全巡查、遗失物品协查",
            "front_assistance": "订房信息、续住、房卡、叫车或接驳安排（含取消预约）、订单核对",
            "human_support": "只要求转接人工，没有更具体的服务事项",
            "cancel_ticket": "撤回已提出的酒店服务请求，如用品不用送了、保洁先别来了",
            "other": "一般信息咨询、陈述或否认故障，没有待办事项",
        },
    },
    "priority": {
        "type": "choice",
        "instructions": "按本段描述的当前危险判断优先级。仅要求安保核查可疑人员或处理骚扰，未描述正在发生的人身危险时按普通处理；正在强行闯入、威胁或伤害时选紧急。",
        "criteria": {
            "urgent": "正在冒烟或过热有焦味、持续喷涌或积水蔓延、正在强行闯入、人身危险",
            "normal": "常规服务、普通故障（如马桶水箱不停流水）、危险已解除或仅请核查",
        },
    },
}
TUNED_SEPARATOR = re.compile(
    SEPARATOR.pattern.replace("[，,](?=(?:再|", "[，,](?=(?:")
    + r"|[，,](?=[^，,。；;]{0,8}(?:还是|照常)(?:要|帮|请|得))"
)

# Requests made entirely of generic verbs and references need a concrete service target.
VAGUE_REQUEST = re.compile(
    r"(?:麻烦|帮忙|帮我|请|我想|我要|给我|刚才|刚刚|之前|那个|这个|那件|这件|东西|服务|"
    r"房间|设备|不太对劲|不行|有点问题|需要|让人|过来|送|弄|改|处理|再来|一下|一份|一点|[啊呢吧！!？?。\s])+"
)

def load_local_decider(directory):
    import torch
    from transformers import AutoTokenizer, BitsAndBytesConfig, JevForDecision

    directory = directory.resolve(strict=True)
    if not torch.cuda.is_available():
        raise SystemExit("本地 4 位评测需要支持 CUDA 的 PyTorch。")
    quant = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16,
        # Anchor the decision head so names such as "down_proj" still use NF4.
        llm_int8_skip_modules=["^proj$"], llm_int8_enable_fp32_cpu_offload=True,
    )
    model = JevForDecision.from_pretrained(
        str(directory), local_files_only=True, dtype=torch.bfloat16,
        quantization_config=quant, device_map="auto",
        max_memory={0:int(torch.cuda.mem_get_info()[0]*0.93), "cpu":"6GiB"},
    )
    config = model.decision_config
    if config.adapter:
        model.load_adapter(str(directory / config.adapter), adapter_kwargs={"local_files_only":True})
    model.eval()
    tokenizer = AutoTokenizer.from_pretrained(str(directory),local_files_only=True)

    @torch.inference_mode()
    def local(text, question_set):
        answers = {}
        request = {"state": text, "questions": question_set}
        for inputs, questions in config.prepare_inputs(request,tokenizer):
            scores = model.decide(**inputs,decision_questions=questions)
            for question, logits in zip(questions,scores,strict=True):
                answers[question.name] = question.answer(logits.float().softmax(-1).tolist())
        return answers
    return local


def classify(decide, text, question_set, separator):
    for part in filter(None, map(str.strip, separator.split(text))):
        answers = decide(part, question_set)
        category = answers["category"]["choice"]
        priority = answers["priority"]["choice"]
        if category not in LABELS or priority not in ("normal", "urgent"):
            raise ValueError("JEV 返回未知标签")
        yield part, category, priority


def predict_jev(decide, text, question_set, separator=SEPARATOR):
    return [(category, priority) for _, category, priority in classify(decide, text, question_set, separator)
            if category != "other"]


class LocalJevParser:
    def __init__(self, directory):
        self.decide = load_local_decider(directory)
        self.lock = Lock()

    def decide_report(self, text, questions):
        """Reuse the loaded decision model with the operations report question set."""
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("模型正在处理其他请求")
        try:
            return self.decide(text, questions)
        finally:
            self.lock.release()

    def prepare(self, text):
        try:
            with self.lock:
                parts = tuple(classify(self.decide, text, TUNED_QUESTIONS, TUNED_SEPARATOR))
        except (KeyError, TypeError, ValueError, RuntimeError, OSError):
            logging.getLogger(__name__).warning("JEV 推理失败，使用规则解析")
            return RULE_PARSER
        return JevPrediction(parts) if parts else RULE_PARSER

    def parse_request(self, text, context):
        return self.prepare(text).parse_request(text, context)


class JevPrediction:
    def __init__(self, parts):
        self.parts = parts

    def parse_request(self, text, context):
        actions = []
        for part, category, priority in self.parts:
            outcome, cards = knowledge(part, context.cards, context.previous_outcome)
            # Explicit operational constraints precede a model-proposed dispatch.
            cancelled = re.search(r"(?:不用|不要|别|没有要)(?:再)?(?:送|派|叫车|报修|打扫|点餐|让员工)|(?:那件事|这个服务)先算了", part)
            if cancelled:
                actions.extend(RULE_PARSER.parse_request(part, context).actions)
                continue
            if outcome == "no_answer" and re.search(r"账单|空房|另一位住客", part):
                actions.append(Action("answer_question", part, outcome=outcome))
                continue
            if VAGUE_REQUEST.fullmatch(part):
                actions.append(Action("clarify", part))
                continue
            if re.search(r"前台.*(?:回电|回.*电话)", part):
                category = "front_assistance"
            elif re.search(r"(?:需要|请求|帮我找|请联系)(?:安全协助|安保|保安)", part):
                category = "security_help"
            if category == "cancel_ticket":
                cancellation = RULE_PARSER.parse_request(part, context).actions[0]
                actions.append(cancellation if cancellation.kind == "cancel_ticket" else Action("cancel_ticket", part))
            elif outcome and (outcome not in ("no_answer", "destination") or category == "other"
                              or outcome == "destination" and not re.search("取消|改签|改约|更改", part)):
                actions.append(Action("answer_question", part, outcome=outcome, card_ids=tuple(cards)))
            elif category == "other":
                actions.append(Action("clarify", part))
            else:
                details = service(part, category=category)
                if (category in ("repair", "security_help", "human_support")
                        and details["priority"] == "urgent"
                        and not re.search(r"没有|并未|未发现|已经(?:好了|解决)|已(?:排除|解除)|不再", part)):
                    priority = "urgent"
                actions.append(Action("create_ticket", part, category, details["params"], priority))
        return ParseResult(tuple(actions))
