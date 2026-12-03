"""AI 模拟面试官（工作流版）：代码控制流程，大模型只负责"评估回答"和"生成追问"。

流程：开场 → 自我介绍 → N 道主问题（按表现自适应调难度，每题最多追问 MAX_FOLLOWUPS 次）→ 反问 → 复盘报告
运行：python interviewer.py --track java_backend   （或 ai_product）
"""
import argparse
import json
import sys
import time

import config
from llm import chat, chat_json

EVAL_PROMPT = """你是{track}岗位的面试官，正在考察候选人对一道题的回答。根据评分要点，评估候选人在这道题上的整体表现（含之前的追问），输出 JSON：
{{
  "score": 1到5的整数,
  "hit_points": ["已答到的要点"],
  "missed_points": ["没答到或答错的要点"],
  "answer_type": "normal 或 dont_know（明确说不会）或 off_topic（答非所问）",
  "followup_question": "一个追问：有遗漏就针对最重要的遗漏点问，答得完整就往深一层问。口语化，一句话，不要透露答案",
  "comment": "一句话点评"
}}
评分标准：5=要点全对且有自己的理解；4=主要要点正确；3=答对一半；2=只答到皮毛或有明显错误；1=不会或完全错误。

题目：{question}
评分要点：{key_points}
本题对话记录：
{dialog}
只输出 JSON。"""

REPORT_PROMPT = """你是资深面试官。根据下面的面试记录，输出一份结构化复盘（JSON），字段如下：
{{
  "final_assessment": "总体评价，3 句话以内，直说问题，不要客套",
  "categories": [
    {{"name": "沟通表达", "score": 0到100的整数, "comment": "一句话点评，指出具体问题"}},
    {{"name": "技术知识", "score": 0到100的整数, "comment": "一句话点评"}},
    {{"name": "问题解决", "score": 0到100的整数, "comment": "一句话点评"}},
    {{"name": "岗位匹配", "score": 0到100的整数, "comment": "一句话点评"}},
    {{"name": "自信与清晰度", "score": 0到100的整数, "comment": "一句话点评"}}
  ],
  "strengths": ["优势，最多 3 条"],
  "areas_for_improvement": ["待改进，最多 3 条"],
  "knowledge_gaps": [{{"topic": "知识点", "advice": "具体学习建议"}}]
}}
评分锚点（0~100）：90~100=优秀能举一反三；75~89=良好要点完整；60~74=及格答对一半以上；40~59=偏弱只到皮毛；0~39=不会或错误。
knowledge_gaps 只列最重要的 3 个，每个给具体可执行的学习建议。

岗位：{track}
面试记录：
{records}
只输出 JSON。"""


