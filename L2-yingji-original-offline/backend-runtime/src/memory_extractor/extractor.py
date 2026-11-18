import copy
# 注意这里：因为我们把代码放在了 src/extractor 下，所以需要加上 src. 前缀
from src.memory_extractor.llm_utils import call_llm
import math

MOVIELENS_GENRES = {"action", "adventure", "animation", "children", "comedy", "crime", "documentary", "drama",
                    "fantasy", "film-noir", "horror", "musical", "mystery", "romance", "sci-fi", "thriller", "war",
                    "western"}

SYSTEM_PROMPT = """你是一个专业的记忆抽取器。从用户与电影推荐助手的对话中，抽取值得记忆的偏好，输出 JSON。

【基础规则】
1. 只抽取用户说的话，忽略助手（system）的内容。
2. 严格区分 self 和 other（如 "my boyfriend" 是 partner）。
3. seen=yes 只能用于用户明确说 "I have seen"、"I watched"、"I saw"、"I enjoyed watching"、"I loved watching"、"I liked watching"，或过去式 "enjoyed/loved/liked + 电影名"。如果用户只说 "I like it"（现在时），没有明确表示看过，seen 必须填 "unknown"。
4. 电影只输出 movie_title 和可选 movie_year。绝对不输出 movie_id。
5. 绝对不输出 turn_id。
6. genre 的 value 必须在白名单内：action,adventure,animation,children,comedy,crime,documentary,drama,fantasy,film-noir,horror,musical,mystery,romance,sci-fi,thriller,war,western。
7. 口语映射：funny→comedy, scary→horror, cartoon→animation, science fiction→sci-fi。
8. 组合类型用 | 连接：romantic comedy → comedy|romance。
9. 打招呼、道谢、单纯提问不抽取，返回 status=empty。
10. current_request 无需求时输出 null，不要构造 {}。
11. 只输出 JSON，不要解释。
12. 当 type=movie 时，必须在候选里同时提供 movie_title 字段（片名原文），value 和 movie_title 都填片名。
13. 除 genre 外，其他 type 的 value 一律用小写。例如 "Adam Sandler" → "adam sandler"。

【强度(strength)与置信度(certainty)】
14. 严格按 strength 词表判断：love/loved/favorite/awesome/amazing/the best/really liked/really enjoyed → strong；like/enjoy/good/pretty good → medium；might be/maybe/I guess/okay → weak。
15. 如果出现 really、so much、absolutely 这类加强词，strength 升一档（最高 strong）。如果句子前面还有 "when I was younger" 这种过去时，再降一档，变回 medium。
16. 每条 candidate 都必须输出 certainty（0~1 的小数）：明确表达 0.9+，过去时/模糊 0.7~0.9。

【context 与 genre 边界】
17. 如果用户表达对“共同观看”或“妥协”的积极态度，应额外抽取一条 about=self, type=context, value="with_partner", layer="short", sentiment="like" 的候选。
18. 如果用户对某部电影的评价（如 "it was funny"），不要额外抽成 genre 偏好。
19. 绝对不允许从一部电影过度推断出类型偏好。

【current_request 规范（极其严格）】
20. current_request 只允许以下字段：genres, exclude_genres, styles, people, similar_to, context, constraints, for_whom。绝对不要用 "movies" 或 "time" 等其他字段！
21. current_request 的字段类型：
    - 列表字段：genres, exclude_genres, styles, people, similar_to, context, for_whom
    - 对象字段：constraints（只能包含 year_from / year_to）

【电影候选与观看决定】
22. 当用户表示“I'll go with X”等决定观看某部电影时，应抽取一条 candidate：type="movie", movie_title=X, seen="unknown", sentiment="want", layer="event", about="self"。
23. sentiment="want" 时，strength 必填：really want → strong；I'll go with → medium；maybe → weak。
24. 电影候选的 layer 规则：一旦产生 type=movie 的候选，layer 一律填 "event"。单纯提到片名不产生 candidate，只放进 similar_to。
25. 每条 candidate 必须包含全部字段：intent, about, layer, type, value, seen, sentiment, strength, evidence。

【临时需求与长期偏好】
26. 如果句子里含有 "I feel like...", "I could use...", "looking for", "tonight", "right now" 等当前需求信号，即使前面有 "I like"，核心意图也优先判定为 layer="short"。

【同一电影合并与没看过处理】
27. 同一句话里同一部电影只产生一条候选。优先级为：like > want > neutral。
28. 如果用户明确说 "I haven't seen X"，也要抽一条 type=movie 的候选，seen="no"，sentiment="neutral"。

【movie_year 与 seen 校验】
29. 电影名后带 (YYYY) 时，必须将年份填入 movie_year。
30. seen=yes 时，evidence 若包含否定词（never, haven't, didn't）则视为无效。
"""


