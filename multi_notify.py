#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""multi-notify: 一个函数把消息同时推到多个渠道, 只用 Python 标准库。

渠道: Telegram / 邮件(SMTP) / Webhook(企业微信群机器人、Server酱、PushPlus、Bark、通用 JSON) / 外部命令。
配置是一个 JSON 文件(默认 ./notify.json, 或环境变量 MULTI_NOTIFY_CONFIG), 未启用的渠道自动跳过。
任何渠道失败都只记日志、不抛异常 —— 推送失败不应该把你的主任务拖死。

用法:
    from multi_notify import send
    send("日报", "**今日完成** 3 项", url="https://example.com")

    python3 multi_notify.py test "标题" "正文"
"""
import json, os, smtplib, ssl, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime
from email.header import Header
from email.mime.text import MIMEText

try:                       # 可选: 装了 tg-markdown 就把 Markdown 渲染成 Telegram HTML, 否则按纯文本发
    import tg_markdown
except ImportError:
    tg_markdown = None

CFG_PATH = os.environ.get("MULTI_NOTIFY_CONFIG", "notify.json")
LOG_PATH = os.environ.get("MULTI_NOTIFY_LOG", "")      # 为空则写 stderr
MAX_PARTS = 4              # 长消息在 Telegram 最多拆成几条
RETRY_WAIT = (5, 20)       # 网络错误的重试间隔(秒)
CHANNELS = ("telegram", "email", "webhook", "command")


def load(path=None):
    """读配置; 以 _ 开头的键视为注释。文件不存在时所有渠道都不启用。"""
    cfg = {k: {"enabled": False} for k in CHANNELS}
    path = path or CFG_PATH
    if os.path.exists(path):
        try:
            for k, v in json.load(open(path, encoding="utf-8")).items():
                if not k.startswith("_") and isinstance(v, dict):
                    cfg.setdefault(k, {}).update(v)
        except Exception as e:
            _log(f"配置解析失败 {path}: {e}")
    return cfg


def _log(msg):
    line = f"{datetime.now().isoformat(timespec='seconds')} multi-notify: {msg}\n"
    try:
        if LOG_PATH:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line)
        else:
            sys.stderr.write(line)
    except Exception:
        pass


def _is_network(e):
    """连接重置/超时/DNS/5xx 算网络错误, 值得重试; 4xx 是参数或权限问题, 重试也没用。"""
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500
    return isinstance(e, (urllib.error.URLError, ConnectionError, TimeoutError, OSError))


def _post(url, data=None, json_body=None, timeout=30):
    if json_body is not None:
        req = urllib.request.Request(url, data=json.dumps(json_body, ensure_ascii=False).encode(),
                                     headers={"Content-Type": "application/json"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(data or {}).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        try:
            return r.status, json.loads(raw or b"{}")
        except ValueError:
            return r.status, {}


def _split(text, limit):
    if tg_markdown:
        return tg_markdown.split_html_safe(text, limit)
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            parts.append(line[:limit]); line = line[limit:]
        if len(cur) + len(line) + 1 > limit and cur:
            parts.append(cur); cur = ""
        cur = f"{cur}\n{line}" if cur else line
    return parts + ([cur] if cur else [])


def _telegram(title, text, url, c):
    api = f"{c.get('api', 'https://api.telegram.org').rstrip('/')}/bot{c['token']}/sendMessage"
    body = f"**{title}**\n{text}" + (f"\n{url}" if url else "")
    parts = _split(body, 3800)
    if len(parts) > MAX_PARTS:
        parts = parts[:MAX_PARTS]; parts[-1] += "\n\n…(内容过长, 已截断)"
    ok_all = True
    for part in parts:                       # 重试放在每条内部: 第 3 条失败不会把前 2 条重发一遍
        ok = False
        for attempt in range(len(RETRY_WAIT) + 1):
            try:
                base = {"chat_id": c["chat_id"], "disable_web_page_preview": "true"}
                if tg_markdown:
                    try:
                        _, r = _post(api, {**base, "text": tg_markdown.to_html(part), "parse_mode": "HTML"})
                    except urllib.error.HTTPError as e:
                        if e.code != 400:
                            raise
                        _log("telegram 拒绝了 HTML(400), 改纯文本重发")
                        _, r = _post(api, {**base, "text": tg_markdown.to_plain(part)[:4000]})
                else:
                    _, r = _post(api, {**base, "text": part})
                ok = bool(r.get("ok")); break
            except Exception as e:
                if _is_network(e) and attempt < len(RETRY_WAIT):
                    _log(f"telegram 第 {attempt + 1} 次失败, {RETRY_WAIT[attempt]} 秒后重试: {str(e)[:100]}")
                    time.sleep(RETRY_WAIT[attempt]); continue
                _log(f"telegram 失败: {str(e)[:120]}"); break
        ok_all = ok_all and ok
    return ok_all


def _email(title, text, url, c):
    msg = MIMEText(text + (f"\n\n{url}" if url else ""), "plain", "utf-8")
    msg["Subject"] = Header(title, "utf-8"); msg["From"] = c["user"]; msg["To"] = ", ".join(c["to"])
    if c.get("ssl", True):
        s = smtplib.SMTP_SSL(c["smtp_host"], int(c.get("port", 465)), timeout=30, context=ssl.create_default_context())
    else:
        s = smtplib.SMTP(c["smtp_host"], int(c.get("port", 587)), timeout=30); s.starttls(context=ssl.create_default_context())
    try:
        s.login(c["user"], c["password"]); s.sendmail(c["user"], c["to"], msg.as_string())
    finally:
        s.quit()
    return True


def _webhook(title, text, url, c):
    fmt = c.get("format", "generic"); body = f"{title}\n{text}" + (f"\n{url}" if url else "")
    if fmt == "wecom":           # 企业微信群机器人
        st, _ = _post(c["url"], json_body={"msgtype": "text", "text": {"content": body[:2000]}})
    elif fmt == "serverchan":    # Server酱 https://sctapi.ftqq.com/<SendKey>.send
        st, _ = _post(c["url"], {"title": title[:32], "desp": text + (f"\n\n{url}" if url else "")})
    elif fmt == "pushplus":      # https://www.pushplus.plus/send
        st, _ = _post(c.get("url", "https://www.pushplus.plus/send"),
                      json_body={"token": c["token"], "title": title, "content": body, "template": "txt"})
    elif fmt == "bark":          # iOS Bark, 默认服务器 api.day.app, 可自建
        payload = {"title": title[:100], "body": text[:2000], "group": c.get("group", "multi-notify")}
        if url:
            payload["url"] = url     # 点通知直接跳转
        st, _ = _post(f"{(c.get('server') or 'https://api.day.app').rstrip('/')}/{c['key']}", json_body=payload)
    else:                        # 通用 JSON, 自己的服务接收
        st, _ = _post(c["url"], json_body={"title": title, "text": text, "url": url,
                                           "ts": datetime.now().astimezone().isoformat()})
    return st < 300


def _command(title, text, url, c):
    """调外部命令发送。cmd 是 argv 列表(不经 shell, 不怕正文里有引号), 支持 {title} {text} {url} {body} 占位符。"""
    body = f"{title}\n{text}" + (f"\n{url}" if url else "")
    argv = [str(t).replace("{title}", title).replace("{text}", text).replace("{url}", url or "").replace("{body}", body)
            for t in (c.get("cmd") or [])]
    if not argv:
        raise RuntimeError("command 渠道未配置 cmd")
    p = subprocess.run(argv, capture_output=True, text=True, timeout=int(c.get("timeout", 60)))
    if p.returncode != 0:
        raise RuntimeError(f"命令退出码 {p.returncode}: {(p.stderr or p.stdout)[:120]}")
    return True


SENDERS = {"telegram": _telegram, "email": _email, "webhook": _webhook, "command": _command}


def send(title, text, url=None, channels=None, config=None):
    """向所有已启用渠道发送, 返回 {渠道: True / False / 'skip'}; 永不抛异常。

    channels: 只发这几个渠道(列表), 默认全部已启用的
    config:   直接传配置 dict 或文件路径, 默认读 MULTI_NOTIFY_CONFIG / ./notify.json
    """
    cfg = config if isinstance(config, dict) else load(config)
    prefix = (cfg.get("_prefix") or "").strip()
    if prefix and not title.startswith(prefix):
        title = f"{prefix} · {title}"
    res = {}
    for name, fn in SENDERS.items():
        c = cfg.get(name) or {}
        if not c.get("enabled") or (channels and name not in channels):
            res[name] = "skip"; continue
        retry = name != "telegram"           # telegram 在每条消息内部自己重试
        for attempt in range(len(RETRY_WAIT) + 1):
            try:
                res[name] = bool(fn(title, text, url, c)); break
            except Exception as e:
                if retry and _is_network(e) and attempt < len(RETRY_WAIT):
                    _log(f"{name} 第 {attempt + 1} 次失败(网络), {RETRY_WAIT[attempt]} 秒后重试: {str(e)[:100]}")
                    time.sleep(RETRY_WAIT[attempt]); continue
                res[name] = False; _log(f"{name} 失败: {type(e).__name__}: {str(e)[:120]}"); break
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "test":
        print(send(a[1] if len(a) > 1 else "测试", a[2] if len(a) > 2 else "multi-notify 测试消息"))
    else:
        print(__doc__)
