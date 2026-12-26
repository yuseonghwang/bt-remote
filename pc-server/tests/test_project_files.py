"""Repository-level checks: branding rules, permissions, workflow and layout."""
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

from helpers import PC_SERVER_DIR, PROJECT_DIR, make_dispatcher  # noqa: F401  (sets sys.path)

ANDROID_DIR = PROJECT_DIR / "android-app"
APP_DIR = ANDROID_DIR / "app"
MAIN_SRC = APP_DIR / "src" / "main"
WORKFLOW = PROJECT_DIR / ".github" / "workflows" / "build.yml"
MANIFEST = MAIN_SRC / "AndroidManifest.xml"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"

TEXT_SUFFIXES = {
    ".py", ".kt", ".kts", ".xml", ".md", ".yml", ".yaml", ".txt", ".bat", ".spec",
    ".properties", ".pro", ".json", ".gitignore", ".csv",
}
SKIP_DIRS = {"__pycache__", ".git", "build", ".gradle", ".idea"}
# Tokens are written as escapes so this public file never spells them out.
FORBIDDEN_BRAND_TOKENS = [
    "\uc720\uc131", "\ud669\uc720\uc131", "\uc720\uc131\ub7a9",
    "\x79useong", "\x79useonglab", "\x79s-ai", "\x79sai",
]


def iter_text_files():
    for path in PROJECT_DIR.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in (".ico", ".png", ".jpg", ".jar", ".apk", ".exe", ".zip"):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name in (".gitignore", "gradlew", "gradlew.bat"):
            yield path


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


