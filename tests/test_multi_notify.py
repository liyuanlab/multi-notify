import io, json, os, sys, unittest, urllib.error
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import multi_notify as mn

mn.RETRY_WAIT = (0, 0)


class Resp(io.BytesIO):
    def __init__(self, body=b'{"ok": true}', status=200):
        super().__init__(body); self.status = status
    def __enter__(self): return self
    def __exit__(self, *a): pass


def capture():
    sent = []
    def fake(req, timeout=30):
        sent.append((req.full_url, req.data)); return Resp()
    return sent, fake


class Send(unittest.TestCase):
    def test_disabled_channels_skip(self):
        self.assertEqual(mn.send("t", "x", config={}), {k: "skip" for k in mn.CHANNELS})

    def test_telegram_and_prefix(self):
        sent, fake = capture()
        cfg = {"_prefix": "我的系统", "telegram": {"enabled": True, "token": "T", "chat_id": "1"}}
        with mock.patch("urllib.request.urlopen", fake):
            r = mn.send("日报", "正文", config=cfg)
        self.assertTrue(r["telegram"]); self.assertIn("/botT/sendMessage", sent[0][0])
        self.assertIn("%E6%88%91%E7%9A%84%E7%B3%BB%E7%BB%9F", sent[0][1].decode())   # 我的系统

    def test_long_message_split_capped(self):
        sent, fake = capture()
        cfg = {"telegram": {"enabled": True, "token": "T", "chat_id": "1"}}
        with mock.patch("urllib.request.urlopen", fake):
            mn.send("t", "\n".join("行" * 100 for _ in range(400)), config=cfg)
        self.assertEqual(len(sent), mn.MAX_PARTS)

    def test_webhook_formats(self):
        for fmt, key in (("wecom", "msgtype"), ("pushplus", "token"), ("generic", "ts")):
            sent, fake = capture()
            cfg = {"webhook": {"enabled": True, "format": fmt, "url": "https://h/x", "token": "k"}}
            with mock.patch("urllib.request.urlopen", fake):
                self.assertTrue(mn.send("t", "x", config=cfg)["webhook"])
            self.assertIn(key, json.loads(sent[0][1]))

    def test_bark_url(self):
        sent, fake = capture()
        cfg = {"webhook": {"enabled": True, "format": "bark", "key": "K"}}
        with mock.patch("urllib.request.urlopen", fake):
            mn.send("t", "x", url="https://a", config=cfg)
        self.assertEqual(sent[0][0], "https://api.day.app/K"); self.assertEqual(json.loads(sent[0][1])["url"], "https://a")

    def test_network_retry_then_success(self):
        calls = []
        def flaky(req, timeout=30):
            calls.append(1)
            if len(calls) < 3: raise ConnectionResetError("reset")
            return Resp()
        cfg = {"webhook": {"enabled": True, "url": "https://h/x"}}
        with mock.patch("urllib.request.urlopen", flaky):
            self.assertTrue(mn.send("t", "x", config=cfg)["webhook"])
        self.assertEqual(len(calls), 3)

    def test_4xx_no_retry_no_raise(self):
        calls = []
        def bad(req, timeout=30):
            calls.append(1); raise urllib.error.HTTPError(req.full_url, 403, "no", {}, None)
        cfg = {"webhook": {"enabled": True, "url": "https://h/x"}}
        with mock.patch("urllib.request.urlopen", bad), mock.patch.object(mn, "_log"):
            self.assertFalse(mn.send("t", "x", config=cfg)["webhook"])
        self.assertEqual(len(calls), 1)

    def test_command(self):
        cfg = {"command": {"enabled": True, "cmd": [sys.executable, "-c", "import sys; assert sys.argv[1]=='t'", "{title}"]}}
        self.assertTrue(mn.send("t", "x", config=cfg)["command"])

    def test_channel_filter(self):
        cfg = {"command": {"enabled": True, "cmd": ["true"]}, "webhook": {"enabled": True, "url": "https://h"}}
        r = mn.send("t", "x", channels=["command"], config=cfg)
        self.assertEqual(r["webhook"], "skip"); self.assertTrue(r["command"])


if __name__ == "__main__":
    unittest.main()
