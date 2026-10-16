# 07 Candidate 协议（v0.7 草案）

状态：草案，待和③确认（2026-10-06）
相关：[[06 记忆表设计]]、[[D01 记忆分三层]]、[[D02 记忆增加“关于谁”字段]]、[[D03 态度拆成两个字段]]、[[04 标注规则]]

## 一、这份协议是什么

③（记忆抽取）每处理一轮用户发言，就按这份格式把结果交给存储模块。
③负责“听懂”：这句话里有哪些信息。存储模块负责“决定”：每条信息是新增、强化、反转还是删除。
所以③只描述“听到了什么”，不判断数据库里该怎么改。

调用方式：

```python
apply_candidates(user_id, session_id, turn_id, payload)
```

user_id、session_id、turn_id 作为参数传入，不在每条候选里重复。其中 turn_id 是第几轮，由④生成，用来识别超时重试造成的重复请求，**不是③的输出，③不需要关心它**（规则见 [[08 接口说明]] 第四部分）。

---

## 二、整体结构

```json
{
  "status": "ok",
  "source_text": "用户这一轮说的完整原话",
  "candidates": [ ... ],
  "current_request": { ... }
}
```

| 字段 | 必填 | 取值 | 说明 |
|---|---|---|---|
| status | 是 | ok / empty / error | ok：有候选；empty：这句话没有值得记的信息；error：抽取失败，存储模块不写入任何东西 |
| source_text | 是 | 文本 | 用户这一轮的完整原话 |
| candidates | 是 | 列表，可以为空 | 每条候选只描述一个信息 |
| current_request | 否 | 对象 | 这一轮的当前需求，供相关性检索使用，不直接存成记忆。**缺失或为 null 时，调用方统一当作空对象 {} 处理**；如果给了但不是对象（如字符串、列表），属于协议错误，不要静默转换 |
| error_message | status=error 时必填 | 文本 | 失败原因 |

---

## 三、每条候选（candidate）的字段

| 字段 | 必填 | 取值 | 说明 |
|---|---|---|---|
| intent | 是 | assert / forget | assert：普通陈述（默认）；forget：用户明确要求忘掉。③不判断“新增还是更新”，那是存储模块的事 |
| about | 是 | self / partner / child / friend / family / other | 这是谁的偏好，默认 self |
| layer | 是 | short / long / event | 按用词判断，规则见第四部分 |
| type | 是 | genre / style / actor / director / movie / context / constraint / trait | 信息类型 |
| value | 是 | 文本 | 内容。genre 必须从第五部分的类型表中选；其他类型写英文小写的原词 |
| movie_title | type=movie 时必填 | 文本 | 用户提到的片名原文。**③ 不输出 movie_id**，片名到 movie_id 的对应由存储模块写入时统一完成 |
| movie_year | 否 | 整数 | 用户说了年份才填，用来区分同名电影，不要猜 |
| seen | 是 | yes / no / unknown | 是否看过；没提到就是 unknown |
| sentiment | 是 | like / dislike / want / neutral | 态度；want 表示没看过但想看，或者想重看 |
| strength | 是 | strong / medium / weak | 用户表达的强烈程度，见第四部分；存储模块据此换算初始置信度。**仍然要求③输出**；万一漏了，存储模块按 medium 写入并在返回原因里注明“strength 缺失”，不会丢掉这条记忆，但“favorite”和“might be good”就区分不出来了 |
| certainty | 否 | 0～1 的小数 | ③对自己这次抽取有多确定；低于阈值的候选，存储模块可以不写入 |
| evidence | 是 | 文本 | 这条信息对应的那一小段原话 |

**strength 和 certainty 的区别**：strength 说的是“用户有多喜欢”（favorite 很强，might be good 很弱）；certainty 说的是“③有多确定自己听懂了”（代词指代不清时就低）。两者不能混在一起。

---

## 四、抽取规则

### 1. 一句话多个信息，就拆成多条候选
例：“I like variety like The Lion King and Brokeback Mountain” → 三条候选（两部电影 + 一条 trait）。

### 2. layer 怎么判断（对应 D04）

下面的词是**写进 Prompt 的例子，不是完整清单**。③用大模型抽取，模型会从例子类推到相近的说法。词表按 ReDial 用户发言中的出现次数挑选（共 104,871 句用户发言），括号里是包含该词的句数。