class BrandingTests(unittest.TestCase):
    def test_no_personal_name_or_brand_anywhere(self):
        offenders = []
        for path in iter_text_files():
            if path.name == "test_project_files.py":
                continue  # this file lists the forbidden tokens itself
            try:
                text = read(path).lower()
            except UnicodeDecodeError:
                continue
            for token in FORBIDDEN_BRAND_TOKENS:
                if token.lower() in text:
                    offenders.append("%s contains %r" % (path.relative_to(PROJECT_DIR), token))
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_neutral_package_and_app_name(self):
        gradle = read(APP_DIR / "build.gradle.kts")
        self.assertIn('namespace = "com.btremote.app"', gradle)
        self.assertIn('applicationId = "com.btremote.app"', gradle)
        strings = read(MAIN_SRC / "res" / "values" / "strings.xml")
        self.assertIn('<string name="app_name">블루리모트</string>', strings)
        self.assertIn("BT Remote", read(PC_SERVER_DIR / "btremote" / "__init__.py"))

    def test_no_external_urls_in_runtime_sources(self):
        files = list((PC_SERVER_DIR / "btremote").glob("*.py")) + list(
            (MAIN_SRC / "java").rglob("*.kt")
        )
        self.assertTrue(files)
        for path in files:
            text = read(path)
            self.assertNotRegex(text, r"https?://", "%s should not reference a URL" % path.name)

    def test_no_ads_or_network_permissions(self):
        manifest = read(MANIFEST)
        for forbidden in (
            "android.permission.INTERNET",
            "android.permission.ACCESS_NETWORK_STATE",
            "com.google.android.gms.permission.AD_ID",
            "com.android.vending.BILLING",
        ):
            self.assertNotIn(forbidden, manifest)
        for path in list((PC_SERVER_DIR / "btremote").glob("*.py")) + list((MAIN_SRC / "java").rglob("*.kt")):
            text = read(path)
            for banned in ("urllib", "requests.", "http.client", "HttpURLConnection", "OkHttp", "admob", "AdView"):
                self.assertNotIn(banned, text, "%s uses %s" % (path.name, banned))


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(MANIFEST).getroot()
        self.permissions = {}
        for node in self.root.findall("uses-permission"):
            name = node.attrib[ANDROID_NS + "name"]
            self.permissions[name] = node.attrib

    def test_runtime_and_legacy_bluetooth_permissions(self):
        for name in (
            "android.permission.BLUETOOTH_CONNECT",
            "android.permission.BLUETOOTH_SCAN",
            "android.permission.BLUETOOTH",
            "android.permission.BLUETOOTH_ADMIN",
            "android.permission.ACCESS_FINE_LOCATION",
            "android.permission.ACCESS_COARSE_LOCATION",
        ):
            self.assertIn(name, self.permissions)
        scan = self.permissions["android.permission.BLUETOOTH_SCAN"]
        self.assertEqual(scan.get(ANDROID_NS + "usesPermissionFlags"), "neverForLocation")
        for legacy in (
            "android.permission.BLUETOOTH",
            "android.permission.BLUETOOTH_ADMIN",
            "android.permission.ACCESS_FINE_LOCATION",
            "android.permission.ACCESS_COARSE_LOCATION",
        ):
            self.assertEqual(self.permissions[legacy].get(ANDROID_NS + "maxSdkVersion"), "30", legacy)
        # New runtime permissions must be available on Android 12+
        self.assertIsNone(self.permissions["android.permission.BLUETOOTH_CONNECT"].get(ANDROID_NS + "maxSdkVersion"))
        self.assertIsNone(self.permissions["android.permission.BLUETOOTH_SCAN"].get(ANDROID_NS + "maxSdkVersion"))

    def test_launcher_activity_is_exported_main(self):
        application = self.root.find("application")
        self.assertIsNotNone(application)
        activity = application.find("activity")
        self.assertEqual(activity.attrib[ANDROID_NS + "name"], ".MainActivity")
        self.assertEqual(activity.attrib[ANDROID_NS + "exported"], "true")
        actions = [n.attrib[ANDROID_NS + "name"] for n in activity.iter("action")]
        categories = [n.attrib[ANDROID_NS + "name"] for n in activity.iter("category")]
        self.assertIn("android.intent.action.MAIN", actions)
        self.assertIn("android.intent.category.LAUNCHER", categories)
        self.assertTrue((MAIN_SRC / "java" / "com" / "btremote" / "app" / "MainActivity.kt").exists())

    def test_manifest_references_resolve(self):
        theme_ref = self.root.find("application").attrib[ANDROID_NS + "theme"]
        self.assertEqual(theme_ref, "@style/Theme.BTRemote")
        themes = read(MAIN_SRC / "res" / "values" / "themes.xml")
        self.assertIn('name="Theme.BTRemote"', themes)
        res = MAIN_SRC / "res"
        for icon in ("ic_launcher.xml", "ic_launcher_round.xml"):
            self.assertTrue((res / "mipmap-anydpi-v26" / icon).exists())
        self.assertTrue((res / "drawable" / "ic_launcher_foreground.xml").exists())
        for name in ("strings.xml", "colors.xml", "themes.xml"):
            ET.parse(res / "values" / name)  # well-formed XML
        ET.parse(MANIFEST)
        ET.parse(res / "mipmap-anydpi-v26" / "ic_launcher.xml")
        ET.parse(res / "drawable" / "ic_launcher_foreground.xml")


