"""Cross-checks the Android (Kotlin) sources against the Python server.

The Android project cannot be compiled on this machine, so these tests keep
the two sides of the protocol in sync: frame constants, command names, key
whitelist and action names must match exactly.
"""
import pathlib
import re
import unittest

from helpers import PROJECT_DIR, make_dispatcher  # noqa: F401  (sets sys.path)

from btremote import actions, protocol

ANDROID_SRC = PROJECT_DIR / "android-app" / "app" / "src" / "main" / "java" / "com" / "btremote" / "app"
PROTOCOL_KT = ANDROID_SRC / "Protocol.kt"
KEYCODES_KT = ANDROID_SRC / "KeyCodes.kt"


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def parse_protocol_kt():
    text = read(PROTOCOL_KT)
    strings = dict(re.findall(r'const\s+val\s+(T_[A-Z_]+)\s*=\s*"([^"]+)"', text))
    numbers = {
        name: int(value.replace("_", ""), 0)
        for name, value in re.findall(r"const\s+val\s+([A-Z_]+)\s*=\s*(0x[0-9A-Fa-f_]+|[0-9_]+)", text)
    }
    magic = re.search(r"val\s+MAGIC\s*=\s*byteArrayOf\(([^)]*)\)", text)
    magic_bytes = bytes(int(part.strip(), 16) for part in magic.group(1).split(",")) if magic else b""
    return text, strings, numbers, magic_bytes


def kotlin_sources():
    return sorted(ANDROID_SRC.rglob("*.kt"))


class ProtocolConstantsSyncTests(unittest.TestCase):
    def setUp(self):
        self.text, self.strings, self.numbers, self.magic = parse_protocol_kt()

    def test_frame_and_size_constants(self):
        self.assertEqual(self.magic, protocol.MAGIC)
        self.assertEqual(self.numbers["VERSION"], protocol.PROTOCOL_VERSION)
        self.assertEqual(self.numbers["FRAME_JSON"], protocol.FRAME_JSON[0])
        self.assertEqual(self.numbers["FRAME_IMAGE"], protocol.FRAME_IMAGE[0])
        self.assertEqual(self.numbers["MAX_JSON_SIZE"], protocol.MAX_JSON_SIZE)
        self.assertEqual(self.numbers["MAX_IMAGE_SIZE"], protocol.MAX_IMAGE_SIZE)
        self.assertEqual(self.numbers["MAX_IMAGE_META_SIZE"], protocol.MAX_IMAGE_META_SIZE)

    def test_field_limits_match(self):
        self.assertEqual(self.numbers["MAX_MOUSE_DELTA"], actions.MAX_MOUSE_DELTA)
        self.assertEqual(self.numbers["MAX_SCROLL_AMOUNT"], actions.MAX_SCROLL_AMOUNT)
        self.assertEqual(self.numbers["MAX_TEXT_LENGTH"], actions.MAX_TEXT_LENGTH)

    def test_client_command_names_match(self):
        names = [
            "T_HELLO", "T_PING", "T_BYE", "T_MOUSE_MOVE", "T_MOUSE_CLICK", "T_MOUSE_DOUBLE",
            "T_MOUSE_SCROLL", "T_TEXT", "T_KEY", "T_VOLUME", "T_MEDIA", "T_POWER_REQ", "T_POWER", "T_SCREEN",
        ]
        kotlin_values = {self.strings[name] for name in names}
        self.assertEqual(kotlin_values, set(protocol.CLIENT_COMMANDS))
        server_only = set(protocol.SERVER_MESSAGES) - set(protocol.CLIENT_COMMANDS)
        self.assertTrue(set(self.strings.values()) >= kotlin_values)
        self.assertEqual(kotlin_values - server_only, set(protocol.CLIENT_COMMANDS) - server_only)

    def test_server_message_names_match(self):
        names = ["T_AUTH_OK", "T_AUTH_DENIED", "T_AUTH_PENDING", "T_POWER_CHALLENGE", "T_RESULT", "T_ERROR", "T_PONG"]
        kotlin_values = {self.strings[name] for name in names}
        self.assertTrue(kotlin_values <= set(protocol.SERVER_MESSAGES))
        self.assertEqual(kotlin_values | {"SCREEN"}, set(protocol.SERVER_MESSAGES))

    def test_frame_type_bytes_are_used_in_code(self):
        self.assertIn("FRAME_JSON", self.text)
        self.assertIn("FRAME_IMAGE", self.text)
        self.assertRegex(self.text, r"out\[0\] = MAGIC\[0\]")
        self.assertRegex(self.text, r"out\[6\] = length\.toByte\(\)")