| 用词 | layer |
|---|---|
| tonight（557）、today（519）、this weekend（233）、in the mood（210）、want to watch（178）、right now（103）、date night（68）、feel like（49） | short |
| I like（3,956）、I love（2,975）、my favorite（638）、I enjoy（198）、I prefer（90）、I always（65）、I'm a fan（37）、I usually（36） | long |
| 看过的具体电影（I've seen it、I watched it） | event |
| 分不清的，最常见的是 looking for（3,773） | short |

looking for 是用户开场最常用的说法，而且分不清长短期，所以“默认短期”这条规则会经常用到。

“短期升级为长期”由存储模块完成，③不用管。

### 3. strength 怎么判断

| 用词 | strength |
|---|---|
| love / loved、favorite、awesome、amazing、the best | strong |
| like、enjoy、good、pretty good | medium |
| might be good、maybe、I guess、okay | weak |
| hate、can't stand | strong（否定） |
| don't like、didn't like、boring、too scary、too gory | medium（否定） |
| not a huge fan、not really into | weak（否定） |

**注意礼貌用语**：great（6,615 句）、sounds good（537 句）、okay 经常只是客套话（“Great, thanks!”“Sounds good!”），不表示对某部电影的态度。只有明确指向某部电影或某个类型时才算数。

### 4. about 和 context 的边界（对应 D02）

两个问题分开问：
- **“这是谁的喜好？”** → 填 about。
- **“这次在什么情况下看？”** → 记为一条 type=context 的候选，about 填 self。

context 指观影情境，包括四类：时间（tonight、this weekend）、场合（date night）、同伴（with my kids，149 句）、心情（in the mood、bad day）。它本身不表示喜欢什么，作用是帮推荐时筛选，通常是 short。

| 原话 | 候选 |
|---|---|
| My boyfriend loves Adam Sandler | about=partner，type=actor，adam sandler，like |
| Watching with my kids tonight | about=self，type=context，with_child，layer=short |
| I'm looking for movies for my kids to watch this weekend. My son loves movies like Cars | 两条：context: with_child（short）；about=child，type=movie，cars，like |

多个孩子不区分，都填 child。

### 5. 看过和态度分开填（对应 D03）
- “I've seen it but didn't like it” → seen=yes，sentiment=dislike。
- “I haven't seen it, looks good” → seen=no，sentiment=want。
- **不能因为推荐者推荐了某部电影，就填 seen=yes 或 sentiment=like**，只看用户自己怎么说。

### 6. 看最终结论
“That one gave me nightmares but I loved it” → sentiment=like。

### 7. 什么时候填 intent=forget
只有用户明确要求系统忘掉、不要再记时才填，例：“别再记我喜欢恐怖片了”“forget that I like horror”。
“never mind”“forget that one, give me something else” 只是换一部，不是 forget（ReDial 中这类句子都属于后者，见 [[06 记忆表设计]] E15）。

### 8. 不需要抽取的
打招呼、道谢、单纯的提问（“Can you tell me about Logan?”）、观看平台（Netflix 等，暂不记录）。
整句都没有可记的信息时，返回 status=empty。

---

## 五、genre 的允许取值

状态：提议，需要和数据成员确认电影库最终使用的类型表后才算定下来。

取自 MovieLens ml-latest-small 的类型表（已核实），value 写小写：

action、adventure、animation、children、comedy、crime、documentary、drama、fantasy、film-noir、horror、musical、mystery、romance、sci-fi、thriller、war、western

为什么用这份表：genre 的作用是让推荐时能直接在电影库里筛选，所以记忆里的类型词必须和电影库里的类型词完全一致。电影库的类型准备从 MovieLens 补全，所以直接用 MovieLens 的类型表。

不使用 IMAX（放映格式，不是类型）和 (no genres listed)。

### 口语映射（依据：ReDial 用户发言中的出现次数）

| 用户的说法 | 映射为 | 次数 |
|---|---|---|
| funny | comedy | 1,547 |
| scary | horror | 560 |
| animated、cartoon | animation | 包含在 477 中 |
| science fiction | sci-fi | 包含在 353 中 |

### 组合类型：存成一条，不拆开

romantic comedy 在用户发言中出现 400 次，很常见。如果拆成“喜欢 romance”和“喜欢 comedy”两条，系统可能会推荐纯爱情片或纯喜剧，这不是用户要的。所以组合类型存成**一条**，value 把类型按字母顺序用 | 连接，例如 comedy|romance，检索时要求电影同时包含这些类型。其他组合（action comedy 29 次、horror comedy 6 次）同样处理。

### 不在类型表里的说法：记为 style

