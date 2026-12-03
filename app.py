"""网页版（工作流版面试官），给同学试用。每个浏览器标签页是一场独立的面试。
运行：python app.py [--share]
- 「模拟面试」Tab：选择岗位开始面试，结束后展示多维评分面板 + 完整复盘报告
- 「历史记录」Tab：回看 output/ 里保存的每一场复盘报告
"""
import json
import sys
from pathlib import Path

import gradio as gr

import config
from interviewer import InterviewSession
from agent_interviewer import AgentInterview

TRACKS = {"Java 后端开发实习": "java_backend", "AI 产品经理实习": "ai_product"}
MODES = ["工作流版", "Agent 版"]

# 点击「开始面试」后，把页面平滑滚动到输入框并聚焦（必须原样返回入参交给后端）
SCROLL_JS = """(...args) => {
  setTimeout(() => {
    const el = document.getElementById('chat-input') || document.querySelector('textarea');
    if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.focus(); }
  }, 150);
  return args;
}"""

_SESSION_PATHS = {}

CSS = """
/* ===== 页面背景（动画渐变，不留白） ===== */
body {
  background: linear-gradient(-45deg, #dbeafe, #ede9fe, #fce7f3, #e0e7ff, #dbeafe);
  background-size: 400% 400%;
  animation: gradientShift 20s ease infinite;
}
@keyframes gradientShift {
  0%   { background-position: 0% 50%; }
  50%  { background-position: 100% 50%; }
  100% { background-position: 0% 50%; }
}
.gradio-container {
  background: transparent !important;
  width: 1180px !important;
  max-width: 100% !important;
  margin: 0 auto !important;
  position: relative;
  z-index: 1;
}

/* ===== 侧边浮动装饰（宽屏时坐在左右留白里） ===== */
@media (min-width: 1350px) {
  .orb {
    position: fixed;
    border-radius: 50%;
    filter: blur(60px);
    opacity: 0.55;
    z-index: 0;
    pointer-events: none;
  }
  .orb-1 { width: 200px; height: 200px; left: 3vw; top: 12%;  background: radial-gradient(circle, #a5b4fc, transparent 70%); animation: floatY 9s ease-in-out infinite; }
  .orb-2 { width: 180px; height: 180px; right: 2vw; top: 24%; background: radial-gradient(circle, #f0abfc, transparent 70%); animation: drift 11s ease-in-out infinite; }
  .orb-3 { width: 160px; height: 160px; left: 4vw; top: 62%;  background: radial-gradient(circle, #a5f3fc, transparent 70%); animation: drift 12s ease-in-out infinite; }
  .orb-4 { width: 200px; height: 200px; right: 3vw; top: 70%; background: radial-gradient(circle, #c7d2fe, transparent 70%); animation: floatY 10s ease-in-out infinite; }
  .orb-5 { width: 140px; height: 140px; left: 2vw; top: 42%;  background: radial-gradient(circle, #fbcfe8, transparent 70%); animation: floatY 8s ease-in-out 1.5s infinite; }
  .orb-6 { width: 150px; height: 150px; right: 4vw; top: 48%; background: radial-gradient(circle, #c4b5fd, transparent 70%); animation: drift 13s ease-in-out 2s infinite; }

  .deco-emoji {
    position: fixed;
    z-index: 0;
    pointer-events: none;
    font-size: 30px;
    opacity: 0.4;
    filter: grayscale(0.15);
  }
  .emoji-1  { left: 6vw;  top: 30%; animation: bob 6s ease-in-out infinite; }
  .emoji-2  { right: 5vw; top: 40%; animation: bob 7s ease-in-out infinite; }
  .emoji-3  { left: 5vw;  top: 80%; animation: bob 6.5s ease-in-out infinite; }
  .emoji-4  { right: 6vw; top: 62%; animation: bob 8s ease-in-out infinite; }
  .emoji-5  { left: 8vw;  top: 5%;  animation: bob 5.5s ease-in-out infinite; }
  .emoji-6  { right: 8vw; top: 7%;  animation: bob 7.5s ease-in-out infinite; }
  .emoji-7  { left: 4vw;  top: 52%; animation: bob 6.2s ease-in-out 1s infinite; }
  .emoji-8  { right: 3vw; top: 20%; animation: bob 7.2s ease-in-out 1.5s infinite; }
  .emoji-9  { left: 7vw;  top: 68%; animation: bob 5.8s ease-in-out 2s infinite; }
  .emoji-10 { right: 7vw; top: 85%; animation: bob 7.8s ease-in-out 0.5s infinite; }
}

@keyframes floatY {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-28px); }
}
@keyframes bob {
  0%, 100% { transform: translateY(0) rotate(-4deg); }
  50% { transform: translateY(-16px) rotate(4deg); }
}
@keyframes drift {
  0%, 100% { transform: translateX(0); }
  50% { transform: translateX(20px); }
}

/* ===== Hero 头图 ===== */
.hero {
  background: linear-gradient(120deg, #4338ca 0%, #7c3aed 55%, #c026d3 100%);
  border-radius: 20px;
  padding: 36px 40px;
  color: #fff;
  margin: 8px 0 20px;
  box-shadow: 0 24px 48px -20px rgba(79, 70, 229, 0.6);
  position: relative;
  overflow: hidden;
}
.hero::after {
  content: "";
  position: absolute;
  right: -60px; top: -60px;
  width: 240px; height: 240px;
  background: rgba(255,255,255,0.12);
  border-radius: 50%;
}
.hero h1 { color: #fff; font-size: 30px; margin: 0 0 10px; letter-spacing: -0.5px; font-weight: 800; }
.hero p { color: rgba(255,255,255,0.88); margin: 0 0 18px; font-size: 15px; max-width: 660px; line-height: 1.7; }
.chips { display: flex; gap: 10px; flex-wrap: wrap; }
.chip {
  background: rgba(255,255,255,0.16);
  border: 1px solid rgba(255,255,255,0.28);
  padding: 5px 13px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
}

/* ===== 卡片圆角 ===== */
.gradio-container .block { border-radius: 16px !important; }

/* ===== 主按钮渐变 ===== */
button.primary {
  background: linear-gradient(120deg, #6366f1, #8b5cf6) !important;
  border: none !important;
  border-radius: 12px !important;
  font-weight: 600 !important;
  transition: transform .12s ease, box-shadow .12s ease !important;
}
button.primary:hover {
  transform: translateY(-1px);
  box-shadow: 0 10px 22px -8px rgba(99, 102, 241, 0.75) !important;
}

/* ===== 所有按钮统一大小（含「刷新列表」） ===== */
.gradio-container button {
  border-radius: 12px !important;
  font-weight: 600 !important;
}

/* ===== 状态 chip ===== */
.status-chip {
  display: inline-block;
  padding: 9px 18px;
  border-radius: 999px;
  font-weight: 600;
  font-size: 14px;
  margin-top: 6px;
}
.status-idle   { background: #f1f5f9; color: #64748b; border: 1px solid #e2e8f0; }
.status-active { background: #eef2ff; color: #4338ca; border: 1px solid #e0e7ff; }
.status-done   { background: #ecfdf5; color: #047857; border: 1px solid #d1fae5; }

/* ===== 分数面板 ===== */
.score-panel {
  background: linear-gradient(120deg, #ffffff, #f5f4ff);
  border: 1px solid #e6e4fb;
  border-radius: 16px;
  padding: 22px 26px;
  margin: 10px 0 16px;
  display: flex;
  gap: 32px;
  align-items: center;
  flex-wrap: wrap;
  box-shadow: 0 10px 26px -18px rgba(99,102,241,0.4);
}
.score-head { display: flex; align-items: center; gap: 14px; min-width: 160px; }
.score-big {
  font-size: 56px; font-weight: 800; line-height: 1;
  background: linear-gradient(120deg, #6366f1, #a855f7);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.score-meta .score-label { font-weight: 700; color: #1e293b; font-size: 15px; }
.score-meta .score-sub  { color: #94a3b8; font-size: 12px; }
.score-bars { flex: 1; min-width: 280px; display: flex; flex-direction: column; gap: 10px; }
.bar-row { display: flex; align-items: center; gap: 12px; }
.bar-name { width: 88px; color: #475569; font-size: 13px; font-weight: 500; text-align: right; }
.bar { flex: 1; height: 9px; background: #e6e8f0; border-radius: 999px; overflow: hidden; }
.bar-fill { height: 100%; border-radius: 999px; }
.bar-val { width: 32px; color: #1e293b; font-weight: 700; font-size: 13px; text-align: right; }

/* ===== 报告排版 ===== */
.report-md h2 { border-left: 4px solid #6366f1; padding-left: 12px; margin-top: 26px; }
.report-md table { border-collapse: collapse; width: 100%; }
.report-md th, .report-md td { border: 1px solid #e2e8f0; padding: 8px 12px; text-align: left; }
.report-md th { background: #f1f5f9; font-weight: 600; }

/* ===== 聊天框（固定高度，避免空状态和点击后跳动） ===== */
.gradio-container .chatbot { border-radius: 16px !important; min-height: 460px !important; width: 100% !important; }

/* ===== 历史记录报告区（与聊天框等高） ===== */
.history-report {
  height: 460px;
  overflow-y: auto;
  background: #fff;
  border: 1px solid #e5e7fb;
  border-radius: 16px;
  padding: 20px 24px;
}

/* ===== 隐藏页脚的「使用 Gradio 搭建」署名 ===== */
a[href*="gradio.app"] { display: none !important; }
"""

