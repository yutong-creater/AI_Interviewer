"""AI 模拟面试官（Agent 版）：给模型几个工具，让它自己决定出什么题、要不要追问、何时结束。

和 interviewer.py（工作流版）实现同一个产品，用来做对比实验：
自主性更强的 Agent，在流程稳定性、评分区分度、成本上表现如何？结论见 README。
运行：python agent_interviewer.py --track ai_product
"""
import argparse
import json
import sys

import config
from llm import _client

SYSTEM = """你是{track}岗位的面试官。面试流程：先请候选人自我介绍，然后考察 {n} 道技术题，每题可以追问最多 {f} 次，最后请候选人反问，然后结束。
规则：
- 出题必须调用 get_question，不要自己编题。
- 每道题问完（含追问）后，必须调用 record_score 记录得分（1~5）和遗漏要点。
- 根据候选人表现调整难度：答得好就提高 difficulty，答得差就降低。
- 不要透露参考答案。每次只说一段话，口语化。
- 全部结束后调用 end_interview。"""

TOOLS = [
    {"type": "function", "function": {
        "name": "get_question", "description": "从题库取一道没考过的题，返回题目和评分要点",
        "parameters": {"type": "object", "properties": {
            "difficulty": {"type": "integer", "description": "难度 1~3"}}, "required": ["difficulty"]}}},
    {"type": "function", "function": {
        "name": "record_score", "description": "记录一道题的最终得分",
        "parameters": {"type": "object", "properties": {
            "question_id": {"type": "string"}, "score": {"type": "integer"},
            "missed_points": {"type": "array", "items": {"type": "string"}}},
            "required": ["question_id", "score"]}}},
    {"type": "function", "function": {
        "name": "end_interview", "description": "结束面试", "parameters": {"type": "object", "properties": {}}}},
]


