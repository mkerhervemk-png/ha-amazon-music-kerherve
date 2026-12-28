"""Test the launch gates and the app's non-privileged manifest offline."""
import importlib.util
import pathlib
import unittest

root = pathlib.Path(__file__).resolve().parents[1]
src = root / "adria_amazon_music_connect" / "preflight.py"
spec = importlib.util.spec_from_file_location("preflight", src)
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)


class ProtectedPreflightTests(unittest.TestCase):
    def test_resource_guard(self):
        base = dict(load=1.5, cpus=4, available_kib=3*1024**2, free_bytes=5*1024**3)
        self.assertTrue(preflight.resource_guard(**base))
        for override in (dict(load=3.0), dict(cpus=0), dict(available_kib=1024),
                         dict(free_bytes=1000), dict(load=-1), dict(load=float("nan"))):
            with self.subTest(override=override):
                self.assertFalse(preflight.resource_guard(**dict(base, **override)))

    def test_sandbox_requires_layers(self):
        good = "Namespace Sandbox Yes\nSeccomp-BPF Sandbox Yes\nYou are adequately sandboxed."
        self.assertTrue(preflight.sandbox_flags(good))
        self.assertTrue(preflight.sandbox_flags(good.replace("Namespace", "SUID")))
        self.assertFalse(preflight.sandbox_flags(good.replace("Namespace Sandbox Yes", "Namespace Sandbox No")))
        self.assertFalse(preflight.sandbox_flags(good.replace("Seccomp-BPF Sandbox Yes", "Seccomp-BPF Sandbox No")))
        self.assertFalse(preflight.sandbox_flags(good.replace("adequately", "not adequately")))

    def test_only_real_ingress_peer(self):
        self.assertTrue(preflight.trusted_ingress("172.30.32.2"))
        self.assertFalse(preflight.trusted_ingress("127.0.0.1"))
        self.assertFalse(preflight.trusted_ingress("192.168.1.1"))
        self.assertFalse(preflight.trusted_ingress(None))

    def test_manifest_has_no_escalation_or_host_port(self):
        text = (src.parent / "config.yaml").read_text()
        for line in ("boot: manual", "apparmor: true", "full_access: false", "docker_api: false",
                     "host_network: false", "hassio_api: false", "homeassistant_api: false",
                     "panel_admin: true", "map: []"):
            self.assertIn(line, text)
        for key in ("privileged:", "ports:", "host_pid:", "host_ipc:", "devices:"):
            self.assertNotIn(key, text)
        docker = (src.parent / "Dockerfile").read_text()
        self.assertIn("USER 10001:10001", docker)
        self.assertNotIn("--no-sandbox", docker)


class FirefoxPreflightTests(unittest.TestCase):
    def test_requires_default_effective_sandbox(self):
        spec = importlib.util.spec_from_file_location("firefox_preflight", src.parent / "firefox_preflight.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        good = ("Seccomp-BPF (System Call Filtering) true Content Process Sandboxing true "
                "Content Process Sandbox Level 6 Effective Content Process Sandbox Level 6")
        self.assertTrue(mod.sandbox_flags(good))
        self.assertFalse(mod.sandbox_flags(good.replace("Effective Content Process Sandbox Level 6", "Effective Content Process Sandbox Level 4")))
        self.assertFalse(mod.sandbox_flags(good.replace("Filtering) true", "Filtering) false")))
        self.assertFalse(mod.sandbox_flags(good.replace("Sandbox Level 6", "Sandbox Level 0")))
