"""Local-only tests for the standalone, non-flight S1 Wi-Fi receiver."""

import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from sensor_wifi_test import receiver


class ReceiverTests(unittest.TestCase):
    def test_authentication_ack_and_duplicate_suppression(self):
        original_log, original_token = receiver.LOG, receiver.TOKEN
        with tempfile.TemporaryDirectory() as folder:
            receiver.LOG = Path(folder) / "events_test.jsonl"
            receiver.TOKEN = "unit-test-token-123456789012345"
            server = receiver.Receiver(("127.0.0.1", 0))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            url = f"http://127.0.0.1:{server.server_address[1]}/sensor"
            try:
                def send(body, seq="1", token=receiver.TOKEN):
                    request = Request(url, method="POST", data=body.encode(), headers={
                        "X-Sensor-Token": token, "X-Boot-ID": "abc01234",
                        "X-Sequence": seq, "Content-Type": "text/plain",
                    })
                    return urlopen(request, timeout=3)

                with self.assertRaises(HTTPError) as error:
                    send("SENSOR=S1;EVENT=MOTION", token="wrong")
                self.assertEqual(error.exception.code, 403)
                with self.assertRaises(HTTPError) as error:
                    send("SENSOR=S2;EVENT=MOTION")
                self.assertEqual(error.exception.code, 400)
                for _ in range(2):
                    with send("SENSOR=S1;EVENT=MOTION") as response:
                        self.assertEqual(response.read(), b"ACK")
                with send("SENSOR=S1;EVENT=CLEAR", seq="2") as response:
                    self.assertEqual(response.status, 200)
                lines = [json.loads(line) for line in receiver.LOG.read_text().splitlines()]
                self.assertEqual([line["event"] for line in lines], ["MOTION", "CLEAR"])
                self.assertEqual(lines[0]["source"], "wifi_bench_test")
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=3)
                receiver.LOG, receiver.TOKEN = original_log, original_token

    def test_discovery_only_replies_for_matching_token(self):
        original_token = receiver.TOKEN
        receiver.TOKEN = "unit-test-token-123456789012345"
        server = receiver.Discovery(("127.0.0.1", 0))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                client.settimeout(0.25)
                target = ("127.0.0.1", server.server_address[1])
                client.sendto(b"S1_DISCOVER abc01234 wrong-token", target)
                with self.assertRaises(socket.timeout):
                    client.recvfrom(200)
                client.sendto(b"S1_DISCOVER abc01234 " + receiver.TOKEN.encode(), target)
                reply, address = client.recvfrom(200)
                self.assertEqual(address[0], "127.0.0.1")
                self.assertEqual(reply, b"S1_RECEIVER abc01234 " + receiver.TOKEN.encode())
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)
            receiver.TOKEN = original_token


if __name__ == "__main__":
    unittest.main()