HERO = """
<div class="hero">
  <h1>🤖 AI 模拟面试官</h1>
  <p>像真实面试一样口头作答，它会出题、追问、根据你的表现调整难度，最后给出多维复盘报告。</p>
  <div class="chips">
    <span class="chip">🤖 工作流 / Agent 双模式</span>
    <span class="chip">🎯 自适应难度</span>
    <span class="chip">📊 5 维度评分</span>
    <span class="chip">📁 历史回看</span>
  </div>
</div>
"""

DECO = """
<div aria-hidden="true">
  <span class="orb orb-1"></span>
  <span class="orb orb-2"></span>
  <span class="orb orb-3"></span>
  <span class="orb orb-4"></span>
  <span class="orb orb-5"></span>
  <span class="orb orb-6"></span>
  <span class="deco-emoji emoji-1">💬</span>
  <span class="deco-emoji emoji-2">🎯</span>
  <span class="deco-emoji emoji-3">📊</span>
  <span class="deco-emoji emoji-4">🧠</span>
  <span class="deco-emoji emoji-5">💼</span>
  <span class="deco-emoji emoji-6">🚀</span>
  <span class="deco-emoji emoji-7">🎤</span>
  <span class="deco-emoji emoji-8">📄</span>
  <span class="deco-emoji emoji-9">✨</span>
  <span class="deco-emoji emoji-10">⭐</span>
</div>
"""


