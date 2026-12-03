"""大模型调用封装：对话、JSON 输出、向量化。换模型只改 .env，不改代码。"""
import json
import time

import config

_clients = {}
USAGE = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}  # 累计 token 用量，便于统计成本


def _client(base_url, api_key):
    from openai import OpenAI  # 延迟导入：不调模型的模块（切片、BM25）不装 openai 也能跑

    key = (base_url, api_key)
    if key not in _clients:
        if not api_key:
            raise RuntimeError("缺少 API Key：复制 .env.example 为 .env 并填写")
        _clients[key] = OpenAI(base_url=base_url, api_key=api_key)
    return _clients[key]


def chat(messages, model=None, temperature=0.2, base_url=None, api_key=None, retries=3):
    """返回 (回复文本, 耗时秒, usage)。usage 用来算成本。"""
    client = _client(base_url or config.LLM_BASE_URL, api_key or config.LLM_API_KEY)
    for attempt in range(retries):
        try:
            start = time.time()
            resp = client.chat.completions.create(
                model=model or config.LLM_MODEL,
                messages=messages,
                temperature=temperature,
            )
            usage = resp.usage.model_dump() if resp.usage else {}
            USAGE["llm_calls"] += 1
            USAGE["prompt_tokens"] += usage.get("prompt_tokens", 0)
            USAGE["completion_tokens"] += usage.get("completion_tokens", 0)
            return resp.choices[0].message.content, time.time() - start, usage
        except Exception as exc:  # 网络抖动、限流时退避重试
            if attempt == retries - 1:
                raise
            print(f"[retry {attempt + 1}] {exc}")
            time.sleep(2 ** attempt)


def chat_json(messages, **kwargs):
    """要求模型输出 JSON，并做容错解析（去掉 ```json 包裹）。"""
    text, _, _ = chat(messages, temperature=0, **kwargs)
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"模型没有返回 JSON：{text[:200]}")
    return json.loads(text[start:end + 1])


def embed(texts, batch_size=32):
    """批量向量化，返回 list[list[float]]。"""
    client = _client(config.EMB_BASE_URL, config.EMB_API_KEY)
    vectors = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        resp = client.embeddings.create(model=config.EMB_MODEL, input=batch)
        vectors.extend(item.embedding for item in resp.data)
        print(f"embedded {min(i + batch_size, len(texts))}/{len(texts)}")
    return vectors