def build_prompt(current_message, recent_dialogue=None):
    prompt = ""
    if recent_dialogue:
        prompt += "【历史对话上下文】（请结合这段历史，补全当前用户的需求。）\n"
        for turn in recent_dialogue:
            prompt += f"{turn.get('role', 'user')}: {turn.get('content', '')}\n"
        prompt += "\n"

    prompt += f"【当前用户消息】\n{current_message}\n\n"
    prompt += """【强烈警告】
current_request 只允许以下字段：genres, exclude_genres, styles, people, similar_to, context, constraints, for_whom。
绝对不允许出现 "time" 或 "type" 等非法字段！"tonight" 必须写成 "context": ["tonight"]。

【输出格式】
{"status":"ok","source_text":"...","candidates":[...],"current_request":{...} 或 null}

【示例1】
用户："i like funny movies"
输出：
{"status":"ok","source_text":"i like funny movies","candidates":[{"intent":"assert","about":"self","layer":"long","type":"genre","value":"comedy","seen":"unknown","sentiment":"like","strength":"medium","certainty":0.95,"evidence":"i like funny movies"}],"current_request":{"genres":["comedy"]}}

【示例2】
用户："my boyfriend loves Adam Sandler! This way we both win."
输出：
{"status":"ok","source_text":"my boyfriend loves Adam Sandler! This way we both win.","candidates":[{"intent":"assert","about":"partner","layer":"long","type":"actor","value":"adam sandler","seen":"unknown","sentiment":"like","strength":"strong","certainty":0.9,"evidence":"my boyfriend loves Adam Sandler"},{"intent":"assert","about":"self","layer":"short","type":"context","value":"with_partner","seen":"unknown","sentiment":"like","strength":"medium","certainty":0.9,"evidence":"This way we both win"}],"current_request":{"people":["adam sandler"],"for_whom":["self","partner"]}}

请抽取："""
    return prompt


def validate_candidate(parsed, source_text):
    if parsed.get("status") not in ["ok", "empty", "error"]:
        return False, "status非法"
    if parsed.get("status") == "error" and "error_message" not in parsed:
        return False, "缺少error_message"
    if "source_text" not in parsed:
        return False, "缺少source_text"
    if "candidates" not in parsed or not isinstance(parsed["candidates"], list):
        return False, "candidates非法"
    if "turn_id" in parsed:
        return False, "非法turn_id"

    for i, c in enumerate(parsed["candidates"]):
        for f in ["intent", "about", "layer", "type", "value", "seen", "sentiment", "strength", "evidence"]:
            if f not in c: return False, f"candidate[{i}]缺少{f}"
        if "movie_id" in c: return False, f"candidate[{i}]非法movie_id"
        if c["intent"] not in ["assert", "forget"]: return False, f"candidate[{i}]intent非法"
        if c["type"] == "genre":
            for g in c["value"].lower().split("|"):
                if g not in MOVIELENS_GENRES: return False, f"genre不在白名单:{g}"
        if c["type"] == "movie" and "movie_title" not in c: return False, f"candidate[{i}]缺movie_title"
        if c["type"] == "movie" and c["layer"] != "event": return False, f"电影候选的 layer 必须是 event"

        if c["seen"] == "yes":
            ev = c["evidence"].lower();
            src = source_text.lower()
            seen_words = ["seen", "watched", "watching", "saw", "enjoyed", "liked the movie", "loved the movie",
                          "loved ", "liked "]
            if not any(w in ev or w in src for w in seen_words):
                return False, f"candidate[{i}]seen=yes无证据"

    cr = parsed.get("current_request")
    if cr is not None:
        if not isinstance(cr, dict): return False, "current_request非对象"
        allowed_cr_keys = {"genres", "exclude_genres", "styles", "people", "similar_to", "context", "constraints",
                           "for_whom"}
        for k in cr:
            if k not in allowed_cr_keys: return False, f"current_request含非法字段:{k}"
        list_fields = ["genres", "exclude_genres", "styles", "people", "similar_to", "context", "for_whom"]
        for f in list_fields:
            if f in cr and not isinstance(cr[f], list): return False, f"current_request.{f} 必须是列表"
        if "constraints" in cr and not isinstance(cr["constraints"],
                                                  dict): return False, "current_request.constraints 必须是对象"
    return True, ""


