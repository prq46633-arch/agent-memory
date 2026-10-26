import os
import json
import time
import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
API_URL = "https://api.deepseek.com/chat/completions"


def call_llm(prompt: str, system_prompt: str = None, temperature: float = 0.0, max_attempts: int = 3,
             post_func=None) -> dict:
    """
    通用 LLM 调用接口。
    :param post_func: 允许注入底层的 HTTP POST 函数（用于④的安全传输或离线Mock）。默认使用 requests.post。
    """
    if not API_KEY:
        return {"success": False, "content": None, "parsed": None, "error": "未配置 DEEPSEEK_API_KEY"}

    # 如果没有注入，就用默认的 requests.post
    if post_func is None:
        post_func = requests.post

    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json"
    }

    data = {
        "model": "deepseek-chat",
        "messages": [],
        "max_tokens": 8192,
        "stream": False,
        "temperature": temperature
    }

    if system_prompt:
        data["messages"].append({"role": "system", "content": system_prompt})
    data["messages"].append({"role": "user", "content": prompt})

    last_error = "Unknown error"

    for attempt in range(max_attempts):
        try:
            # 使用注入的 post_func
            resp = post_func(API_URL, headers=headers, data=json.dumps(data).encode('utf-8'), timeout=120)

            if resp.status_code != 200:
                last_error = f"HTTP Status {resp.status_code}"
                continue

            res_json = resp.json()
            msg = res_json["choices"][0]["message"]
            content = msg.get("content")
            finish_reason = res_json["choices"][0].get("finish_reason")

            if not content or finish_reason == "length":
                last_error = f"Empty or truncated content, finish_reason={finish_reason}"
                continue

            clean = content.strip()
            if clean.startswith("```json"): clean = clean[7:]
            if clean.startswith("```"): clean = clean[3:]
            if clean.endswith("```"): clean = clean[:-3]
            clean = clean.strip()

            try:
                parsed = json.loads(clean)
            except json.JSONDecodeError as e:
                last_error = f"JSON解析失败: {str(e)}"
                continue

            return {"success": True, "content": content, "parsed": parsed, "error": None}

        except Exception as e:
            last_error = f"请求异常: {type(e).__name__}"
            print(f"尝试 {attempt + 1}/{max_attempts} 失败: {last_error}")
            time.sleep(1)

    return {"success": False, "content": None, "parsed": None, "error": f"尝试{max_attempts}次后仍失败: {last_error}"}