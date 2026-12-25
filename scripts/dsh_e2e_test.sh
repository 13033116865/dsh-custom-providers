#!/usr/bin/env bash
# 在干净的进程环境里用 DSH headless 端到端测试一个 provider/model。
#
# 用法:
#   ./dsh_e2e_test.sh <provider> <model> [提示词]
# 环境变量（可选）:
#   DSH_SRC       DSH 源码根目录（默认 ~/Desktop/DeepSeek破甲/deepseek-harness-0.3.0）
#   DSH_HOME      默认 ~/.dsh
#   DSH_TIMEOUT   秒数上限（默认 120）
#   DSH_EFFORT    指定 reasoningEffort（如 low / off），不传则不指定
set -u
PROVIDER="${1:?用法: dsh_e2e_test.sh <provider> <model> [prompt]}"
MODEL="${2:?缺少 model 参数}"
PROMPT="${3:-Reply with exactly: OK}"

DSH_SRC="${DSH_SRC:-$HOME/Desktop/DeepSeek破甲/deepseek-harness-0.3.0}"
export DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
export PATH="$DSH_SRC/.tools/bin:$DSH_SRC/.tools/node-v22.19.0/bin:$PATH"
export COREPACK_HOME="$DSH_SRC/.tools/corepack"
# 关键：清掉代理环境变量。DSH 内建 EnvHttpProxyAgent 会读它们，导致访问 127.0.0.1 或网关被代理卡死。
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy NO_PROXY no_proxy

TMP_YML="$(mktemp /tmp/dsh-e2e-XXXX.yml)"
OUT="$(mktemp /tmp/dsh-e2e-out-XXXX.log)"
ERR="$(mktemp /tmp/dsh-e2e-err-XXXX.log)"

{
  echo "- id: agent-default-model"
  echo "  config:"
  echo "    provider: $PROVIDER"
  echo "    model: $MODEL"
  if [ -n "${DSH_EFFORT:-}" ]; then
    echo "    reasoningEffort: $DSH_EFFORT"
  fi
} > "$TMP_YML"

cd "$DSH_SRC" || exit 1

# 关键：输出写文件而不是管道 + 独立进程组超时强杀，避免子进程继承管道导致回收时永久卡住。
/usr/bin/python3 - "$TMP_YML" "$PROMPT" "$OUT" "$ERR" "${DSH_TIMEOUT:-120}" <<'PY'
import os, signal, subprocess, sys
yml, prompt, outp, errp, timeout = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
env = {k: v for k, v in os.environ.items()
       if k.lower() not in ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy')}
with open(outp, 'w') as o, open(errp, 'w') as e:
    p = subprocess.Popen(['pnpm', 'dsh', '--profile', 'headless', '--patch', yml, prompt],
                         stdout=o, stderr=e, env=env, start_new_session=True)
    try:
        rc = p.wait(timeout=timeout)
        print(f'EXIT_CODE={rc}')
    except subprocess.TimeoutExpired:
        os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        p.wait()
        print(f'TIMEOUT_KILLED after {timeout}s')
PY

echo "---- 模型输出（stdout 末尾）----"
tail -c 800 "$OUT"
echo
echo "---- DSH 报错行（如有）----"
grep "dsh:" "$ERR" | grep -v "warning" | tail -5 || true
rm -f "$TMP_YML" "$OUT" "$ERR"