def status_html(s):
    if s is None:
        return '<div class="status-chip status-idle">⏳ 尚未开始 — 选好岗位点击「开始面试」</div>'
    if getattr(s, "web_mode", "") == "Agent 版":
        if s.done:
            return '<div class="status-chip status-done">✅ 面试结束，报告已生成</div>'
        return f'<div class="status-chip status-active">🤖 Agent 版 · 已考 {len(s.asked)} 题</div>'
    st = s.stage
    if st == "intro":
        return '<div class="status-chip status-active">👋 自我介绍环节</div>'
    if st == "question":
        return (f'<div class="status-chip status-active">'
                f'🧩 第 {len(s.records)} 题 / 共 {s.n_questions} 题 · 难度 {s.difficulty}</div>')
    if st == "reverse":
        return '<div class="status-chip status-active">💬 反问环节</div>'
    return '<div class="status-chip status-done">✅ 面试结束，报告已生成</div>'


def score_panel(s):
    """用面试结束后的结构化 assessment 渲染成可视化评分条。"""
    a = getattr(s, "assessment", None)
    cats = (a or {}).get("categories") or []
    if not cats:
        return ""
    overall = round(sum(int(c.get("score", 0)) for c in cats) / len(cats))
    rows = ""
    for c in cats:
        name = c.get("name", "")
        sc = int(c.get("score", 0))
        color = "#34d399" if sc >= 75 else "#fbbf24" if sc >= 60 else "#f87171"
        rows += (f'<div class="bar-row"><span class="bar-name">{name}</span>'
                 f'<div class="bar"><div class="bar-fill" style="width:{sc}%;background:{color}"></div></div>'
                 f'<span class="bar-val">{sc}</span></div>')
    return (f'<div class="score-panel"><div class="score-head">'
            f'<div class="score-big">{overall}</div>'
            f'<div class="score-meta"><div class="score-label">综合评分</div>'
            f'<div class="score-sub">满分 100</div></div></div>'
            f'<div class="score-bars">{rows}</div></div>')