import copy
from src.memory_extractor.llm_utils import call_llm


# ... (SYSTEM_PROMPT, build_prompt, validate_candidate 保持不变) ...

def extract_memories(
        user_id: int,
        session_id: int,
        current_message: str,
        recent_dialogue: list = None,
        max_attempts: int = 3,
        llm_call_func=None
) -> dict:
    prompt = build_prompt(current_message, recent_dialogue)

    if llm_call_func is None:
        llm_call_func = call_llm

    result = llm_call_func(prompt, system_prompt=SYSTEM_PROMPT, temperature=0.0, max_attempts=max_attempts)

    if not result["success"] or not result["parsed"]:
        return {
            "status": "error", "source_text": current_message, "candidates": [],
            "current_request": None, "error_message": result["error"]
        }

    parsed = result["parsed"]

    # 【修复1】先检查类型，再覆盖 source_text，防止 list/str 抛出异常
    if not isinstance(parsed, dict):
        return {
            "status": "error", "source_text": current_message, "candidates": [],
            "current_request": None, "error_message": "大模型返回的内容不是字典"
        }

    # 【修复3】深拷贝在覆盖 source_text 之前执行，保证 raw_parsed 的纯净性
    raw_parsed = copy.deepcopy(parsed)

    # 强制覆盖 source_text
    parsed["source_text"] = current_message

    if "candidates" in parsed and not isinstance(parsed["candidates"], list):
        return {
            "status": "error", "source_text": current_message, "candidates": [],
            "current_request": None, "error_message": "candidates 不是列表"
        }

    # ================= 物理修正补丁 =================
    candidates = parsed.get("candidates", [])
    valid_candidates = []

    for c in candidates:
        if not isinstance(c, dict):
            continue

        # 【修复2】严格校验 certainty：排除 bool，排除越界，排除 NaN
        cert = c.get("certainty")
        # 如果不存在，或者不是纯数字 (且不是bool)，或者超出 0~1 范围，或者为 NaN
        if not isinstance(cert, (int, float)) or isinstance(cert, bool) or not (0 <= cert <= 1) or math.isnan(cert):
            c["certainty"] = 0.5  # 置信度存疑时，统一补中位数 0.5，避免无依据抬高

        if "strength" not in c or not c["strength"] or c["strength"] not in ["strong", "medium", "weak"]:
            c["strength"] = "medium"

        if c.get("type") == "movie" and c.get("layer") != "event":
            c["layer"] = "event"

        if c.get("seen") == "yes":
            ev = str(c.get("evidence", "")).lower()
            if not any(w in ev for w in ["seen", "watched", "saw", "enjoyed", "liked the movie", "loved"]):
                if "like" in ev or "love" in ev:
                    c["seen"] = "unknown"

        if c.get("intent") not in ["assert", "forget"]:
            c["intent"] = "assert"

        valid_candidates.append(c)

    parsed["candidates"] = valid_candidates
    # =======================================================

    ok, err = validate_candidate(parsed, current_message)
    if not ok:
        return {
            "status": "error",
            "source_text": current_message,
            "candidates": [],
            "current_request": None,
            "error_message": f"校验失败: {err}",
            "raw_parsed": raw_parsed
        }

    if "current_request" not in parsed:
        parsed["current_request"] = None

    parsed["raw_parsed"] = raw_parsed
    return parsed