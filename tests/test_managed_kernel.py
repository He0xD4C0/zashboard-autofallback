"""Check the compiled route policy in an isolated Mihomo process."""

import os
import re
import socket
import struct
import subprocess
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from panel import managed_rules, runtime


MIHOMO_TEST_BIN = os.environ.get("MIHOMO_TEST_BIN")


@contextmanager
def send_socks_udp(mixed_port, host, target_port):
    with socket.create_connection(("127.0.0.1", mixed_port), timeout=2) as control, \
            control.makefile("rb") as response, socket.socket(type=socket.SOCK_DGRAM) as client:
        control.sendall(b"\x05\x01\x00")
        if response.read(2) != b"\x05\x00":
            raise RuntimeError("SOCKS5 negotiation failed")
        control.sendall(b"\x05\x03\x00\x01\x7f\x00\x00\x01\x00\x00")
        if response.read(4) != b"\x05\x00\x00\x01":
            raise RuntimeError("SOCKS5 UDP association failed")
        relay_ip = socket.inet_ntoa(response.read(4))
        relay_port, = struct.unpack("!H", response.read(2))
        try:
            address = b"\x01" + socket.inet_aton(host)
        except OSError:
            name = host.encode("ascii")
            address = b"\x03" + bytes([len(name)]) + name
        message = host.encode("ascii")
        client.sendto(b"\x00\x00\x00" + address + struct.pack("!H", target_port) + message,
                      (relay_ip, relay_port))
        yield message


@unittest.skipUnless(MIHOMO_TEST_BIN, "set MIHOMO_TEST_BIN to run against real Mihomo")
class ManagedKernelTests(unittest.TestCase):
    def test_inline_rules_route_udp_without_leaking_proxy_matches_to_direct(self):
        allowed = ("mainland.example", "group.example", "127.0.0.1")
        denied = ("bilibili.tv", "www.gstatic.com", "override.example", "unlisted.example")
        official = {
            "private_domains": ["+.lan"],
            "private_ips": ["10.0.0.0/8"],
            "overseas_domains": ["+.bilibili.tv", "group.example"],
            "mainland_domains": [*allowed[:1], *denied[:-1]],
            # Loopback stands in for mainland IP space so the test stays local.
            "mainland_ips": ["127.0.0.0/8"],
        }
        config = managed_rules.compile_rules(
            official, [{"name": "Group", "target": "DIRECT", "domains": ["group.example"]}],
            ["DOMAIN,override.example,出口"],
        )
        config.update({
            "mode": "rule", "ipv6": False, "secret": "isolated-test",
            "hosts": dict.fromkeys([*allowed[:-1], *denied], "127.0.0.1"),
            "proxies": [{"name": "TCP only", "type": "http", "server": "127.0.0.1", "port": 9}],
            "proxy-groups": [{"name": "出口", "type": "select", "proxies": ["TCP only"]}],
        })
        with TemporaryDirectory() as temporary, socket.socket(type=socket.SOCK_DGRAM) as sink:
            root = Path(temporary)
            sink.bind(("127.0.0.1", 0))
            sink.settimeout(1)
            with socket.socket() as controller, socket.socket() as mixed:
                controller.bind(("127.0.0.1", 0))
                mixed.bind(("127.0.0.1", 0))
                api_port, mixed_port = controller.getsockname()[1], mixed.getsockname()[1]
            config.update({"external-controller": f"127.0.0.1:{api_port}", "mixed-port": mixed_port})
            path = root / "config.yaml"
            path.write_text(yaml.safe_dump(config, allow_unicode=True))
            log = root / "kernel.log"
            with log.open("w") as output:
                process = subprocess.Popen(runtime.kernel(MIHOMO_TEST_BIN, root, path), stdout=output, stderr=output)
                try:
                    runtime.wait_ready(process, f"http://127.0.0.1:{api_port}",
                                       expected_rules=config["rule-providers"], timeout=5, secret="isolated-test")
                    for host in allowed:
                        with self.subTest(host=host):
                            with send_socks_udp(mixed_port, host, sink.getsockname()[1]) as message:
                                self.assertEqual(sink.recv(100), message)
                    for host in denied:
                        with self.subTest(host=host):
                            with send_socks_udp(mixed_port, host, sink.getsockname()[1]):
                                with self.assertRaises(socket.timeout):
                                    sink.recv(100)
                    output_text = log.read_text()
                    for host in denied:
                        self.assertRegex(output_text, rf"{re.escape(host)}:[0-9]+ .* using REJECT")
                finally:
                    runtime.terminate(process)

    def test_reverses_official_mrs_format(self):
        with TemporaryDirectory() as temporary:
            plain, encoded = [Path(temporary) / name for name in ("plain.list", "rules.mrs")]
            for behavior, entry in (("domain", "+.example.org"), ("ipcidr", "192.0.2.0/24")):
                with self.subTest(behavior=behavior):
                    plain.write_text(entry + "\n")
                    subprocess.run([MIHOMO_TEST_BIN, "convert-ruleset", behavior, "text", plain, encoded],
                                   check=True, capture_output=True, timeout=5)
                    self.assertEqual(managed_rules.parse_source(encoded, behavior, "mrs", MIHOMO_TEST_BIN), [entry])
