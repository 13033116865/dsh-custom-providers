# DSH 自定义 provider 配置参考

## 1. Provider 完整模板（WorkBuddy 国内版示例）

放在 `cordis.patch.yml` 的这条 patch 项下（如果文件里已有 `- id: llm-pi-ai`，往它的 `providers` 里加，不要重复写两个 `- id: llm-pi-ai`）：

```yaml
- id: llm-pi-ai
  config:
    defaultMaxTokens: 65536
    providers:
      workbuddy-cn:
        displayName: WorkBuddy 旧版 (账号积分)
        apiKeyEnv: WORKBUDDY_CN_ACCESS_TOKEN
        api: openai-completions
        baseURL: https://www.workbuddy.cn/v2
        timeoutMs: 900000
        headers:
          X-Conversation-ID: 11111111-1111-4111-8111-111111111111
          X-Conversation-Request-ID: 22222222-2222-4222-8222-222222222222
          X-Conversation-Message-ID: 44444444-4444-4444-8444-444444444444
          acp-connection-id: 33333333-3333-4333-8333-333333333333
          X-Request-ID: 55555555-5555-4555-8555-555555555555
          X-Agent-Intent: craft
          X-Agent-Purpose: conversation
          x-codebuddy-request: "1"
          X-User-Id: <国内版账号 UID，取 JWT 的 sub>
          X-Domain: www.workbuddy.cn
          X-Product: SaaS
          X-IDE-Type: WorkBuddy
          X-IDE-Name: WorkBuddy
          X-IDE-Version: "5.12.5"
          X-Private-Data: "true"
          user-agent: WorkBuddy/5.12.5 WorkBuddy/5.12.5
        compat:
          supportsStore: false
          supportsDeveloperRole: false
          maxTokensField: max_tokens
          supportsUsageInStreaming: true
          supportsReasoningEffort: true
        models:
          - id: fast-model
            name: "快速 · x0.15"
            contextWindow: 300000
            maxTokens: 48000
            input: [ text, image ]
            reasoningEfforts:
              off:
              minimal: high
              low: high
              medium: high
              high: high
              xhigh: high
              max: high
```

## 2. `reasoningEfforts` 语义与映射规则

- 键只能是 DSH 的七个 ThinkingLevel：`off, minimal, low, medium, high, xhigh, max`。
- 值是发给网关 `reasoning_effort` 字段的字符串；**值留空（null/undefined）表示该档位不发送 `reasoning_effort` 参数**。
- 声明了某个档位，DSH 就允许会话使用该档位；不声明就报 `UNSUPPORTED_REASONING_EFFORT`。
- 全档位映射算法（按模型官方 `supportedEfforts` 取最近档；没有 `supportedEfforts` 就全部映射 `high`）：
  - 先把官方支持值放进列表；档位距离表：`minimal:1, low:2, medium:3, high:4, xhigh:5, max:6`。
  - 官方支持该档位 → 用该档位；不支持 → 找距离最近的官方档位（等距时取更高一档）；`off` 一律留空（不发送参数）。
  - 例外：LM Studio 本地服务收到 `reasoning_effort: "off"` 会 400，所以 LM Studio 的 `off` 要映射成 `low` 而不是留空。

## 3. `compat` 字段

| 字段 | 推荐值 | 说明 |
|---|---|---|
| `supportsStore` | `false` | 非 OpenAI 官方通常不支持 `store` 参数 |
| `supportsDeveloperRole` | `false` | 多数网关只接受 system/user/assistant/tool，不支持 developer 角色 |
| `maxTokensField` | `max_tokens` | 用 `max_tokens` 而不是 `max_completion_tokens` |
| `supportsUsageInStreaming` | `true` | 流式返回 usage |
| `supportsReasoningEffort` | `true` | 允许发送推理档位 |

## 4. DSH 的 `--patch` 语义与编辑 YAML 的坑

- `pnpm dsh --profile <p> --patch file.yml` 中，如果 file.yml 里有 `- id: llm-pi-ai` 且 `config.providers.<name>` 只写了部分字段，DSH 是**整体替换该 provider**（不深度合并 `models`），会报 `resolves no models` 或档位丢失。测试覆盖时要么只改顶层插件（如 `agent-default-model`），要么把完整 provider 块带上。
- 写 YAML 时含 `:` 或特殊字符的字符串用双引号包起来（如 `X-IDE-Version: "5.12.5"`）。
- 用脚本替换大段配置后必须立刻 `--dump-config` 验证，确认 YAML 能解析且没把相邻 patch 项（如 `agent-default-model`）吞掉。
- 本机 web profile 里另有 `system-prompt` 的 `includeHarnessIdentity: false`：能减少触发国内版 11128 的概率，但**不足以**防住用户工作区 AGENTS 文本触发 11128，根治靠 adapter 的 system→user 补丁。

## 5. 校验与重启命令

DSH 的 `pnpm` 不在默认 PATH 里，需要带它自带工具链的路径：

```bash
DSH_SRC="$HOME/Desktop/DeepSeek破甲/deepseek-harness-0.3.0"
export PATH="$DSH_SRC/.tools/bin:$DSH_SRC/.tools/node-v22.19.0/bin:$PATH"
export COREPACK_HOME="$DSH_SRC/.tools/corepack"
export DSH_HOME="$HOME/.dsh"
cd "$DSH_SRC"
pnpm dsh --profile web --dump-config > /tmp/dsh-web-config.txt
pnpm dsh --profile headless --dump-config > /tmp/dsh-headless-config.txt
```

重启 DSH web（`SIGTERM` 后它不一定自启，需用 `daemonize.py` 拉）：

```bash
/usr/bin/python3 - <<'EOF'
import os, signal, time, socket, subprocess
pid = int(open(os.path.expanduser('~/.dsh/web-daemon.pid')).read().strip())
try:
    os.kill(pid, signal.SIGTERM)
except Exception as e:
    print('kill:', e)
time.sleep(3)
s = socket.socket(); s.settimeout(1)
try:
    s.connect(('127.0.0.1', 3080)); print('3080 still open')
except Exception:
    subprocess.run(['/usr/bin/python3', os.path.expanduser('~/.dsh/daemonize.py')], check=True)
time.sleep(6)
EOF
tail -2 ~/.dsh/web-daemon.log   # 最后一行有新访问 token
```

注意：`~/.dsh/daemonize.py` 和 `start-dsh-web.sh` 里会 `unset` 代理环境变量，这正是 web 正常而带代理的 headless 测试容易卡本地端口的原因之一。

## 6. 从会话日志还原真实请求上下文

浏览器端失败时，最权威的排查材料是 DSH 自己的会话记录：

1. 找目录：`~/.dsh/sessions/<工作目录转义名>/<session-id>/session.v4.jsonl.zstd`，按 `mtime` 找最近更新的。
2. 解压：`/opt/homebrew/bin/zstd -d -c session.v4.jsonl.zstd > /tmp/s.jsonl`（没有该 zstd 路径时用 `which zstd` 找到的路径）。
3. 每行是 JSON 事件，关注：
   - `model/selection`：`provider` + `model`（用户当前选了什么）
   - `request/header`：`header.config`（含 `maxTokens`、`reasoningEffort`、`provider`、`model`）
   - `system/message`：该会话真实的 system 消息文本（用来复现内容审查）
   - `turn/end`：`reason.kind == "error"` 时 `reason.error.message` 就是原始报错（如 `400 {"code":11128,...}`、`429 {"code":6004,...}`）
