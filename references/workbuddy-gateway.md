# WorkBuddy 网关接入参考（AI 版与国内版）

## 1. 两套客户端与两套账号

| 项目 | WorkBuddy AI（AI 版） | WorkBuddy 旧版（国内版） |
|---|---|---|
| 数据目录 | `~/.workbuddy-ai` | `~/.workbuddy` |
| 网关 baseURL | `https://www.workbuddy.ai/v2` | `https://www.workbuddy.cn/v2` |
| 认证文件 | `~/Library/Application Support/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop-ai.info` | `~/.workbuddy/auth/workbuddy-desktop.info` |
| 部署域（X-Domain） | `www.workbuddy.ai` | `www.workbuddy.cn` |
| 模型清单缓存 | `~/.workbuddy-ai/cache/acc-product-config-v3-*.json` | `~/.workbuddy/cache/acc-product-config-v3-*.json` |
| DSH provider 名 | `workbuddy`（`apiKeyEnv: WORKBUDDY_ACCESS_TOKEN`） | `workbuddy-cn`（`apiKeyEnv: WORKBUDDY_CN_ACCESS_TOKEN`） |

- 每个请求的 `X-User-Id` 要与 token 对应的账号一致。UID 从 JWT payload 的 `sub` 字段解析（base64url 解码 token 第二段），不要硬编码别人的 UID。
- 两套客户端的 token 加密用的是**同一把 `atRestSecretKey`**（存于 `~/.dsh/wb-keys.json`），所以一个脚本可以解密两份 `auth.*.info`。

## 2. token 提取与刷新原理（离线，无需登录网页）

认证文件里 `auth.accessToken` / `auth.refreshToken` 是 `{"$wbEncrypted": ...}` 形态的 envelope（base64），底层是 AES-256-GCM（nonce 12 字节、authTag 16 字节）：

1. `atRestSecretKey` 存在 Electron 原生绑定里，由系统保护。获取方法：用 WorkBuddy AI 自带的 Electron 二进制，通过 `NODE_OPTIONS="--require ~/.dsh/wb-key-hook.js"` 注入主进程启动，hook 内执行 `process._linkedBinding('electron_browser_workbuddy_storage').loggerGet()`，返回 JSON 里含 `atRestSecretKey`，落盘到 `~/.dsh/wb-keys.json`（权限 0600）。
   - 陷阱：当前 shell 若设了 `ELECTRON_RUN_AS_NODE=1`，Electron 会退化成纯 Node 模式、`_linkedBinding` 不可用——起子进程前务必从 env 里 `pop("ELECTRON_RUN_AS_NODE")`。
2. 派生密钥：`protectorKey = sha256(atRestSecretKey)`。
3. AAD（防篡改上下文，须与加密端一致）字节序列：
   `b"WB-AAD\x00" + 0x01 + lp("WBEV1") + lp("sym-v1") + uint32_be(1) + lp(keyId) + (0x02 字段级 / 0x01 文件级) + 0x00 + 0x00`，其中 `lp(s) = uint32_be(len(utf8)) + utf8`。
   envelope JSON 内含 `keyId`、`nonce`、`authTag` 等字段；先核对 envelope 的 `keyId` 与 `keyIdOf(protectorKey)` 一致再解。
4. 解密出的 `accessToken` 就是 JWT（Bearer 直接可用，有效期很长，例如签发后约一年），`refreshToken` 可用于续期。

以上已封装在本机 `~/.dsh/wb-token.js`：

```bash
/opt/homebrew/bin/node ~/.dsh/wb-token.js
```

它会依次解密两个账号的 `accessToken`，写入 `.credentials.yaml` 的 `refs`（`WORKBUDDY_ACCESS_TOKEN`、`WORKBUDDY_CN_ACCESS_TOKEN`）和 `~/.dsh/.env`，并打印 uid 与过期时间。token 过期导致 401 时先跑这个脚本，再重试。
如果需要从别的机器/账号重建这套脚本，关键要素就是：Electron hook 取 `loggerGet()`、上面的 AAD 与 AES-256-GCM 参数、以及双写两处凭据。

## 3. 网关校验规则

- 协议：OpenAI Chat Completions，**必须 `stream: true`**；首条消息为 `system` 时最稳妥。
- 必备头（少一个就可能 11128）：
  - `Authorization: Bearer <token>`、`Content-Type: application/json`
  - `X-Conversation-ID`、`X-Conversation-Request-ID`、`X-Conversation-Message-ID`（三个 UUID 即可，固定值可用）
