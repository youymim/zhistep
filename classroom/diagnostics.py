"""A closed vocabulary shared by the repair prompt, classroom errors and local log."""
from jsonschema import ValidationError
from contracts import OutputIssue

# No provider/body text or exception messages are interpolated into the ledger.
MESSAGES = {
    "empty": "返回了空白正文，请返回完整的 JSON 对象",
    "truncated": "输出被截断，请压缩讲解，保留完整条件和所有必填字段",
    "unfinished": "生成没有正常结束",
    "invalid_json": "正文不是完整 JSON，请只返回一个合法对象",
    "duplicate_key": "JSON 中出现重复键，同一字段只写一次",
    "format": "响应格式不符，请按结构返回 JSON 对象",
    "missing_field": "缺少必填字段，请逐项核对结构",
    "extra_field": "含有协议未允许的字段，请只返回规定字段",
    "blank": "字段为空，请填写有意义的内容",
    "length": "字段过长，请保留必要条件并缩短表述",
    "explanation_length": "讲解过长，请缩小本次目标，讲解不超过 600 字符",
    "duplicate_source": "来源标识重复，同一来源只引用一次",
    "unknown_source": "引用了未提供的来源，只能选本轮提供的标识",
    "missing_source": "缺少有效来源，请填写实际使用的来源标识",
    "duplicate_criterion": "评分判据重复，每一项的编号和要求都应唯一",
    "duplicate_hint": "两条提示重复，请提供不同的渐进提示",
    "solution_leak": "讲解或题面直接透露答案，请换例子并保留思考空间",
    "hint_leak": "题面或讲解照抄了私有提示或误区",
    "repeated_exercise": "题目重复，请更换情境或问题结构，不能仅替换数值和变量",
    "copied_example": "练习照搬了讲解中的问题，请改变情境或要推断的关系",
    "revealing_hint": "提示直接给出了结论，请只提示观察位置或第一步",
    "unasked_reason": "题干只要求结果，请移除解释过程的评分要求，或在题干明确要求说明理由",
    "brief_plan": "简要章节最多保留一个 B 级目标，其他目标暂列 C",
    "unexpected_explanation": "本次该目标只需备课，请移除 explanation，保留目标、依据和任务",
    "brief_lesson": "简要目标只保留一个评分点",
    "criterion_mismatch": "检查项与原题的判据编号不一一对应",
    "quote": "引用必须是本次作答中的连续原文",
    "verdict": "结论、焦点与分项判断不一致",
    "evidence": "依据应是对应片段的连续原文",
    "coverage": "未按本次提供的标识逐项覆盖",
    "dependency": "先修关系不符合本次顺序和可用范围",
    "duplicate_goal": "学习目标重复，请合并相同的目标",
    "rule": "内容与当前课堂状态不符，请重新核对动作与必填条件",
    "missing_material": "当前材料缺少必要依据，请补充相关原文",
    "conflict": "材料的条件互相冲突，请核对原文",
    "unreadable": "当前材料无法可靠辨认，请核对原文",
    "auth": "认证失败，请检查密钥和模型权限",
    "balance": "DeepSeek 余额不足，请检查账户",
    "service": "DeepSeek 服务暂不可用，请稍后重试",
    "rate_limit": "DeepSeek 请求过于频繁，请稍后重试",
    "malformed": "DeepSeek 响应损坏，请核对用量",
    "network": "网络连接中断，请检查网络",
    "timeout": "连接或响应超时，请检查网络",
    "request": "DeepSeek 未接受请求，请检查模型与格式",
    "cancelled": "请求已取消，保留原进度",
    "not_answer": "插话或讨论时不能直接记作作答，请先解释或澄清",
    "unknown_target": "切换目标时只能选择剩余目标",
    "no_dispute": "没有可暂挂的争议，请先核对当前任务",
    "disputed": "争议期间不能推进评分，请先答疑或暂挂",
}

RULES = {
    "not an answer": ("not_answer", "action"),
    "unknown target": ("unknown_target", "target"),
    "no dispute": ("no_dispute", "action"),
    "pending dispute": ("disputed", "action"),
    "solution copied": ("solution_leak", "reply"),
    "criterion mismatch": ("criterion_mismatch", "checks"),
    "unverified quote": ("quote", "checks.quote"),
    "inconsistent verdict": ("verdict", "verdict"),
    "bad focus": ("verdict", "focus"),
    "invalid question cannot be scored": ("verdict", "checks"),
    "duplicate learning goal": ("duplicate_goal", "units"),
    "blank field": ("blank", ""),
    "empty request": ("blank", "need"),
    "bad repair": ("rule", "repair"),
    "part mismatch": ("coverage", "parts"),
    "chapter mismatch": ("coverage", "chapters"),
    "unverified evidence": ("evidence", "parts.evidence"),
    "empty analysis": ("blank", "parts"),
    "unknown or later prerequisite": ("dependency", "chapters.requires"),
    "skipped prerequisite": ("dependency", "chapters.requires"),
}


def schema_issue(error):
    # Paths come from a closed schema: only declared properties and array
    # indices are traversed. Do not use error.message, which embeds raw data.
    pieces = list(error.absolute_path)
    if error.validator == "required":
        pieces += [next(k for k in error.validator_value if k not in error.instance)]
    path = ""
    for piece in pieces:
        path += f"[{piece}]" if isinstance(piece, int) else ("." if path else "") + piece
    if "source_ids" in pieces:
        kind = {"uniqueItems": "duplicate_source", "enum": "unknown_source"}.get(
            error.validator, "missing_source")
    elif path == "public.explanation" and error.validator == "maxLength":
        kind = "explanation_length"
    else:
        kind = {"additionalProperties": "extra_field", "required": "missing_field",
                "maxLength": "length", "minLength": "blank"}.get(error.validator, "format")
    return kind, path


def classify(exc):
    if isinstance(exc, ValidationError):
        return schema_issue(exc)
    if isinstance(exc, OutputIssue) and exc.reason in MESSAGES:
        return exc.reason, exc.path
    if type(exc) is ValueError and exc.args and type(exc.args[0]) is str:
        return RULES.get(exc.args[0], ("rule", ""))
    return "format", ""


def note(kind, path=""):
    message = MESSAGES.get(kind, MESSAGES["rule"])
    return f"{path} {message}" if path else message