| 用户的说法 | 次数 | 处理 |
|---|---|---|
| superhero、marvel | 401 | style |
| disney | 186 | style |
| christmas、holiday | 135 | style |
| zombie、slasher | 47、18 | style |
| kids、family | 1,155 | 多数是“和孩子看”，记为 context；明确说“children's movie”时才记为 genre: children |

superhero 出现 401 次，比 western（56 次）还多，但 MovieLens 没有这个类型，只能当作 style 交给推荐模型理解。这是这份类型表的一个局限。

---

## 六、current_request：本轮的当前需求

供存储模块做相关性检索（Selective）。它描述“这一轮想找什么”，相当于一次搜索的查询条件，用完就丢，不存成记忆。

**exclude_genres**：用户这一轮明确不要的类型，用于检索时避开相关记忆。同一句话在 candidates 里仍然会产生一条 sentiment=dislike、layer=short 的记忆（负责存），两者分工不同。“not a romantic comedy”这类组合排除怎么表示，待和③确认（第九部分第 5 条）。

和 candidates 的区别：candidates 是“要记住什么”，会写进记忆库；current_request 是“这次要找什么”，用来从记忆库里挑出相关的记忆。两者会有重叠：本轮的短期需求既出现在 candidates 里（存下来，本次会话后面几轮还要用），也出现在 current_request 里（这一轮马上要用）。

| 字段 | 取值 | 例子 |
|---|---|---|
| genres | genre 取值列表 | ["comedy"] |
| styles | 文本列表 | ["light"] |
| people | 演员、导演列表 | ["adam sandler"] |
| similar_to | 片名列表（只用片名，不用 movie_id） | ["inception"] |
| context | 文本列表 | ["tonight", "with_partner"] |
| exclude_genres | genre 取值列表 | ["romance"] |
| constraints | 对象，年份用 year_from / year_to，只说一边就只填一边 | {"year_from": 1990, "year_to": 1999} |
| for_whom | about 的取值列表 | ["self", "partner"] |

用户什么需求都没说（如“推荐个周末看的”）时，current_request 可以为空（缺失、null 或 {} 都表示空），存储模块按置信度和最近使用时间返回。status=empty 或 error 时③可以不给 current_request，④取用时不要直接用下标（会出现 KeyError），也不要写成 `payload.get("current_request") or {}`（会把空字符串、空列表、0 等也变成 {}，掩盖协议错误）。应当显式判断：缺失或为 None 时用 {}；不是对象（dict）时报协议错误；其余照常使用。

---

## 七、例子

### 例 1：一句话多个信息（对话 9904）
原话：“I like variety like The Lion King and Brokeback Mountain”

```json
{
  "status": "ok",
  "source_text": "I like variety like The Lion King and Brokeback Mountain",
  "candidates": [
    {"intent": "assert", "about": "self", "layer": "event", "type": "movie",
     "value": "the lion king", "movie_title": "The Lion King",
     "seen": "unknown", "sentiment": "like", "strength": "medium",
     "evidence": "I like ... The Lion King"},
    {"intent": "assert", "about": "self", "layer": "event", "type": "movie",
     "value": "brokeback mountain", "movie_title": "Brokeback Mountain",
     "seen": "unknown", "sentiment": "like", "strength": "medium",
     "evidence": "I like ... Brokeback Mountain"},
    {"intent": "assert", "about": "self", "layer": "long", "type": "trait",
     "value": "open_to_new_genres", "seen": "unknown", "sentiment": "like",
     "strength": "medium", "evidence": "I like variety"}
  ]
}
```

### 例 2：他人偏好 + 当前需求（对话 1484）
原话：“My boyfriend loves Adam Sandler! This way we both win.”

```json
{
  "status": "ok",
  "source_text": "My boyfriend loves Adam Sandler! This way we both win.",
  "candidates": [
    {"intent": "assert", "about": "partner", "layer": "long", "type": "actor",
     "value": "adam sandler", "seen": "unknown", "sentiment": "like",
     "strength": "strong", "evidence": "My boyfriend loves Adam Sandler"}
  ],
  "current_request": {"people": ["adam sandler"], "for_whom": ["self", "partner"]}
}
```

### 例 3：看过但不喜欢（对话 8223）
原话：“I have! I wasn't a huge fan of it honestly.”（上一句推荐者提到 The Amityville Horror）

