# multi-notify

一个函数把消息同时推到多个渠道：**Telegram / 邮件 / 企业微信群机器人 / Server酱 / PushPlus / Bark / 通用 Webhook / 任意命令**。
单文件、只用 Python 标准库。

Send one message to Telegram, email, WeCom, ServerChan, PushPlus, Bark, a generic webhook or any CLI. Stdlib only.

## 特点

- **失败不抛异常**：定时任务里推送失败只记日志，不会把主任务拖死。返回 `{渠道: True/False/"skip"}`，自己决定要不要告警。
- **只对网络错误重试**：连接重置、超时、DNS、5xx 等 5 秒、20 秒再试；4xx（参数错、key 失效）重试也没用，直接返回失败。
- **Telegram 长消息分条**：按行拆分（默认最多 4 条），每条单独重试，第 3 条失败不会把前 2 条重发一遍造成重复。
- **Markdown 渲染（可选）**：同目录放了 [tg-markdown](https://github.com/antares-liyuan/tg-markdown) 就把 `**粗体**`、标题、表格渲染成 Telegram 格式，被拒时自动退回纯文本；没有就按纯文本发。
- **命令渠道不经 shell**：`cmd` 是参数列表，正文里有引号、`$` 也不会被解释。

## 用法

```bash
cp notify.json.example notify.json   # 填 token，把要用的渠道 enabled 改成 true
python3 multi_notify.py test "标题" "测试正文"
```

```python
from multi_notify import send

send("日报", "**今日完成** 3 项", url="https://example.com")          # 所有已启用渠道
send("告警", "磁盘 92%", channels=["telegram"])                       # 只发某几个
send("日报", "...", config={"telegram": {"enabled": True, "token": "...", "chat_id": "..."}})
```

| 环境变量 | 作用 |
|---|---|
| `MULTI_NOTIFY_CONFIG` | 配置文件路径（默认 `./notify.json`） |
| `MULTI_NOTIFY_LOG` | 日志文件（默认写 stderr） |

配置里的 `_prefix` 会加到每条标题前面，多套系统共用一个接收号时一眼分清是谁发的。
`webhook.format` 可选 `wecom` / `serverchan` / `pushplus` / `bark` / `generic`。

> `notify.json` 里有 token 和密码，已在 `.gitignore` 中，请勿提交。

## 测试

```bash
python3 -m unittest discover -s tests     # 用 mock，不会真的发消息
```

## License

MIT