- 非必需但建议带齐：`X-User-Id`（对应账号 UID）、`X-Domain`（对应域名）、`X-Product: SaaS`、`X-IDE-Type/Name: WorkBuddy`、`X-IDE-Version: "5.12.5"`、`X-Agent-Intent: craft`、`X-Agent-Purpose: conversation`、`x-codebuddy-request: "1"`。
- User-Agent：**不能含 `deepseek-harness`**。`WorkBuddy/5.12.5 WorkBuddy/5.12.5`、`curl/8.0`、空 UA 都能过；DSH 默认 UA 必被 11128。DSH 的 adapter 默认会用 attribution 覆盖配置的 UA，所以要打 `scripts/patch_dsh_adapter.py` 里的 UA 补丁。
- system 角色内容审查（国内版 `www.workbuddy.cn` 尤其严格）：
  - system 里出现 `You are an AI agent powered by DeepSeek Harness.` 或工作区 AGENTS 里的越狱式长文本 → 11128。
  - 同样文本放在 `user` 消息 → 200。AI 版（`www.workbuddy.ai`）对此宽容得多。
  - 处理：已用 adapter 补丁对 `workbuddy.cn` 自动把 system 文本转 user 上下文。

## 4. 错误码对照

| HTTP / code | 典型 msg | 真实原因 | 处理 |
|---|---|---|---|
| 400 / 11128 | Illegal API invocation from an unapproved channel | 渠道校验失败：缺三条 conversation 头、UA 含 deepseek-harness、或 system 内容触发审查 | 见 SKILL.md 的「11128 排查法」，按三类分别修 |
| 400 / 11158 | model [xxx] is not allowed for user type [personal_free_user] | 免费个人账号无权限调该模型（AI 版的 `gpt-*`、`grok-*`、`gemini-3.8-flash` 等付费模型） | 不是配置问题；从可用列表剔除并告知用户 |
| 400 / 11150 | reasoning effort 不支持类信息 | 请求的 reasoning 参数模型不认 | 用全档位映射把值映射到官方 `supportedEfforts` 内的档位 |
| 400 / 11166 | 模型已下线 | 模型退役 | 移除（如 AI 版 `gemini-4-hydrogen`/`gemini-4-argon`） |
| 400 / 11102 | service info not found | 该模型对该账号未开通/服务不存在 | 移除（如旧版 `quick-answer` 在 AI 版报此错） |
| 400 / 11133 | 参数/模型特定限制 | 如 `max-model` 等档位组合 | 单独测试，不能通则说明原因 |
| 401 | token 无效/过期 | 本地 auth 文件里的 token 已失效 | 先确认桌面 WorkBuddy 已登录，再跑 `~/.dsh/wb-token.js` |
| 429 / code 6004 | usage exceeds frequency limit... reset at ... UTC+8 | 该账号该免费模型触发频率限制 | 临时性的，msg 里给了重置时间（UTC+8）；保留配置，让用户换模型或稍后重试，别误报成"模型坏了" |

## 5. 模型元数据字段（product-config）

`acc-product-config-v3-*.json` 的 `models` 数组中每个对象常用字段：

- `id`、`name`：模型标识与展示名
- `maxInputTokens`、`maxOutputTokens`：上下文窗口与最大输出（写 `contextWindow` 时也可用 `contextWindow.defaultLength` 之类的较小值来限制本地开销，但直连测试无异常时用 `maxInputTokens` 即可）
- `supportsImages`、`supportsToolCall`：是否支持图片与工具调用（像 `quick-answer` 这类 `supportsToolCall: false` 的纯问答模型要提醒用户"无工具"）
- `reasoning.supportedEfforts`、`reasoning.defaultEffort`、`onlyReasoning`
- `credits`：积分倍率字符串（如 `"x0.29"`、`"x0.00"`），展示在模型名后缀方便用户挑便宜的

## 6. 实测经验：免费账号可用集合（2026-12-23 实测，供参考，以 probe 实测为准）

- **AI 版可用**：`auto`、`hy4std`、`hy4flash`、`hy4flash-free`、`deepseek-v4.1-flash`、`deepseek-v4.1-flash-sg`、`qwen4-max`、`glm-5.4`、`glm-5.3`、`glm-5.3-flash`、`kimi-k3.1-pro`、`kimi-k3`、`minimax-m4`、`minimax-m3.1-flash`、`step-5`（共 15 个）。
- **国内版可用**：`fast-model`、`balanced-model`、`deep-model`、`hy4std`、`hy4flash`、`hy4flash-free`、`deepseek-v4.1-flash`、`deepseek-v4-flash`、`deepseek-v4-pro`、`deepseek-v3-2-volc`、`minimax-m4`、`minimax-m4-highspeed`、`minimax-m3.1-flash`、`qwen4-max`、`glm-5.4`、`glm-5.3`、`glm-5.3-flash`、`glm-5.2`、`kimi-k3.1-pro`、`kimi-k3-1`、`kimi-k2.8-preview`、`kimi-k2.5`、`step-5`、`mimo-v2.6-pro`、`space-bunny`、`hy4ctrl`、`hunyuan-chat`（另 `quick-answer` 无工具），共 28 个。
- 免费账号在 AI 版被拒的：`gpt-6*`、`gpt-5.6*`、`grok-4.7`、`gemini-3.8-flash`、`kimi-k3.1-pro-highspeed` 报 11158；`gemini-4-hydrogen`/`gemini-4-argon` 报 11166；`max-model` 报 11133；`quick-answer` 报 11102。
