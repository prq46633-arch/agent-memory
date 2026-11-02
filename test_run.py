import os
import sys
import json

# 强制让 Python 找到当前项目的路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.memory_extractor.extractor import extract_memories

if __name__ == "__main__":
    print("🚀 开始测试记忆抽取模块...")

    msg = "I love sci-fi movies like Inception, but I hate horror."

    result = extract_memories(
        user_id=1,
        session_id=1001,
        current_message=msg,
        recent_dialogue=None
    )

    print("✅ 抽取完成，结果如下：")
    print(json.dumps(result, indent=2, ensure_ascii=False))