class InterviewSession:
    def __init__(self, track="java_backend", n_questions=config.QUESTIONS_PER_INTERVIEW,
                 max_followups=config.MAX_FOLLOWUPS, bank_path=config.ROOT / "question_bank.json"):
        bank = json.loads(open(bank_path, encoding="utf-8").read())[track]
        self.track_name, self.pool = bank["name"], bank["questions"]
        self.n_questions, self.max_followups = n_questions, max_followups
        self.stage = "intro"  # intro → question → reverse → done
        self.records = []      # 每道主问题一条：{question, dialog, evals}
        self.transcript = []   # 完整对话，存档用
        self.difficulty = 1

    # ---------- 选题：根据上一题得分自适应调难度，尽量不重复考点 ----------
    def _next_question(self):
        used = {r["question"]["id"] for r in self.records}
        used_topics = {r["question"]["topic"] for r in self.records}
        candidates = [q for q in self.pool if q["id"] not in used]
        if not candidates:
            return None
        return min(candidates, key=lambda q: (abs(q["difficulty"] - self.difficulty), q["topic"] in used_topics))

    def _say(self, text):
        self.transcript.append({"role": "interviewer", "content": text})
        return text

    def _ask_new_question(self, prefix=""):
        q = self._next_question() if len(self.records) < self.n_questions else None
        if q is None:
            self.stage = "reverse"
            return self._say(prefix + "技术问题就问到这里。你有什么想问我的吗？")
        self.records.append({"question": q, "dialog": [("面试官", q["question"])], "evals": []})
        return self._say(f"{prefix}第 {len(self.records)} 题：{q['question']}")

    def _evaluate(self, record):
        dialog = "\n".join(f"{who}：{text}" for who, text in record["dialog"])
        prompt = EVAL_PROMPT.format(track=self.track_name, question=record["question"]["question"],
                                    key_points="；".join(record["question"]["key_points"]), dialog=dialog)
        try:
            return chat_json([{"role": "user", "content": prompt}])
        except Exception as exc:  # 评估失败不中断面试，记一个中性结果继续
            print(f"[eval fallback] {exc}")
            return {"score": 3, "hit_points": [], "missed_points": [], "answer_type": "normal",
                    "followup_question": "", "comment": "评估失败"}

    # ---------- 对外接口 ----------
    def start(self):
        return self._say(f"你好，我是今天{self.track_name}岗位的面试官。先用 1 分钟做个自我介绍吧。")

    def reply(self, answer):
        self.transcript.append({"role": "candidate", "content": answer})
        if self.stage == "intro":
            self.stage = "question"
            return self._ask_new_question("好的，了解了。我们开始技术问题。\n")

        if self.stage == "question":
            record = self.records[-1]
            record["dialog"].append(("候选人", answer))
            ev = self._evaluate(record)
            record["evals"].append(ev)
            followups = len(record["evals"]) - 1
            score = int(ev.get("score", 3))

            # 追问规则写在代码里，而不是交给模型自由发挥：保证每场面试节奏一致、可复现
            should_follow = (ev.get("answer_type") == "normal" and 2 <= score <= 4
                             and followups < self.max_followups and ev.get("followup_question"))
            if should_follow:
                record["dialog"].append(("面试官", ev["followup_question"]))
                return self._say(ev["followup_question"])

            self.difficulty = max(1, min(3, self.difficulty + (1 if score >= 4 else -1 if score <= 2 else 0)))
            prefix = "没关系，这题先跳过。\n" if ev.get("answer_type") == "dont_know" else "好，下一题。\n"
            return self._ask_new_question(prefix)

        if self.stage == "reverse":
            self.stage = "done"
            text, _, _ = chat([{"role": "system", "content": f"你是{self.track_name}岗位面试官，简短真诚地回答候选人的反问，两三句话。"},
                               {"role": "user", "content": answer}])
            return self._say(text + "\n\n今天的面试就到这里，复盘报告正在生成。")
        return "面试已结束。"

    def _assess(self, records_text):
        """结构化多维复盘（借鉴 Prepwise）：5 维度打分 + 优势 + 待改进。失败时降级，不中断。"""
        prompt = REPORT_PROMPT.format(track=self.track_name, records=records_text)
        try:
            a = chat_json([{"role": "user", "content": prompt}])
        except Exception as exc:
            print(f"[report fallback] {exc}")
            a = {"final_assessment": "复盘生成失败，请直接看下方逐题分析。", "categories": [],
                 "strengths": [], "areas_for_improvement": [], "knowledge_gaps": []}
        self.assessment = a
        return a

    def report(self):
        """生成复盘报告：分数由代码统计（稳定），文字点评由模型写（灵活）。"""
        lines = []
        for i, r in enumerate(self.records, 1):
            final = r["evals"][-1] if r["evals"] else {}
            hit = "、".join(final.get("hit_points") or []) or "无"
            miss = "、".join(final.get("missed_points") or []) or "无"
            lines.append(f"### 第{i}题 [{r['question']['topic']}] {r['question']['question']}\n"
                         f"- 得分 {final.get('score', '-')}/5，追问 {max(len(r['evals']) - 1, 0)} 次\n"
                         f"- 答到：{hit}\n- 遗漏：{miss}\n"
                         + "\n".join(f"  - {who}：{t}" for who, t in r["dialog"]))

        scores = [int(r["evals"][-1]["score"]) for r in self.records if r["evals"]]
        avg = sum(scores) / max(len(scores), 1)
        assess = self._assess("\n\n".join(lines))
        cats = assess.get("categories") or []
        cat_scores = [int(c.get("score", 0)) for c in cats]
        overall = round(sum(cat_scores) / len(cat_scores)) if cat_scores else 0

        parts = [f"# 面试复盘：{self.track_name}\n",
                 f"**综合评分 {overall}/100** · 逐题平均 {avg:.1f}/5 · 共 {len(scores)} 题\n"]

        if cats:
            rows = "\n".join(f"| {c.get('name', '')} | {int(c.get('score', 0))}/100 | {c.get('comment', '')} |"
                             for c in cats)
            parts.append(f"## 多维评分\n\n| 维度 | 得分 | 点评 |\n|---|---|---|\n{rows}\n")

        if assess.get("final_assessment"):
            parts.append(f"## 总体评价\n\n{assess['final_assessment']}\n")

        strengths = assess.get("strengths") or []
        if strengths:
            parts.append("## 优势\n\n" + "\n".join(f"- {s}" for s in strengths) + "\n")

        improvements = assess.get("areas_for_improvement") or []
        if improvements:
            parts.append("## 待改进\n\n" + "\n".join(f"- {s}" for s in improvements) + "\n")

        parts.append("## 逐题分析\n\n" + "\n\n".join(lines) + "\n")

        gaps = assess.get("knowledge_gaps") or []
        if gaps:
            parts.append("## 最需要补的知识点\n\n" +
                         "\n".join(f"- **{g.get('topic', '')}**：{g.get('advice', '')}" for g in gaps) + "\n")

        return "\n".join(parts)

    def save(self, report_md):
        config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        data = {"track": self.track_name, "transcript": self.transcript,
                "assessment": getattr(self, "assessment", None),
                "records": [{"question": r["question"], "dialog": r["dialog"], "evals": r["evals"]} for r in self.records]}
        (config.OUTPUT_DIR / f"session_{stamp}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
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
    s = InterviewSession(args.track)
    print("面试官：" + s.start())
    while s.stage != "done":
        answer = input("\n你：").strip()
        if answer:
            print("\n面试官：" + s.reply(answer))
    report = s.report()
    print("\n" + report)
    print(f"\n已保存到 output/，编号 {s.save(report)}")


if __name__ == "__main__":
    main()
