"""自动化评测：让大模型扮演强 / 中 / 弱三种候选人，分别和工作流版、Agent 版面试官各面 K 场。

衡量四件事：
1. 评分区分度：强 > 中 > 弱 的平均分差距要明显，否则评分没有意义
2. 评分稳定性：同一类候选人多场之间的分数波动（标准差）
3. 流程合规：是否按要求考满 N 题、追问不超过上限、有没有正常结束
4. 成本：每场面试的 token 用量和模型调用次数

运行（项目根目录）：python eval/simulate.py --track java_backend --runs 3
结果：output/simulate_report.md
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
import llm  # noqa: E402
from agent_interviewer import AgentInterview  # noqa: E402
from interviewer import InterviewSession  # noqa: E402

PERSONAS = {
    "strong": "你是一名基础扎实的计算机专业学生，回答准确、有条理，会主动补充原理和例子。",
    "medium": "你是一名基础一般的学生，能答出一半左右的要点，有时说得含糊，偶尔有小错误。",
    "weak": "你是一名准备不足的学生，大部分问题只能说出一点皮毛，经常答错，有时直接说不会。",
}


CANDIDATE_USAGE = {"tokens": 0, "calls": 0}  # 模拟候选人的用量单独记，算面试官成本时扣掉


def candidate_reply(persona, history):
    """模拟候选人：看到面试官的话，按人设回答。回答控制在 150 字以内，接近真实口头作答。"""
    msgs = [{"role": "system", "content": PERSONAS[persona] + " 你在参加面试，用口语回答，150 字以内，不要说自己是 AI。"}]
    for role, text in history:
        msgs.append({"role": "user" if role == "interviewer" else "assistant", "content": text})
    text, _, usage = llm.chat(msgs, temperature=0.7)
    CANDIDATE_USAGE["tokens"] += usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)
    CANDIDATE_USAGE["calls"] += 1
    return text


def run_workflow(track, persona):
    before, cand_before = dict(llm.USAGE), dict(CANDIDATE_USAGE)
    s = InterviewSession(track)
    history = [("interviewer", s.start())]
    for _ in range(40):  # 安全上限
        if s.stage == "done":
            break
        answer = candidate_reply(persona, history)
        history += [("candidate", answer), ("interviewer", s.reply(answer))]
    scores = [int(r["evals"][-1]["score"]) for r in s.records if r["evals"]]
    followups = [len(r["evals"]) - 1 for r in s.records]
    cand_tokens = CANDIDATE_USAGE["tokens"] - cand_before["tokens"]
    cand_calls = CANDIDATE_USAGE["calls"] - cand_before["calls"]
    return {"scores": scores, "n_questions": len(scores), "max_followup": max(followups or [0]),
            "finished": s.stage == "done",
            "tokens": llm.USAGE["prompt_tokens"] + llm.USAGE["completion_tokens"] - before["prompt_tokens"] - before["completion_tokens"] - cand_tokens,
            "llm_calls": llm.USAGE["llm_calls"] - before["llm_calls"] - cand_calls}


def run_agent(track, persona):
    s = AgentInterview(track)
    history = [("interviewer", s.step("（候选人已进入面试间）"))]
    for _ in range(40):
        if s.done:
            break
        answer = candidate_reply(persona, history)
        history += [("candidate", answer), ("interviewer", s.step(answer))]
    scores = [int(v.get("score", 0)) for v in s.scores.values()]
    return {"scores": scores, "n_questions": len(s.asked), "max_followup": None, "finished": s.done,
            "tokens": s.usage["prompt_tokens"] + s.usage["completion_tokens"], "llm_calls": s.usage["llm_calls"]}


def summarize(results):
    """results: {persona: [run, ...]}"""
    rows = []
    for persona, runs in results.items():
        means = [statistics.mean(r["scores"]) for r in runs if r["scores"]]
        rows.append({
            "persona": persona,
            "avg": statistics.mean(means) if means else 0,
            "std": statistics.pstdev(means) if len(means) > 1 else 0,
            "full_rate": sum(r["n_questions"] == config.QUESTIONS_PER_INTERVIEW for r in runs) / len(runs),
            "finish_rate": sum(r["finished"] for r in runs) / len(runs),
            "tokens": statistics.mean(r["tokens"] for r in runs),
            "calls": statistics.mean(r["llm_calls"] for r in runs),
        })
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--track", default="java_backend")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--modes", nargs="+", default=["workflow", "agent"])
    args = parser.parse_args()

    lines = ["# 模拟面试评测", "", f"岗位 {args.track}，每种人设 {args.runs} 场，模型 {config.LLM_MODEL}", "",
             "| 版本 | 人设 | 平均分 | 场间标准差 | 考满题数比例 | 正常结束比例 | 每场 token | 每场调用次数 |",
             "|---|---|---|---|---|---|---|---|"]
    raw = {}
    for mode in args.modes:
        fn = run_workflow if mode == "workflow" else run_agent
        results = {}
        for persona in PERSONAS:
            results[persona] = []
            for i in range(args.runs):
                print(f"{mode} / {persona} / run {i + 1}")
                results[persona].append(fn(args.track, persona))
        raw[mode] = results
        for r in summarize(results):
            lines.append(f"| {mode} | {r['persona']} | {r['avg']:.2f} | {r['std']:.2f} | {r['full_rate']:.0%} | "
                         f"{r['finish_rate']:.0%} | {r['tokens']:.0f} | {r['calls']:.1f} |")
    lines += ["", "看表的方法：strong 和 weak 平均分差距越大，评分越有区分度；标准差越小越稳定；",
              "考满题数和正常结束比例反映流程是否可控；token 和调用次数直接决定成本。"]
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (config.OUTPUT_DIR / "simulate_report.md").write_text("\n".join(lines), encoding="utf-8")
    (config.OUTPUT_DIR / "simulate_raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
