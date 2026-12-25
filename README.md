# dsh-custom-providers

一个 WorkBuddy Skill：把**第三方 / 其它桌面应用的内置模型**接入 **DeepSeek Harness（DSH）**，并系统排查「模型配上了却不能正常对话」的各类问题。

本仓库根目录就是一个标准 Skill 目录（`SKILL.md` + `scripts/` + `references/`），可直接 clone 到 WorkBuddy 的 skills 目录中使用。

## 它解决什么

把外部模型接进 DSH 表面上是填 `baseURL` + API Key，但实战中真正让人卡住的往往是下面这些坑，本 Skill 把每一种都写成了可复用的流程、脚本或补丁：

- **多 profile 配置与凭据分离**：DSH 的 `web`（浏览器界面）与 `headless`（命令行）读取不同的配置文件和凭据库；凭据要双写 `.credentials.yaml` 的 `refs` 与 `~/.dsh/.env`。
- **WorkBuddy 两版网关（`workbuddy.ai` / `workbuddy.cn`）直连**：接入账号积分模型（计费走 WorkBuddy 自己的额度），含模型元数据提取、渠道请求头要求、错误码对照（11128 / 11150 / 11158 / 11166 / 11102 / 429 code 6004 等）。
- **11128「Illegal API invocation from an unapproved channel」的三类根因**：
  1. 缺 `X-Conversation-ID` 等三条会话头；
  2. DSH 的 attribution 强制覆盖 `User-Agent` 为 `deepseek-harness/...`（需要 adapter 补丁让配置值生效）；
  3. 网关对 `system` 角色消息做安全审查（某些 AGENTS/身份话术触发 11128，同样内容放 `user` 消息则通过）——用 adapter 补丁把发往 `workbuddy.cn` 的 system 文本转写为前置 user 上下文。
- **推理档位 `UNSUPPORTED_REASONING_EFFORT`**：切换模型时 DSH 会把会话残留的 `low`/`off` 档位带过去导致本地拒绝；提供全档位映射方案与脚本。
- **OpenCode Zen / NVIDIA / LM Studio 的可用性判断**：区分「DSH 配置问题」与「对方网关策略问题」（例如 OpenCode Zen 免费额度耗尽返回 `FreeUsageLimitError`，需 OpenCode Go 订阅/Key；LM Studio 本地模型与 DSH 数百个工具定义交互导致预填充超时）。

## 目录结构

```text
SKILL.md                            # Skill 主文件（流程、报错速查、11128 排查法）
scripts/
  probe_gateway.py                  # 直连网关批量测模型可用性（不走 DSH，区分配置 vs 网关策略）
  dsh_e2e_test.sh                   # 干净环境跑 DSH headless 单模型端到端测试（处理代理与超时强杀）
  patch_dsh_adapter.py              # 幂等给 DSH adapter 打 UA 覆盖 + workbuddy.cn system→user 补丁（含语法校验）
references/
  dsh-provider-guide.md             # provider YAML 模板、compat/reasoningEfforts 规则、重启校验命令、会话日志排查
  workbuddy-gateway.md              # WorkBuddy 两版 token 离线提取/解密原理、请求头、错误码、模型元数据字段
```

## 安装（本仓库根目录即 Skill 目录）

macOS 上 WorkBuddy AI 版的用户级 skills 目录为 `~/.workbuddy-ai/skills/`（部分旧版为 `~/.workbuddy/skills/`）：

```bash
mkdir -p ~/.workbuddy-ai/skills
git clone https://github.com/13033116865/dsh-custom-providers.git ~/.workbuddy-ai/skills/dsh-custom-providers
```

安装后**新开一个 WorkBuddy 对话**，说出类似需求即可触发：

- 「帮我把 XX 的模型接入 DeepSeek Harness」
- 「DSH 里 workbuddy 国内版的模型都报 11128，修一下」
- 「模型报 UNSUPPORTED_REASONING_EFFORT / MISSING_CREDENTIAL，看看怎么解决」

## 脚本速用

```bash
# 1. 直连网关测模型（token 从环境变量读，不写死）
export TOK=$(grep '^WORKBUDDY_CN_ACCESS_TOKEN=' ~/.dsh/.env | cut -d= -f2-)
python3 scripts/probe_gateway.py --base-url https://www.workbuddy.cn/v2 \
  --token-env TOK --header-file my-headers.json --model fast-model,glm-5.4 --repeat 2

# 2. DSH headless 端到端验证单个模型
./scripts/dsh_e2e_test.sh workbuddy-cn fast-model

# 3. DSH 升级后重新打 adapter 补丁（幂等，含 node --check 语法校验），然后重启 DSH web
python3 scripts/patch_dsh_adapter.py --check
python3 scripts/patch_dsh_adapter.py
```

## 注意事项与免责声明

- 脚本不内置任何 Token 或 API Key；请勿把含真实凭据的 `my-headers.json`、`.env`、`.credentials.yaml` 提交到仓库（仓库 `.gitignore` 已默认忽略常见凭据文件）。
- 仓库默认是私有（Private）的。若你想公开分享，请先确认内容符合你所用服务的使用条款，并检查历史中无个人身份信息。
- 本 Skill 用于个人学习与研究，使用者需自行承担相应账号与网络使用风险。