```json
{
  "status": "ok",
  "source_text": "I have! I wasn't a huge fan of it honestly.",
  "candidates": [
    {"intent": "assert", "about": "self", "layer": "event", "type": "movie",
     "value": "the amityville horror", "movie_title": "The Amityville Horror",
     "seen": "yes", "sentiment": "dislike", "strength": "weak",
     "certainty": 0.8, "evidence": "I wasn't a huge fan of it"}
  ]
}
```
“it”要结合上一句才知道是哪部电影，所以 certainty 不是 1。

### 例 4：短期需求
原话：“Do you know any good western movies? I'm really feeling in the mood for one tonight.”

```json
{
  "status": "ok",
  "source_text": "Do you know any good western movies? I'm really feeling in the mood for one tonight.",
  "candidates": [
    {"intent": "assert", "about": "self", "layer": "short", "type": "genre",
     "value": "western", "seen": "unknown", "sentiment": "like",
     "strength": "medium", "evidence": "in the mood for one tonight"}
  ],
  "current_request": {"genres": ["western"], "context": ["tonight"]}
}
```

### 例 5：明确要求遗忘（自编，ReDial 中没有真实样例）
原话：“别再记我喜欢恐怖片了。”

```json
{
  "status": "ok",
  "source_text": "别再记我喜欢恐怖片了。",
  "candidates": [
    {"intent": "forget", "about": "self", "layer": "long", "type": "genre",
     "value": "horror", "seen": "unknown", "sentiment": "like",
     "strength": "medium", "evidence": "别再记我喜欢恐怖片了"}
  ]
}
```
forget 的候选描述的是“要忘掉哪条记忆”，存储模块按 about + layer + type + value 找到它并标为 deleted。

### 例 6：没有可记的信息
原话：“Thanks, have a good day!”

```json
{"status": "empty", "source_text": "Thanks, have a good day!", "candidates": []}
```

---

## 八、存储模块怎么处理（供③了解）

1. 先检查格式：必填字段、允许取值。不合格的候选单独拒收，并在返回结果里说明原因，不影响同一轮其他候选。
2. 标准化 value（同义词、大小写、片名）。
3. 逐条处理：forget → 删除；assert → 按规则判断新增、强化、反转。
4. 返回本轮的记忆变化，供④和前端展示：

```json
{"changes": [
  {"memory_id": 12, "op": "add", "reason": "新偏好"},
  {"memory_id": 7, "op": "reinforce", "reason": "同一偏好再次出现"},
  {"op": "rejected", "reason": "genre 取值 scifi 不在类型表中"}
]}
```

---

## 九、待和③确认的问题

1. 演示时用户说中文还是英文？如果是中文，value 是否仍统一输出英文（如 科幻 → sci-fi）？（待小组讨论）
2. ~~movie_id 由谁关联~~ 已定（2026-10-09）：③只给 movie_title（和可选的 movie_year），不输出 movie_id；存储模块写入时调用统一的电影匹配函数关联。匹配函数由谁提供，待和②确认。
3. certainty 的阈值定多少？低于阈值的候选是直接丢弃，还是低置信度写入？
4. current_request 的字段是否够④的检索使用？需要和④一起确认。
5. “I want a comedy, but not a romantic comedy”：exclude_genres 写 ["romance"] 会多排除纯爱情片，是否有更合适的表示？（和③确认）

---

## 十、版本记录

| 版本 | 日期 | 改动 |
|---|---|---|
| v0.1 | 2026-10-06 | 初稿 |
| v0.2 | 2026-10-06 | 抽取规则的关键词按 ReDial 出现次数补充，并注明礼貌用语；细化 about 和 context 的边界；组合类型改为存成一条；补充不在类型表里的说法；解释 current_request 和 candidates 的区别 |
| v0.3 | 2026-10-09 | ③ 不再输出 movie_id，只给 movie_title 和可选的 movie_year；current_request 增加 exclude_genres，年份改为 year_from / year_to，similar_to 只用片名 |
| v0.4 | 2026-10-11 | 调用方式增加 turn_id 参数（由④传入，不属于 payload，③不输出） |
| v0.5 | 2026-10-11 | 例 1 两部电影的 seen 由 yes 改为 unknown（用户没有说看过，按第四部分第 5 条不能推断）；明确 current_request 缺失或 null 一律视为 {}，非对象是协议错误 |
| v0.6 | 2026-10-12 | 取用 current_request 的写法改为显式判断，不再用 `or {}` |
| v0.7 | 2026-10-16 | 注明 strength 缺失时存储模块的兜底行为（按 medium 写入并提示），③仍应输出 |