class AgentInterview:
    def __init__(self, track="java_backend", n_questions=config.QUESTIONS_PER_INTERVIEW, max_followups=config.MAX_FOLLOWUPS):
        bank = json.loads((config.ROOT / "question_bank.json").read_text(encoding="utf-8"))[track]
        self.track_name, self.pool = bank["name"], bank["questions"]
        self.asked, self.scores, self.done = [], {}, False
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0, "tool_calls": 0}
        self.messages = [{"role": "system", "content": SYSTEM.format(track=self.track_name, n=n_questions, f=max_followups)}]
        self.client = _client(config.LLM_BASE_URL, config.LLM_API_KEY)

    def _run_tool(self, name, args):
        self.usage["tool_calls"] += 1
        if name == "get_question":
            left = [q for q in self.pool if q["id"] not in self.asked]
            if not left:
                return {"error": "题库已用完，请进入反问环节"}
            q = min(left, key=lambda x: abs(x["difficulty"] - int(args.get("difficulty", 1))))
            self.asked.append(q["id"])
            return {"question_id": q["id"], "question": q["question"], "key_points": q["key_points"]}
        if name == "record_score":
            self.scores[args.get("question_id")] = args
            return {"ok": True}
        if name == "end_interview":
            self.done = True
            return {"ok": True}
        return {"error": f"未知工具 {name}"}

    def step(self, user_text=None, max_rounds=6):
        """候选人说一句话 → 模型可能连续调用几个工具 → 最终说一句话给候选人。"""
        if user_text is not None:
            self.messages.append({"role": "user", "content": user_text})
        for _ in range(max_rounds):  # 防止模型无限调用工具
            resp = self.client.chat.completions.create(model=config.LLM_MODEL, messages=self.messages,
                                                       tools=TOOLS, temperature=0.3)
            self.usage["llm_calls"] += 1
            if resp.usage:
                self.usage["prompt_tokens"] += resp.usage.prompt_tokens
                self.usage["completion_tokens"] += resp.usage.completion_tokens
            msg = resp.choices[0].message
            self.messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                return msg.content or ""
            for call in msg.tool_calls:
                try:
                    args = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = self._run_tool(call.function.name, args)
                self.messages.append({"role": "tool", "tool_call_id": call.id,
                                      "content": json.dumps(result, ensure_ascii=False)})
            if self.done:
                return msg.content or "面试结束，感谢参加。"
        return "（Agent 超过最大工具调用轮数，强制结束本轮）"

    def report(self):
        """Agent 版复盘报告：复用工作流版的多维评分 Prompt，逐题信息从 scores/asked 重建。"""
        from interviewer import REPORT_PROMPT
        from llm import chat_json

        qmap = {q["id"]: q for q in self.pool}
        lines = []
        for i, qid in enumerate(self.asked, 1):
            q = qmap.get(qid, {})
            rec = self.scores.get(qid, {})
            miss = "、".join(rec.get("missed_points") or []) or "无"
            lines.append(f"### 第{i}题 [{q.get('topic', '')}] {q.get('question', '')}\n"
                         f"- 得分 {rec.get('score', '-')}/5\n- 遗漏：{miss}\n")

        dialog = []
        for m in self.messages:
            role, content = m.get("role"), m.get("content")
            if role == "user" and content and content != "（候选人已进入面试间）":
                dialog.append(f"候选人：{content}")
            elif role == "assistant" and content and not m.get("tool_calls"):
                dialog.append(f"面试官：{content}")
        records_text = "\n\n".join(lines) + "\n\n完整对话记录：\n" + "\n".join(dialog)

        prompt = REPORT_PROMPT.format(track=self.track_name, records=records_text)
        try:
            assess = chat_json([{"role": "user", "content": prompt}])
        except Exception as exc:
            print(f"[agent report fallback] {exc}")
            assess = {"final_assessment": "复盘生成失败。", "categories": [],
                      "strengths": [], "areas_for_improvement": [], "knowledge_gaps": []}
        self.assessment = assess

        cats = assess.get("categories") or []
        cat_scores = [int(c.get("score", 0)) for c in cats]
        overall = round(sum(cat_scores) / len(cat_scores)) if cat_scores else 0
        scores = [int(v.get("score", 0)) for v in self.scores.values() if v.get("score")]
        avg = sum(scores) / max(len(scores), 1) if scores else 0

        parts = [f"# 面试复盘（Agent 版）：{self.track_name}\n",
                 f"**综合评分 {overall}/100** · 逐题平均 {avg:.1f}/5 · 共 {len(self.asked)} 题\n"]
        if cats:
            rows = "\n".join(f"| {c.get('name', '')} | {int(c.get('score', 0))}/100 | {c.get('comment', '')} |" for c in cats)
            parts.append(f"## 多维评分\n\n| 维度 | 得分 | 点评 |\n|---|---|---|\n{rows}\n")
        if assess.get("final_assessment"):
            parts.append(f"## 总体评价\n\n{assess['final_assessment']}\n")
        if assess.get("strengths"):
            parts.append("## 优势\n\n" + "\n".join(f"- {s}" for s in assess["strengths"]) + "\n")
        if assess.get("areas_for_improvement"):
            parts.append("## 待改进\n\n" + "\n".join(f"- {s}" for s in assess["areas_for_improvement"]) + "\n")
        parts.append("## 逐题分析\n\n" + "\n\n".join(lines) + "\n")
        if assess.get("knowledge_gaps"):
            parts.append("## 最需要补的知识点\n\n" +
                         "\n".join(f"- **{g.get('topic', '')}**：{g.get('advice', '')}" for g in assess["knowledge_gaps"]) + "\n")
        parts.append(f"\n> 本场 Agent 版消耗：prompt {self.usage['prompt_tokens']} + completion {self.usage['completion_tokens']} tokens，"
                     f"模型调用 {self.usage['llm_calls']} 次，工具调用 {self.usage['tool_calls']} 次。\n")
        return "\n".join(parts)

    def save(self, report_md):
        import time
        config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        data = {"track": self.track_name, "mode": "agent", "scores": self.scores,
                "asked": self.asked, "usage": self.usage,
                "assessment": getattr(self, "assessment", None), "messages": self.messages}
        (config.OUTPUT_DIR / f"session_{stamp}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        (config.OUTPUT_DIR / f"report_{stamp}.md").write_text(report_md, encoding="utf-8")
        return stamp


def main():
    # Windows 控制台中文乱码修复：强制 stdout/stderr 按 UTF-8 输出
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--track", default="java_backend", choices=["java_backend", "ai_product"])
    args = parser.parse_args()
    s = AgentInterview(args.track)
    print("面试官：" + s.step("（候选人已进入面试间）"))
    while not s.done:
        answer = input("\n你：").strip()
        if answer:
            print("\n面试官：" + s.step(answer))
    print(f"\n得分记录：{json.dumps(s.scores, ensure_ascii=False)}\n用量：{s.usage}")


if __name__ == "__main__":
    main()
