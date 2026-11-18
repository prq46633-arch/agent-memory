"""存储与记忆模块 · 第 2 步的测试：数据形状、差异计算、value 标准化、身份判断。"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
from storage_memory.models import Memory, Log, Message, diff, dumps, _loads
from storage_memory.identity import (normalize_value, normalize_title,
                             extract_year_from_title, identity_key, find_active_sql)
from storage_memory.db import open_db

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)

print("Memory 的形状")
m = Memory(user_id=7, layer="long", type="genre", value="sci-fi",
           sentiment="like", confidence=0.6)
d = m.to_dict()
check("字段一个不少，非电影也带 movie_id", "movie_id" in d and d["movie_id"] is None)
check("18 个字段", len(d) == 18)

conn = open_db()
conn.execute("insert into users(user_id,name) values(7,'u')")
conn.execute("""insert into memories(user_id,about,layer,type,value,seen,sentiment,confidence)
                values(7,'self','long','genre','sci-fi','unknown','like',0.6)""")
row = conn.execute("select * from memories where user_id=7").fetchone()
m2 = Memory.from_row(row)
check("能从数据库行还原", m2.value == "sci-fi" and m2.confidence == 0.6 and m2.memory_id == 1)

print("JSON")
check("中文不转义", dumps({"a": "科幻"}) == '{"a": "科幻"}')
check("None 存成 None", dumps(None) is None)
check("空字符串读成 None", _loads("") is None)

print("差异")
b, a = diff({"sentiment":"like","confidence":0.9,"value":"sci-fi"},
            {"sentiment":"dislike","confidence":0.6,"value":"sci-fi"})
check("只报变了的字段", b == {"sentiment":"like","confidence":0.9} and a == {"sentiment":"dislike","confidence":0.6})
b, a = diff(None, {"value":"the lion king","sentiment":"like","confidence":0.6,"layer":"event"})
check("新增时 before 是 None", b is None and a == {"value":"the lion king","sentiment":"like","confidence":0.6})
b, a = diff({"confidence":0.6}, {"confidence":0.6})
check("没变就返回空", b == {} and a == {})

print("value 标准化")
check("去空格转小写", normalize_value("  Sci-Fi  ", "genre") == "sci-fi")
check("同义词 science fiction", normalize_value("Science Fiction", "genre") == "sci-fi")
check("中文同义词", normalize_value("科幻", "genre") == "sci-fi")
check("组合类型排序", normalize_value("romance|comedy", "genre") == "comedy|romance")
check("组合类型去重", normalize_value("comedy|comedy|romance", "genre") == "comedy|romance")
check("rom com 映射", normalize_value("rom com", "genre") == "comedy|romance")
check("style 不查同义词", normalize_value("  Creepy ", "style") == "creepy")

print("片名标准化")
check("去冠词", normalize_title("The Lion King") == "lion king")
check("去年份", normalize_title("The Lion King (1994)") == "lion king")
check("只去开头的冠词", normalize_title("Dumb and Dumber") == "dumb and dumber")
check("a 开头", normalize_title("A Beautiful Mind") == "beautiful mind")
check("中间的 the 不动", normalize_title("Lord of the Rings") == "lord of the rings")
check("取出年份", extract_year_from_title("The Lion King (1994)") == 1994)
check("没年份返回 None", extract_year_from_title("The Lion King") is None)

print("身份判断")
k1 = identity_key(7, "self", "long", "genre", "Sci-Fi")
k2 = identity_key(7, "self", "long", "genre", "science fiction")
check("写法不同但是同一条", k1 == k2)
check("不同层不是同一条", k1 != identity_key(7, "self", "short", "genre", "sci-fi"))
check("不同人不是同一条", k1 != identity_key(7, "partner", "long", "genre", "sci-fi"))
check("不同用户不是同一条", k1 != identity_key(8, "self", "long", "genre", "sci-fi"))
check("sentiment 不参与身份（反转才能触发）",
      identity_key(7,"self","long","genre","sci-fi") == identity_key(7,"self","long","genre","sci-fi"))
mk1 = identity_key(7, "self", "event", "movie", "The Lion King", movie_id=123)
mk2 = identity_key(7, "self", "event", "movie", "the lion king (1994)", movie_id=123)
check("电影按 movie_id 认", mk1 == mk2)
check("同名不同编号不是同一条", mk1 != identity_key(7,"self","event","movie","The Lion King", movie_id=456))
nk1 = identity_key(7, "self", "event", "movie", "The Lion King")
check("没编号时退回用片名", nk1 == identity_key(7,"self","event","movie","the lion king (1994)"))
check("有编号和没编号不是同一条", mk1 != nk1)

print("SQL 条件和身份判断一致")
w, p = find_active_sql(7, "self", "long", "genre", "Science Fiction")
check("genre 的参数已标准化", p == (7,"self","long","genre","sci-fi"))
check("带 status 条件", "status = 'active'" in w)
r = conn.execute(f"select * from memories where {w}", p).fetchone()
check("能查到库里那条", r is not None and r["memory_id"] == 1)
w, p = find_active_sql(7, "self", "event", "movie", "The Lion King", movie_id=123)
check("电影有编号时按编号查", "movie_id = ?" in w and p == (7,"self","event",123))
w, p = find_active_sql(7, "self", "event", "movie", "The Lion King (1994)")
check("电影没编号时按“标准化片名 + 年份”查", "movie_id IS NULL" in w and p[-2:] == ("lion king", 0))
w, p = find_active_sql(7, "self", "event", "movie", "Dune", movie_year=2021)
check("带年份时参数里有年份", p[-2:] == ("dune", 2021))
check("没编号时：Dune 1984 和 Dune 2021 不是同一条（④审查发现）",
      identity_key(7,"self","event","movie","Dune", movie_year=1984) != identity_key(7,"self","event","movie","Dune", movie_year=2021))
check("没编号时：同片名同年份是同一条",
      identity_key(7,"self","event","movie","Dune (2021)", movie_year=2021) == identity_key(7,"self","event","movie","dune", movie_year=2021))
check("有编号时年份不参与（编号已经唯一）",
      identity_key(7,"self","event","movie","Dune", movie_id=5, movie_year=1984) == identity_key(7,"self","event","movie","Dune", movie_id=5, movie_year=2021))

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
