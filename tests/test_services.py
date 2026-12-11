import http.client
import json
import socket
import unittest
from contextlib import closing
from functools import partial
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from gt7.local_voice import local_comment
from gt7.network import Receiver
from gt7.runtime import Runtime
from gt7.settings import DEFAULT
from gt7.storage import Archive
from tests.test_protocol import encrypted
from tests.test_runtime import wait_for


class ServicesTest(unittest.TestCase):
    def test_live_disconnect_starts_separate_archive_and_reaccepts_reset_counter(self):
        with TemporaryDirectory() as folder, closing(Archive(folder)) as db:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as console:
                console.bind(("127.0.0.1", 0))
                console.settimeout(4)
                receiver = partial(Receiver, recv_port=0, send_port=console.getsockname()[1])
                rt = Runtime(folder)
                with patch("gt7.runtime.Receiver", receiver):
                    try:
                        rt.start("live", {**DEFAULT, "host": "127.0.0.1"})
                        beat, address = console.recvfrom(10)
                        self.assertEqual(beat, b"C")
                        console.sendto(encrypted(seq=11), address)
                        wait_for(lambda: rt.state()[0].frame is not None)
                        console.sendto(encrypted(seq=13), address)
                        console.sendto(encrypted(seq=13), address)
                        wait_for(lambda: rt.state()[1].late == 1)
                        self.assertEqual(rt.state()[1].missing, 1)
                        wait_for(
                            lambda: len(db.sessions()) == 1 and db.sessions()[0]["closed"],
                            timeout=6,
                        )
                        self.assertEqual(db.sessions()[0]["reason"], "Потеря связи")
                        self.assertEqual(rt.state()[1].hz, 0)
                        console.sendto(encrypted(seq=0), address)
                        wait_for(lambda: len(db.sessions()) == 2)
                    finally:
                        rt.stop()
                older, newer = reversed(db.sessions())
                self.assertEqual([f.seq for f in db.frames(sid=older["id"])], [11, 13])
                self.assertEqual([f.seq for f in db.frames(sid=newer["id"])], [0])
                self.assertEqual(newer["mode"], "live")
                self.assertTrue(newer["closed"])

    def test_ollama_loopback_and_remote_model_refusal(self):
        def reply(body):
            response = MagicMock()
            response.status = 200
            response.read.return_value = json.dumps(body).encode()
            return response

        with patch.object(http.client, "HTTPConnection") as connect:
            endpoint = connect.return_value
            endpoint.getresponse.side_effect = [reply({"remote_host": "remote.example"})]
            with self.assertRaisesRegex(ValueError, "этом компьютере"):
                local_comment("example:local", "Отчёт")
            self.assertEqual(endpoint.request.call_count, 1)
            connect.assert_called_once_with("127.0.0.1", 11434, timeout=90)
            endpoint.getresponse.side_effect = [
                reply({"details": {"family": "local"}}),
                reply({"response": "Вывод по кругу"}),
            ]
            self.assertEqual(local_comment("example:local", "Отчёт"), "Вывод по кругу")
            method, path, data, _ = endpoint.request.call_args.args
            self.assertEqual((method, path), ("POST", "/api/generate"))
            self.assertIn("Отчёт", json.loads(data)["prompt"])