def start(mode, track_label):
    track_key = TRACKS[track_label]
    if mode == "Agent 版":
        s = AgentInterview(track_key)
        first = s.step("（候选人已进入面试间）")
    else:
        s = InterviewSession(track_key)
        first = s.start()
    s.web_mode = mode
    return s, [{"role": "assistant", "content": first}], "", "", status_html(s)


def respond(message, history, s):
    if s is None:
        return (s, history + [{"role": "assistant", "content": "请先点击「开始面试」"}],
                "", "", "", status_html(None))
    reply = s.step(message) if getattr(s, "web_mode", "") == "Agent 版" else s.reply(message)
    history = history + [{"role": "user", "content": message},
                         {"role": "assistant", "content": reply}]
    report, score = "", ""
    done = s.done if getattr(s, "web_mode", "") == "Agent 版" else (s.stage == "done")
    if done:
        report = s.report()
        s.save(report)
        score = score_panel(s)
    return s, history, "", report, score, status_html(s)


def refresh_history():
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _SESSION_PATHS.clear()
    labels = []
    for f in sorted(config.OUTPUT_DIR.glob("report_*.md"), reverse=True):
        stamp = f.stem.replace("report_", "")
        track = ""
        sj = f.with_name(f"session_{stamp}.json")
        if sj.exists():
            try:
                track = json.loads(sj.read_text(encoding="utf-8")).get("track", "")
            except Exception:
                pass
        if len(stamp) == 15 and stamp[8] == "_":
            pretty = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}"
        else:
            pretty = stamp
        if track:
            pretty += f" · {track}"
        _SESSION_PATHS[pretty] = str(f)
        labels.append(pretty)
    return gr.update(choices=labels, value=labels[0] if labels else None)


def load_report(label):
    p = _SESSION_PATHS.get(label)
    if p:
        return Path(p).read_text(encoding="utf-8")
    return "（还没有历史面试记录。先去「模拟面试」面一场，结束后会自动保存到这里。）"


theme = gr.themes.Soft(primary_hue="indigo", secondary_hue="violet", neutral_hue="slate")

with gr.Blocks(theme=theme, css=CSS, title="AI 模拟面试官") as demo:
    gr.HTML(HERO + DECO)

    with gr.Tab("🎙 模拟面试"):
        state = gr.State(None)
        with gr.Row():
            with gr.Column(scale=0, min_width=340):
                gr.Markdown("### ⚙️ 面试设置")
                mode = gr.Dropdown(MODES, value="工作流版", label="面试模式")
                track = gr.Dropdown(list(TRACKS), value="Java 后端开发实习", label="目标岗位")
                btn = gr.Button("🚀 开始面试", variant="primary")
                status = gr.HTML(status_html(None))
                gr.Markdown("### 💡 小贴士\n\n"
                            "- 口头作答，别打草稿\n"
                            "- 答不完整就如实说\n"
                            "- 结束后看下方复盘报告\n\n"
                            "**模式说明**：工作流版流程可控；Agent 版由模型自主决策，对话更自然，但更费 token、偶有失控。")

            with gr.Column(scale=1):
                chatbot = gr.Chatbot(type="messages", height=460)
                box = gr.Textbox(placeholder="输入你的回答，回车发送…", show_label=False, elem_id="chat-input")

        score_html = gr.HTML()
        report = gr.Markdown(elem_classes=["report-md"])

        btn.click(start, [mode, track], [state, chatbot, report, score_html, status], js=SCROLL_JS)
        box.submit(respond, [box, chatbot, state], [state, chatbot, box, report, score_html, status])

    with gr.Tab("📁 历史记录"):
        with gr.Row():
            with gr.Column(scale=0, min_width=340):
                gr.Markdown("### 📁 回看每场面试")
                hist = gr.Dropdown([], label="选择一场面试")
                refresh = gr.Button("🔄 刷新列表")
                gr.Markdown("### 💡 小贴士\n\n"
                            "- 点「刷新列表」加载最新记录\n"
                            "- 选中即可回看完整报告")
            with gr.Column(scale=1):
                hist_report = gr.Markdown("（还没有历史记录，先去「模拟面试」面一场）",
                                          elem_classes=["report-md", "history-report"])
        refresh.click(refresh_history, [], [hist])
        hist.change(load_report, [hist], [hist_report])

if __name__ == "__main__":
    demo.launch(share="--share" in sys.argv, show_api=False)