class KeyWhitelistSyncTests(unittest.TestCase):
    def setUp(self):
        self.text = read(KEYCODES_KT)

    def test_modifiers_match(self):
        match = re.search(r"val\s+MODIFIERS\s*=\s*setOf\(([^)]*)\)", self.text)
        self.assertIsNotNone(match)
        names = set(re.findall(r'"([A-Z]+)"', match.group(1)))
        self.assertEqual(names, set(actions.MODIFIERS))

    def test_named_keys_match(self):
        entries = re.findall(r'"([A-Z0-9]+)"\s+to\s+KeyEvent\.[A-Z_0-9]+', self.text)
        self.assertGreater(len(entries), 50)
        self.assertEqual(len(entries), len(set(entries)), "duplicate key name in KeyCodes.kt")
        self.assertEqual(set(entries), set(actions.NAMED_KEYS))


class ActionNamesSyncTests(unittest.TestCase):
    def test_every_action_name_appears_in_kotlin_sources(self):
        all_kotlin = "\n".join(read(path) for path in kotlin_sources())
        for name in protocol.BUTTONS + protocol.POWER_ACTIONS + protocol.VOLUME_ACTIONS + protocol.MEDIA_ACTIONS:
            self.assertIn('"%s"' % name, all_kotlin, "action %r missing from Android sources" % name)

    def test_kotlin_sources_are_under_expected_packages(self):
        for path in kotlin_sources():
            text = read(path)
            if path.parent.name == "ui":
                self.assertIn("package com.btremote.app.ui", text, str(path))
            else:
                self.assertIn("package com.btremote.app", text, str(path))

    def test_main_sources_use_no_network_urls(self):
        for path in kotlin_sources():
            text = read(path)
            self.assertNotIn("http://", text, str(path))
            self.assertNotIn("https://", text, str(path))


class KotlinBraceBalanceTests(unittest.TestCase):
    """Cheap syntax sanity check for Kotlin files that cannot be compiled here."""

    @staticmethod
    def strip_literals(source: str) -> str:
        out = []
        i = 0
        n = len(source)
        while i < n:
            ch = source[i]
            nxt = source[i + 1] if i + 1 < n else ""
            if ch == "/" and nxt == "/":
                while i < n and source[i] != "\n":
                    i += 1
                continue
            if ch == "/" and nxt == "*":
                i += 2
                while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                    i += 1
                i += 2
                continue
            if source.startswith('"""', i):
                i += 3
                while i < n and not source.startswith('"""', i):
                    i += 1
                i += 3
                continue
            if ch == '"':
                i += 1
                depth = 0
                while i < n:
                    c = source[i]
                    if c == "\\":
                        i += 2
                        continue
                    if c == "$" and i + 1 < n and source[i + 1] == "{":
                        depth += 1
                        i += 2
                        continue
                    if depth > 0 and c == "{":
                        depth += 1
                        i += 1
                        continue
                    if depth > 0 and c == "}":
                        depth -= 1
                        i += 1
                        continue
                    if c == '"' and depth == 0:
                        i += 1
                        break
                    i += 1
                out.append('""')
                continue
            if ch == "'":
                i += 1
                while i < n:
                    if source[i] == "\\":
                        i += 2
                        continue
                    if source[i] == "'":
                        i += 1
                        break
                    i += 1
                out.append("''")
                continue
            out.append(ch)
            i += 1
        return "".join(out)

    def test_braces_and_parentheses_balanced(self):
        for path in kotlin_sources():
            stripped = self.strip_literals(read(path))
            for opening, closing in (("{", "}"), ("(", ")"), ("[", "]")):
                self.assertEqual(
                    stripped.count(opening),
                    stripped.count(closing),
                    "%s: unbalanced %s%s (%d vs %d)" % (path.name, opening, closing, stripped.count(opening), stripped.count(closing)),
                )

    def test_brace_depth_never_negative(self):
        for path in kotlin_sources():
            stripped = self.strip_literals(read(path))
            depth = 0
            for ch in stripped:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    self.assertGreaterEqual(depth, 0, "%s: closing brace without opening" % path.name)
            self.assertEqual(depth, 0, "%s: unclosed brace" % path.name)


if __name__ == "__main__":
    unittest.main()
