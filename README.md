# AI 模拟面试官

一个面向求职者的模拟面试工具：它会出题、追问、根据你的表现调整难度，最后生成一份多维评分和复盘报告。纯 Python 实现，提供网页版和命令行版两种使用方式，不需要任何前端知识即可运行。

## 项目结构

```
├── app.py                 # 网页版入口（Gradio）
├── interviewer.py         # 工作流版面试官
├── agent_interviewer.py   # Agent 版面试官
├── eval/simulate.py       # 自动化对比实验脚本（可选）
├── llm.py                 # 大模型调用封装
├── config.py              # 配置加载
├── question_bank.json     # 题库
├── requirements.txt       # 依赖清单
├── .env.example           # 配置模板（复制成 .env 后填 Key）
└── image/                 # 页面截图
```

## 主要功能

- **完整面试流程**：自我介绍、逐题问答、追问、反问、复盘报告
- **自适应难度**：答得好升难度，答一半追问遗漏点，不会则降难度或跳过
- **5 维评分 + 复盘报告**：沟通表达、技术知识、问题解决、岗位匹配、自信清晰度
- **历史回看**：每场面试自动存档，可随时回看
- **双版本**：工作流版（代码控制流程）和 Agent 版（模型自主决策）

## 页面截图

模拟面试页，左侧选岗位和模式，右侧聊天区作答：

![模拟面试](image/interview-setup.png)

面试进行中，状态栏显示当前题号和难度，面试官出题、追问：

![面试进行中](image/interview-progress.png)

历史记录页，回看每一场面试的完整复盘报告：

![历史记录](image/interview-history.png)

## 快速开始

### 环境要求

- Python 3.10 或更高版本
- 一个可用的对话模型 API Key（默认使用 DeepSeek，也兼容其他 OpenAI 兼容接口）

### 1. 下载项目

方式一（需要已安装 Git）：

```bash
git clone <你的仓库地址>
cd ai-mock-interviewer
```

方式二：在仓库页面点击「Code → Download ZIP」，下载后解压，进入解压后的文件夹。

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置 API Key

本项目调用大模型需要 API Key，请先自己申请一个，再填入配置文件。

以默认的 DeepSeek 为例：

1. 打开 https://platform.deepseek.com 注册并登录
2. 在「API Keys」页面点击「创建 API Key」，复制生成的密钥（形如 `sk-xxxx`）
3. 回到项目目录，复制配置模板：

   ```bash
   cp .env.example .env
   ```

4. 用文本编辑器打开 `.env`，把你自己的 Key 填进去：

   ```
   LLM_BASE_URL=https://api.deepseek.com
   LLM_API_KEY=sk-你的密钥填在这里
   LLM_MODEL=deepseek-chat
   ```

配置说明：

- `LLM_API_KEY`：你申请的密钥，必填
- `LLM_BASE_URL`：模型服务的接口地址，默认是 DeepSeek
- `LLM_MODEL`：要使用的模型名称，默认是 `deepseek-chat`
- 想换成其他模型（OpenAI、Moonshot 等 OpenAI 兼容接口），改 `LLM_BASE_URL` 和 `LLM_MODEL` 两项即可，代码不用动
- `.env` 已被 `.gitignore` 忽略，不会被提交到 Git，可以放心填写

### 4. 运行

网页版（推荐）：

```bash
python app.py            # 本地访问 http://127.0.0.1:7860
python app.py --share    # 生成公网链接，可以发给别人一起用
```

命令行版（快速面一场）：

```bash
python interviewer.py --track java_backend      # 工作流版，Java 后端岗位
python interviewer.py --track ai_product        # 工作流版，AI 产品岗位
python agent_interviewer.py --track ai_product  # Agent 版
```

可选岗位：`java_backend`（Java 后端开发实习）、`ai_product`（AI 产品经理实习）。

## 自动化对比实验（可选）

项目内置了一个评测脚本，让大模型分别扮演「强 / 中 / 弱」三种候选人，和工作流版、Agent 版各面若干场，对比两个版本在评分区分度、稳定性、流程合规、成本上的表现：

```bash
python eval/simulate.py --track java_backend --runs 3
```

结果会写入 `output/simulate_report.md`。注意：这个脚本会大量调用模型、消耗 token，建议先用 `--runs 1` 试跑一轮。
