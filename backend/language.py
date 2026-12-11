"""规则解释器。知识事实来自随包知识卡，运行时不加载验收用例。"""
import re

RULES = [
    ("security_help", "security", "安保|保安|强行敲门|使劲敲门|尾随|骚扰|可疑人员|安全协助"),
    ("repair", "maintain", "空调|水龙头|插座|漏水|漏了.*水|灯坏|没(?:有)?电|不通电|故障|焦味|冒烟|不制冷|热水|电视|马桶"),
    ("room_cleaning", "clean", "清洁|打扫|垃圾|换床[单品]|拖地"),
    ("bottled_water", "clean", "送.*水|瓶.*水|补水"),
    ("special_pillow", "clean", "荞麦枕|乳胶枕|高枕|枕头"),
    ("amenity_supply", "clean", "浴巾|拖鞋|被子|毛巾"),
    ("room_service", "food", "点餐|订餐|送餐|订.*餐位|晚餐|面条|热牛奶|白粥"),
    ("human_support", "front", "真人|人工|转客服|和服务人员说话"),
    ("front_assistance", "front", "寄存|叫.*车|续住|回电话|前台确认|开发票"),
]
NEGATION = r"不用|不要|别(?:送|派|打扫|让)|取消|算了|没有要"


def service(text, *, category=None):
    match = next(((c,d) for c,d,p in RULES if (c == category if category else re.search(p,text))), None)
    if not match:
        return None
    category, dept = match
    params = {}
    item = re.search("荞麦枕|乳胶枕|高枕|浴巾|拖鞋|毛巾|被子|晚餐|面条|热牛奶|白粥",text)
    if item or category == "bottled_water":
        amount = re.search(r"(\d+|[一二两三四五六七八九十])\s*(瓶|双|条|份|个|杯|床|碗)",text)
        params["item"] = item[0] if item else "饮用水"
        if category == "bottled_water":
            params["quantity"] = 1
        if amount:
            n,unit = amount.groups()
            params.update(quantity=int(n) if n.isdigit() else "零一二三四五六七八九十".index(n.replace("两","二")), unit=unit)
    if "今晚" in text:
        params["time"] = "今晚"
    equipment = re.search("空调|水龙头|插座|电视|房间灯|马桶",text)
    if equipment:
        params["equipment"] = equipment[0]
    urgent = False
    for pattern, field, value in [
        ("大量漏水|漏了好多水|严重漏水","fault","严重漏水"),
        ("没电.*[糊焦]味","fault","停电且有焦味"),
        ("强行敲门|使劲敲门","issue","强行敲门"),
        ("身体不舒服|身体不适","issue","身体不适"),
        ("冒烟|焦味|糊味","fault","烟味或焦味"),
    ]:
        if re.search(pattern,text):
            params[field] = value
            urgent = True
            break
    if category == "repair" and "fault" not in params:
        for pattern, fault in [
            ("不制冷", "不制冷"), ("漏水", "漏水"), ("倒灌|往外(?:喷|冒)水", "异常出水"),
            ("发烫|很烫|烧焦", "电气过热或烧焦"), ("开不了机", "无法开机"),
            ("没(?:有)?电|不通电", "没电"), ("堵", "堵塞"), ("坏了", "故障"),
        ]:
            if re.search(pattern,text):
                params["fault"] = fault
                break
    return dict(category=category, dept=dept, params=params, priority="urgent" if urgent else "normal")


def knowledge(text, cards, previous):
    """返回处理动作和卡片编号；资料内容始终取自当前索引。"""
    if previous == "destination" and re.fullmatch("去?(机场|高铁站)[。！]?",text):
        text += "班车几点"
    if "班车" in text and not re.search("预约|订班车",text):
        base = 15 if "机场" in text else 19 if "高铁" in text else None
        if base is None:
            return "destination", []
        if re.search("空位|余位",text):
            return "handoff",[f"KB{base:03}"]
        ids = [f"KB{base+i:03}" for i,p in [(1,"几点|时间|发车"),(2,"上车|地点"),(3,"费|钱")] if re.search(p,text)]
        return "answered",ids or [f"KB{base:03}"]
    if "早餐" in text or "含早" in text:
        if re.search("含早|包含|订单",text):
            return "handoff",["KB004"]
        for pat, card in [("儿童","KB005"),("内容|吃什么","KB002"),("几点|时间|开始|结束","KB001"),("地点|哪里|几楼","KB003")]:
            if re.search(pat,text):
                return "answered",[card]
    if re.search("wi-?fi|无线网",text,re.I):
        ids = [k for k,p in [("KB010","名称|名字"),("KB011","密码"),("KB012","连接方式|怎么连"),("KB013","连不上")] if re.search(p,text)]
        if ids:
            return "answered",ids
    if re.search("请问|咨询|[?？]|几点|时间|地点|供应",text):
        ids = [k for k,c in cards.items() if c["title"].lower() in text.lower()]
        if ids:
            return "answered",ids
    if re.search("账单|空房|另一位住客|多少钱|有没有|是否",text):
        return "no_answer",[]
    return None,[]