class AndroidGradleTests(unittest.TestCase):
    def setUp(self):
        self.app_gradle = read(APP_DIR / "build.gradle.kts")
        self.root_gradle = read(ANDROID_DIR / "build.gradle.kts")
        self.settings = read(ANDROID_DIR / "settings.gradle.kts")

    def test_project_structure(self):
        for rel in (
            "settings.gradle.kts", "build.gradle.kts", "gradle.properties",
            "gradle/wrapper/gradle-wrapper.properties", "gradle/wrapper/gradle-wrapper.jar",
            "gradlew", "gradlew.bat", "app/build.gradle.kts",
            "app/proguard-rules.pro",
        ):
            self.assertTrue((ANDROID_DIR / rel).exists(), rel)
        self.assertIn('include(":app")', self.settings)
        self.assertIn("google()", self.settings)
        self.assertIn("mavenCentral()", self.settings)

    def test_plugins_and_kotlin_versions(self):
        self.assertIn('id("com.android.application") version "8.7.3"', self.root_gradle)
        self.assertIn('id("org.jetbrains.kotlin.android") version "2.0.21"', self.root_gradle)
        self.assertIn('id("org.jetbrains.kotlin.plugin.compose") version "2.0.21"', self.root_gradle)
        self.assertIn("gradle-8.11.1", read(ANDROID_DIR / "gradle" / "wrapper" / "gradle-wrapper.properties"))
        self.assertGreater((ANDROID_DIR / "gradle" / "wrapper" / "gradle-wrapper.jar").stat().st_size, 10000)

    def test_sdk_and_compose_setup(self):
        self.assertIn("compileSdk = 35", self.app_gradle)
        self.assertIn("minSdk = 26", self.app_gradle)
        self.assertIn("targetSdk = 35", self.app_gradle)
        self.assertIn("compose = true", self.app_gradle)
        self.assertIn("androidx.compose:compose-bom", self.app_gradle)
        self.assertIn("androidx.compose.material3:material3", self.app_gradle)
        self.assertIn("androidx.activity:activity-compose", self.app_gradle)
        self.assertIn("androidx.lifecycle:lifecycle-runtime-compose", self.app_gradle)
        self.assertIn('testImplementation("junit:junit:4.13.2")', self.app_gradle)

    def test_required_source_files_exist(self):
        base = MAIN_SRC / "java" / "com" / "btremote" / "app"
        for rel in (
            "MainActivity.kt", "Protocol.kt", "KeyCodes.kt", "BtConnectionManager.kt",
            "ui/Theme.kt", "ui/BtRemoteApp.kt", "ui/TouchpadScreen.kt", "ui/KeyboardScreen.kt",
            "ui/MediaPowerScreen.kt", "ui/ScreenViewScreen.kt",
        ):
            self.assertTrue((base / rel).exists(), rel)
        self.assertTrue((APP_DIR / "src" / "test" / "java" / "com" / "btremote" / "app" / "ProtocolTest.kt").exists())

    def test_ui_contains_required_controls(self):
        app = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "ui" / "BtRemoteApp.kt")
        for label in ("기기 선택", "재연결", "연결 끊기", "터치패드", "키보드", "미디어·전원", "화면"):
            self.assertIn(label, app)
        touch = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "ui" / "TouchpadScreen.kt")
        for label in ("왼쪽 클릭", "오른쪽 클릭", "더블클릭", "detectTapGestures", "detectDragGestures", "스크롤"):
            self.assertIn(label, touch)
        keyboard = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "ui" / "KeyboardScreen.kt")
        for label in ("ENTER", "BACKSPACE", "DELETE", "CTRL", "ALT", "TAB", "전송"):
            self.assertIn(label, keyboard)
        media = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "ui" / "MediaPowerScreen.kt")
        for label in ("sendVolume", '"mute"', "play_pause", '"prev"', '"next"', '"sleep"', '"restart"', '"shutdown"', "AlertDialog", "requestPower"):
            self.assertIn(label, media)
        screen = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "ui" / "ScreenViewScreen.kt")
        for label in ("스냅샷 새로고침", "1초 자동", "Switch", "zoom", "delay(1000L)"):
            self.assertIn(label, screen)

    def test_runtime_permission_request_in_ui(self):
        app = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "ui" / "BtRemoteApp.kt")
        for token in (
            "BLUETOOTH_CONNECT", "BLUETOOTH_SCAN", "ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION",
            "rememberLauncherForActivityResult", "RequestMultiplePermissions",
            "checkSelfPermission",
        ):
            self.assertIn(token, app)

    def test_manager_has_fallback_connection_and_discovery(self):
        manager = read(MAIN_SRC / "java" / "com" / "btremote" / "app" / "BtConnectionManager.kt")
        for token in (
            "createRfcommSocket", "createInsecureRfcommSocketToServiceRecord",
            "createRfcommSocketToServiceRecord", "ACTION_FOUND", "createBond",
            "AUTH_PENDING", "AUTH_OK", "AUTH_DENIED", "POWER_CHALLENGE", "powerConfirm",
        ):
            self.assertIn(token, manager)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = read(WORKFLOW)

    def test_triggers_and_jobs(self):
        self.assertIn("push:", self.text)
        self.assertIn("branches: [ main ]", self.text)
        self.assertIn("workflow_dispatch:", self.text)
        self.assertIn("ubuntu-latest", self.text)
        self.assertIn("windows-latest", self.text)
        self.assertIn("working-directory: android-app", self.text)
        self.assertIn("working-directory: pc-server", self.text)

    def test_android_build_steps_and_artifact(self):
        for token in (
            "actions/checkout@v4",
            "actions/setup-java@v4",
            "gradle/actions/setup-gradle@v4",
            "./gradlew --no-daemon testDebugUnitTest",
            "./gradlew --no-daemon assembleDebug",
            "actions/upload-artifact@v4",
            "path: android-app/app/build/outputs/apk/debug/app-debug.apk",
            "if-no-files-found: error",
        ):
            self.assertIn(token, self.text)

    def test_windows_build_steps_and_artifact(self):
        for token in (
            "actions/setup-python@v5",
            "python -m pip install -r requirements.txt pyinstaller",
            "python -m unittest discover -s tests -v",
            "python -m PyInstaller --noconfirm --clean bt_remote_server.spec",
            "path: pc-server/dist/BT-Remote-Server.exe",
        ):
            self.assertIn(token, self.text)

    def test_yaml_parses_when_pyyaml_available(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed; text checks above still ran")
        data = yaml.safe_load(self.text)
        self.assertIn("push", data[True] if True in data else data.get("on"))
        jobs = data["jobs"]
        self.assertEqual(set(jobs), {"android-apk", "windows-exe"})
        self.assertEqual(jobs["android-apk"]["runs-on"], "ubuntu-latest")
        self.assertEqual(jobs["windows-exe"]["runs-on"], "windows-latest")
        for name in ("android-apk", "windows-exe"):
            uses = [step.get("uses") for step in jobs[name]["steps"] if step.get("uses")]
            self.assertTrue(any(u.startswith("actions/upload-artifact") for u in uses), name)


class ServerPackagingTests(unittest.TestCase):
    def test_required_pc_files(self):
        for rel in (
            "requirements.txt", "bt_remote_server.spec", "build_exe.bat", "main.py",
            "assets/bt_remote.ico", "btremote/gui.py", "btremote/tray.py", "btremote/app.py",
        ):
            self.assertTrue((PC_SERVER_DIR / rel).exists(), rel)

    def test_requirements(self):
        req = read(PC_SERVER_DIR / "requirements.txt").lower()
        self.assertIn("mss", req)
        self.assertIn("pillow", req)
        self.assertIn("pystray", req)
        self.assertNotIn("pyauto", req)
        self.assertNotIn("requests", req)

    def test_spec_file(self):
        spec = read(PC_SERVER_DIR / "bt_remote_server.spec")
        self.assertIn("BT-Remote-Server", spec)
        self.assertIn("main.py", spec)
        self.assertIn("console=False", spec)
        self.assertIn("bt_remote.ico", spec)
        self.assertIn("pystray._win32", spec)

    def test_build_bat(self):
        bat = read(PC_SERVER_DIR / "build_exe.bat")
        for token in ("pip install -r requirements.txt pyinstaller", "unittest discover -s tests", "bt_remote_server.spec", "dist\\BT-Remote-Server.exe"):
            self.assertIn(token, bat)

    def test_icon_is_valid_ico(self):
        data = (PC_SERVER_DIR / "assets" / "bt_remote.ico").read_bytes()
        self.assertEqual(data[:4], b"\x00\x00\x01\x00")
        self.assertGreater(len(data), 1000)

    def test_promo_drafts_exist_and_are_honest(self):
        for name in ("티스토리_글_초안.md", "네이버_블로그_글_초안.md"):
            text = read(PROJECT_DIR / "promo" / name)
            self.assertIn("블루리모트", text)
            self.assertIn("스냅샷", text)
            self.assertIn("실시간", text)
            self.assertIn("블루투스", text)
            self.assertIn("광고", text)
        readme = read(PROJECT_DIR / "README.md")
        for token in ("블루리모트", "BT-Remote-Server.exe", "app-debug.apk", "스냅샷", "GitHub Actions", "RFCOMM"):
            self.assertIn(token, readme)

    def test_common_user_edits_not_required_in_docs(self):
        # README must explain that no INTERNET permission is used.
        readme = read(PROJECT_DIR / "README.md")
        self.assertIn("INTERNET", readme)


if __name__ == "__main__":
    unittest.main()
