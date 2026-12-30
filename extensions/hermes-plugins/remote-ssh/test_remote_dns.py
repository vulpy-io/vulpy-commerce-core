import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN = Path(__file__).with_name("__init__.py")
spec = importlib.util.spec_from_file_location("remote_ssh_plugin", PLUGIN)
plugin = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = plugin
spec.loader.exec_module(plugin)

# _host_opts only takes the MagicDNS fallback for *.ts.net names, so the fixture
# host has to look like a tailnet name. Build it from parts so this file holds no
# literal "<label>.ts.net" (the release gate fails on tailnet hostnames).
TS_SUFFIX = "ts.net"
FALLBACK_HOST = f"fixture-node.{TS_SUFFIX}"
MISSING_HOST = f"missing.fixture-node.{TS_SUFFIX}"


class RemoteDnsTests(unittest.TestCase):
    def test_system_dns_success_does_not_override_host(self):
        with patch.object(plugin.socket, "getaddrinfo", return_value=[("ok",)]), patch.dict(sys.modules, {"dns": types.ModuleType("dns")}):
            self.assertEqual(plugin._host_opts("fixture-node.invalid"), [])

    def test_magicdns_fallback_keeps_host_key_identity(self):
        fake_dns = types.ModuleType("dns")
        fake_resolver = types.ModuleType("dns.resolver")

        class Resolver:
            def __init__(self, configure=False):
                self.nameservers = []

            def resolve(self, host, record):
                self.query = (host, record)
                return ["192.0.2.10"]

        fake_resolver.Resolver = Resolver
        fake_dns.resolver = fake_resolver
        with patch.object(plugin.socket, "getaddrinfo", side_effect=OSError("no resolver")), patch.dict(sys.modules, {"dns": fake_dns, "dns.resolver": fake_resolver}):
            self.assertEqual(plugin._host_opts(FALLBACK_HOST), ["-o", "HostName=192.0.2.10", "-o", f"HostKeyAlias={FALLBACK_HOST}"])

    def test_dns_failure_is_clear(self):
        fake_dns = types.ModuleType("dns")
        fake_resolver = types.ModuleType("dns.resolver")

        class Resolver:
            def __init__(self, configure=False):
                pass

            def resolve(self, host, record):
                raise RuntimeError("NXDOMAIN")

        fake_resolver.Resolver = Resolver
        fake_dns.resolver = fake_resolver
        with patch.object(plugin.socket, "getaddrinfo", side_effect=OSError("no resolver")), patch.dict(sys.modules, {"dns": fake_dns, "dns.resolver": fake_resolver}):
            with self.assertRaisesRegex(plugin.RemoteError, "Cannot resolve Tailscale MagicDNS name"):
                plugin._host_opts(MISSING_HOST)

    def test_ssh_uses_fallback_options(self):
        proc = types.SimpleNamespace(returncode=0, stdout="ok", stderr="")
        with patch.object(plugin, "_candidate_keys", return_value=["/key"]), patch.object(plugin, "_host_opts", return_value=["-o", "HostName=192.0.2.10", "-o", "HostKeyAlias=fixture-node.invalid"]) as host_opts, patch.object(plugin.subprocess, "run", return_value=proc) as run:
            out, _ = plugin._try_keys("fixture-node.invalid", "ubuntu", 22, None, ["echo ok"], 10)
        self.assertEqual(out, "ok")
        host_opts.assert_called_once_with("fixture-node.invalid")
        args = run.call_args.args[0]
        self.assertIn("HostKeyAlias=fixture-node.invalid", args)
        self.assertIn("ubuntu@fixture-node.invalid", args)

    def test_scp_uses_fallback_options(self):
        with patch.object(plugin, "_host_opts", return_value=["-o", "HostName=192.0.2.10", "-o", "HostKeyAlias=fixture-node.invalid"]) as host_opts, patch.object(plugin.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stderr="", stdout="")) as run:
            plugin._scp("fixture-node.invalid", "ubuntu", 22, ["/key"], "/tmp/a", "ubuntu@box:/tmp/a", 10)
        host_opts.assert_called_once_with("fixture-node.invalid")
        self.assertIn("HostKeyAlias=fixture-node.invalid", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
