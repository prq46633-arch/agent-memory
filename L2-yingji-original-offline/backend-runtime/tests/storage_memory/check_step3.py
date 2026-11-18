"""存储与记忆模块 · 第 3 步的测试：rules.py。重点对着 09 文档里写过的数字验。
注意：这些测试一个都不建库，因为规则是纯函数。"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
from storage_memory.config import MemoryConfig
from storage_memory.rules import *

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)
close = lambda a, b: abs(a - b) < 1e-3

def cand(**kw):
    base = dict(intent="assert", about="self", layer="long", type="genre", value="sci-fi",
                seen="unknown", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base

print("R0 过滤")
check("合格的候选通过", check_candidate(cand()) is None)
check("value=123 被拒收，不抛异常（④审查发现）", "value 必须是文本" in (check_candidate(cand(value=123)) or ""))
check("value 是列表被拒收", check_candidate(cand(value=["comedy"])) is not None)
check("movie_title=123 被拒收", "movie_title 必须是文本" in (check_candidate(cand(type="movie", layer="event", movie_title=123)) or ""))
check("movie_title 全是空格被拒收", check_candidate(cand(type="movie", layer="event", movie_title="   ")) is not None)
check("movie_year 是字符串被拒收", "movie_year" in (check_candidate(cand(type="movie", layer="event", movie_title="Dune", movie_year="1984")) or ""))
check("movie_year=3000 被拒收", check_candidate(cand(type="movie", layer="event", movie_title="Dune", movie_year=3000)) is not None)
check("movie_year=True 被拒收", check_candidate(cand(type="movie", layer="event", movie_title="Dune", movie_year=True)) is not None)
check("evidence 不是文本被拒收", check_candidate(cand(evidence=5)) is not None)
check("about=123 被拒收", check_candidate(cand(about=123)) is not None)
check("genre 不在类型表被拒", "不在类型表" in (check_candidate(cand(value="scifi-ish")) or ""))
check("scifi 经同义词映射后通过", check_candidate(cand(value="scifi")) is None)
check("funny 映射成 comedy 后通过", check_candidate(cand(value="funny")) is None)
check("组合类型通过", check_candidate(cand(value="comedy|romance")) is None)
check("组合里有一个非法就拒", check_candidate(cand(value="comedy|superhero")) is not None)
check("layer 非法被拒", "layer" in (check_candidate(cand(layer="medium")) or ""))
check("sentiment=love 被拒", check_candidate(cand(sentiment="love")) is not None)
check("strength 缺失不拒收（由写入时兜底）", check_candidate(cand(strength=None)) is None)
c_no = cand(); del c_no["strength"]
check("strength 这个键都没有也不拒收", check_candidate(c_no) is None)
check("strength 给了但取值不对仍然拒收", "strength" in (check_candidate(cand(strength="very")) or ""))
check("兜底：缺失按 medium，并标记缺失", strength_or_default(c_no) == ("medium", True))
check("兜底：给了就用给的", strength_or_default(cand(strength="strong")) == ("strong", False))
check("movie 没片名被拒", check_candidate(cand(type="movie", value="")) is not None)
check("movie 有片名通过", check_candidate(cand(type="movie", value="", movie_title="Dune", layer="event")) is None)
check("movie 记成 long 被拒", "应为 event" in (check_candidate(cand(type="movie", movie_title="Dune", layer="long")) or ""))
check("movie 记成 short 被拒", check_candidate(cand(type="movie", movie_title="Dune", layer="short")) is not None)
check("forget 电影时不看 layer", check_candidate(cand(intent="forget", type="movie", movie_title="Dune", layer="long", sentiment=None, strength=None)) is None)
check("certainty 低于阈值被拒", "低于阈值" in (check_candidate(cand(certainty=0.3)) or ""))
check("certainty 达到阈值通过", check_candidate(cand(certainty=0.5)) is None)
check("没给 certainty 不过滤（07 里是选填）", check_candidate(cand()) is None)
check("certainty=1.5 被拒", check_candidate(cand(certainty=1.5)) is not None)
check("forget 不检查态度字段", check_candidate(cand(intent="forget", sentiment=None, strength=None)) is None)
check("intent 非法被拒", check_candidate(cand(intent="update")) is not None)
check("阈值可配置", check_candidate(cand(certainty=0.3), MemoryConfig(certainty_threshold=0.2)) is None)

print("R2 初始置信度")
check("weak/medium/strong = 0.4/0.6/0.8",
      [initial_confidence(s) for s in ("weak","medium","strong")] == [0.4, 0.6, 0.8])

print("R2/R3/R4 态度")
check("库里没有 → add", sentiment_action(None, "like") == "add")
check("相同 → reinforce", sentiment_action("like", "like") == "reinforce")
check("want 对 want → reinforce", sentiment_action("want", "want") == "reinforce")
check("like 对 dislike → change", sentiment_action("like", "dislike") == "change")
check("want 对 like → change（看过之后有了评价）", sentiment_action("want", "like") == "change")

print("R3 强化（09 的例子：0.6 → 0.72 → 0.804 → 0.863 → 0.904）")
c, seq = 0.6, []
for _ in range(4): c = reinforce(c); seq.append(round(c, 3))
check(f"序列 {seq}", seq == [0.72, 0.804, 0.863, 0.904])
c = 0.6
for _ in range(100): c = reinforce(c)
check("强化 100 次也不超过 1", c <= 1)
check("第五次和第六次可区分", reinforce(0.904) != 0.904)

print("R5 seen 只进不退")
check("unknown → yes", next_seen("unknown", "yes") == "yes")
check("unknown → no", next_seen("unknown", "no") == "no")
check("no → yes", next_seen("no", "yes") == "yes")
check("yes → no 被忽略", next_seen("yes", "no") == "yes")
check("no → unknown 被忽略", next_seen("no", "unknown") == "no")
check("yes → unknown 被忽略", next_seen("yes", "unknown") == "yes")

print("R6 升级")
check("1 次会话不升级", not should_promote(1))
check("2 次会话升级", should_promote(2))

print("R8 衰减")
check("没用到的长期记忆衰减", should_decay("long", False))
check("用到了的不衰减", not should_decay("long", True))
check("事件记忆不衰减", not should_decay("event", False))
check("短期记忆不衰减（已在 R7 过期）", not should_decay("short", False))
check("关掉开关就不衰减", not should_decay("long", False, MemoryConfig(decay_enabled=False)))
check("0.9 × 0.85 = 0.765", close(decay(0.9), 0.765))
c, n = 0.9, 0
while c >= 0.2: c = decay(c); n += 1
check(f"从 0.9 开始第 {n} 次低于 0.2（09 写的是第 10 次）", n == 10)
for init, expect in ((0.4,5),(0.6,7),(0.8,9)):
    c, n = init, 0
    while c >= 0.2: c = decay(c); n += 1
    check(f"从 {init} 开始第 {n} 次（09 写的是第 {expect} 次）", n == expect)

print("R9 遗忘")
check("默认开关关着，再低也不遗忘", not should_forget(0.01))
on = MemoryConfig(forget_enabled=True)
check("打开后 0.18 遗忘", should_forget(0.18, on))
check("打开后 0.2 不遗忘（低于才遗忘）", not should_forget(0.2, on))

print("新近度")
check("1.0 / 0.5 / 0.25 / 0.1", [recency(n) for n in (0,1,3,9)] == [1.0, 0.5, 0.25, 0.1])
check("None 当作 0", recency(None) == 1.0)

print("相关性")
req = {"genres": ["comedy"], "styles": ["light"], "context": ["tonight"], "for_whom": ["self","partner"]}
check("类型对上", relevance({"type":"genre","value":"comedy","about":"self"}, req) == 1)
check("类型对不上", relevance({"type":"genre","value":"sci-fi","about":"self"}, req) == 0)
check("组合类型部分对上", relevance({"type":"genre","value":"comedy|romance","about":"self"}, req) == 1)
check("请求里写 Funny 也能对上 comedy", relevance({"type":"genre","value":"comedy","about":"self"}, {"genres":["Funny"]}) == 1)
check("排除的类型也算相关（要让④知道）", relevance({"type":"genre","value":"horror","about":"self"}, {"exclude_genres":["horror"]}) == 1)
check("风格对上", relevance({"type":"style","value":"light","about":"self"}, req) == 1)
check("情境对上", relevance({"type":"context","value":"tonight","about":"self"}, req) == 1)
check("for_whom 含 partner，女朋友的记忆参与", relevance({"type":"genre","value":"comedy","about":"partner"}, req) == 1)
check("for_whom 不含 child，孩子的记忆不参与", relevance({"type":"genre","value":"comedy","about":"child"}, req) == 0)
check("没给 for_whom 时只算自己", relevance({"type":"genre","value":"comedy","about":"partner"}, {"genres":["comedy"]}) == 0)
check("演员对上", relevance({"type":"actor","value":"adam sandler","about":"self"}, {"people":["Adam Sandler"]}) == 1)
check("Adam Sandler 和喜剧对不上（已知局限）", relevance({"type":"actor","value":"adam sandler","about":"self"}, {"genres":["comedy"]}) == 0)
check("电影按片名对上", relevance({"type":"movie","value":"inception","movie_title":"Inception","about":"self"}, {"similar_to":["inception"]}) == 1)
check("片名带 The 也对上", relevance({"type":"movie","value":"lion king","movie_title":"The Lion King","about":"self"}, {"similar_to":["Lion King"]}) == 1)
check("空请求全是 0", relevance({"type":"genre","value":"comedy","about":"self"}, {}) == 0)
check("None 请求全是 0", relevance({"type":"genre","value":"comedy","about":"self"}, None) == 0)
check("trait 没有对应字段", relevance({"type":"trait","value":"open_to_new_genres","about":"self"}, req) == 0)

print("打分（09 算例：0.76 / 0.37 / 0.20）")
check("喜欢喜剧 0.76", close(score(1, 0.7, 0.25), 0.76))
check("喜欢科幻 0.37", close(score(0, 0.9, 0.5), 0.37))
check("看过盗梦空间 0.20", close(score(0, 0.6, 0.1), 0.20))

print("优先层")
check("本次会话的短期记忆优先", is_priority({"layer":"short","session_id":5,"sentiment":"want"}, 0, 5))
check("上次会话的短期记忆不优先", not is_priority({"layer":"short","session_id":4,"sentiment":"want"}, 0, 5))
check("相关的负面偏好优先", is_priority({"layer":"long","session_id":1,"sentiment":"dislike"}, 1, 5))
check("不相关的负面偏好不优先", not is_priority({"layer":"long","session_id":1,"sentiment":"dislike"}, 0, 5))

print("Top-K")
items = [{"id":i,"priority":p,"score":s} for i,(p,s) in enumerate(
    [(False,0.9),(True,0.3),(False,0.5),(True,0.6),(False,0.7)])]
top = [x["id"] for x in select_top_k(items, 3)]
check(f"先优先层再按分数 {top}", top == [3, 1, 0])
check("k 是严格上限", len(select_top_k(items, 2)) == 2)
many = [{"id":i,"priority":True,"score":i/10} for i in range(15)]
check("优先层超过 k 也截断，留分数最高的", [x["id"] for x in select_top_k(many, 3)] == [14,13,12])

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
