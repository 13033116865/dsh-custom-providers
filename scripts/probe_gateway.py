#!/usr/bin/env python3
"""直连 OpenAI 兼容网关批量探测模型可用性（不走 DSH，用来区分配置问题与网关策略问题）。

示例：
  # 用环境变量里的 token + 自定义头 JSON 文件测 WorkBuddy 国内版
  export WB_CN_TOKEN=$(grep '^WORKBUDDY_CN_ACCESS_TOKEN=' ~/.dsh/.env | cut -d= -f2-)
  python3 probe_gateway.py --base-url https://www.workbuddy.cn/v2 \
    --token-env WB_CN_TOKEN --header-file ./wb-cn-headers.json \
    --model fast-model,hy4flash,glm-5.4 --repeat 1

  # 不带 system 文本与带大段 system 文本对比（验证 system 审查）
  python3 probe_gateway.py ... --system-file /tmp/real_system.txt --repeat 3

--header-file 是一个 JSON 对象文件，例如 WorkBuddy 必需的头：
  {"X-Conversation-ID":"...","X-Conversation-Request-ID":"...","X-Conversation-Message-ID":"...",
   "X-User-Id":"<账号UID>","X-Domain":"www.workbuddy.cn","User-Agent":"WorkBuddy/5.12.5 WorkBuddy/5.12.5"}
"""
import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request


def build_opener(use_proxy):
    if use_proxy:
        return urllib.request.build_opener()
    # 默认直连，忽略 shell 里可能存在的 HTTP_PROXY（避免把代理故障误判为网关故障）
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(opener, base_url, model, token, headers, system_text, prompt, max_tokens, timeout, extra):
    url = base_url.rstrip('/') + '/chat/completions'
    body = {
        'model': model,
        'messages': ([{'role': 'system', 'content': system_text}] if system_text else []) +
                    [{'role': 'user', 'content': prompt}],
        'stream': True,
        'max_tokens': max_tokens,
    }
    if extra:
        body.update(extra)
    h = {
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
        # 默认 UA 不能是 Python-urllib/...，否则部分网关前置的 Cloudflare 会直接回 403 HTML 页
        'User-Agent': 'curl/8.0',
    }
    h.update(headers)
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST', headers=h)
    t0 = time.time()
    try:
        with opener.open(req, timeout=timeout) as r:
            text_buf = ''
            for raw in r:
                line = raw.decode('utf-8', 'replace').strip()
                if not line.startswith('data:'):
                    continue
                payload = line[5:].strip()
                if payload == '[DONE]':
                    break
                try:
                    j = json.loads(payload)
                    for ch in j.get('choices', []):
                        text_buf += ch.get('delta', {}).get('content') or ''
                except Exception:
                    pass
                if len(text_buf) > 120:
                    break
            return f'200 OK ({time.time() - t0:.1f}s) sample={text_buf.strip()[:40]!r}'
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf-8', 'replace')
        code = msg = ''
        try:
            j = json.loads(raw)
            code = j.get('code', '')
            msg = str(j.get('msg') or j.get('message') or (j.get('error') or {}).get('message') or '')[:90]
        except Exception:
            if raw.lstrip().lower().startswith('<!doctype') or '<html' in raw[:200].lower():
                msg = '返回 HTML（多为 Cloudflare/WAF 拦截；检查 User-Agent 或换网络，非模型参数问题）'
            else:
                m = re.search(r'"code"\s*:\s*"?(\d+)', raw)
                code = m.group(1) if m else ''
                msg = raw[:90]
        return f'{e.code} code={code} {msg} ({time.time() - t0:.1f}s)'
    except Exception as e:
        return f'ERR {type(e).__name__}: {str(e)[:80]} ({time.time() - t0:.1f}s)'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base-url', required=True, help='如 https://www.workbuddy.cn/v2 或 http://127.0.0.1:1234/v1')
    ap.add_argument('--model', required=True, action='append', help='模型 id，可重复或用逗号分隔多个')
    ap.add_argument('--token-env', default='', help='从哪个环境变量读 token/key')
    ap.add_argument('--token-file', default='', help='从哪个文件读 token/key')
    ap.add_argument('--api-key', default='', help='直接给 token/key（不推荐，易留在 shell 历史）')
    ap.add_argument('--header-file', default='', help='额外请求头 JSON 文件（对象）')
    ap.add_argument('--system-file', default='', help='作为 system 消息发送的文件内容')
    ap.add_argument('--system-text', default='', help='直接给 system 文本')
    ap.add_argument('--prompt', default='Reply with exactly: OK')
    ap.add_argument('--max-tokens', type=int, default=16)
    ap.add_argument('--timeout', type=int, default=90)
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--extra-body', default='', help='额外请求体 JSON 字符串，如 {"reasoning_effort":"low"}')
    ap.add_argument('--use-proxy', action='store_true', help='允许走环境变量里的代理（默认直连）')
    args = ap.parse_args()

    token = args.api_key or (os.environ.get(args.token_env, '') if args.token_env else '')
    if not token and args.token_file:
        token = open(args.token_file).read().strip()
    if not token:
        raise SystemExit('请通过 --token-env / --token-file / --api-key 提供 token 或 API Key')

    headers = json.load(open(args.header_file, encoding='utf-8')) if args.header_file else {}
    sys_text = args.system_text or (open(args.system_file, encoding='utf-8').read() if args.system_file else '')
    extra = json.loads(args.extra_body) if args.extra_body else None
    opener = build_opener(args.use_proxy)

    models = []
    for m in args.model:
        models.extend(x.strip() for x in m.split(',') if x.strip())

    for model in models:
        results = [call(opener, args.base_url, model, token, headers, sys_text, args.prompt,
                        args.max_tokens, args.timeout, extra) for _ in range(args.repeat)]
        print(f'{model:28s} -> ' + (' | '.join(results) if args.repeat > 1 else results[0]), flush=True)


if __name__ == '__main__':
    main()
