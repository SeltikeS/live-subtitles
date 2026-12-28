import json
from pathlib import Path
import tempfile
import unittest
from urllib.request import build_opener, ProxyHandler
from urllib.error import HTTPError

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from ui.obs import ObsPanel
from obs.server import BrowserSource


class SourceTests(unittest.TestCase):
    def test_browser_stream(self):
        server = BrowserSource(0, "test-key")
        self.addCleanup(server.stop)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        client = build_opener(ProxyHandler({}))
        with client.open(server.url, timeout=3) as page:
            html = page.read()
            self.assertIn(b"EventSource", html)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
        with self.assertRaises(HTTPError) as error:
            client.open(server.url.replace("test-key", "unknown"), timeout=3)
        self.assertEqual(error.exception.code, 404)
        with client.open(server.url + "events", timeout=3) as response:
            def frame():
                line = response.readline()
                self.assertTrue(line.startswith(b"data: "))
                response.readline()
                data = json.loads(line[6:])
                self.assertIn(b'const pageVersion = "' + data["version"].encode() + b'";', html)
                return data["lines"]
            self.assertEqual(frame(), [])
            lines = [dict(label="Микрофон", text="<test>\nФраза")]
            server.publish(lines, 32, 75, "#ffffff")
            self.assertEqual(frame(), lines)
            server.publish([], 32, 75, "#ffffff")
            self.assertEqual(frame(), [])


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = QSettings(str(Path(tmp.name) / "obs.ini"), QSettings.IniFormat)
        self.panel = ObsPanel(self.settings, lambda: (32, 75, "#ffffff", 5))
        self.addCleanup(self.panel.shutdown)
        self.assertIsNone(self.panel.server)
        self.panel.server = BrowserSource(0, self.panel.key)

    def lines(self):
        return json.loads(self.panel.server.frame)["lines"]

    def send(self, stage, text, seq=1, key="mic"):
        self.panel.receive(key, seq, stage, text, "en", "ru")

    def test_console_revisions_and_filtering(self):
        self.panel.theme.setCurrentIndex(1)
        self.panel.fields["partial"].setChecked(True)
        self.send("partial", "перв")
        self.send("partial", "первая")
        self.send("final", "первая фраза")
        self.send("final", "вторая", 2)
        self.assertEqual(json.loads(self.panel.server.frame)["theme"], "console")
        self.assertEqual([x["text"] for x in self.lines()], ["вторая"])
        previous = self.lines()
        self.send("final", "вторая", 3)
        self.assertNotEqual(previous, self.lines())
        self.assertEqual(len(self.lines()), 1)
        self.send("partial", "новая", 4)
        self.assertEqual([x["text"] for x in self.lines()], ["новая"])
        self.panel.rows.expire("mic")
        self.assertFalse(self.lines())
        self.send("final", "ещё", 5)
        self.panel.fields["mic"].setChecked(False)
        self.assertFalse(self.lines())
        self.panel.fields["mic"].setChecked(True)
        self.assertFalse(self.lines())
        self.panel.shutdown()
        self.assertEqual(self.settings.value("obs/theme"), "console")

    def test_source_labels_default_off(self):
        self.send("final", "Привет")
        self.assertEqual(self.lines()[0]["label"], "")
        self.panel.fields["labels"].setChecked(True)
        self.assertEqual(self.lines()[0]["label"], "Микрофон")

    def test_filters_and_sequence(self):
        self.send("final", "Не показывать", key="system")
        self.send("partial", "Черновик")
        self.assertFalse(self.lines())
        self.send("final", "Мир")
        self.send("translation", "World")
        self.assertEqual(self.lines()[0]["text"], "Мир\nWorld")
        self.panel.mode.setCurrentIndex(2)
        self.assertEqual(self.lines()[0]["text"], "World")
        self.send("final", "Привет", 2)
        self.send("translation", "Old", 1)
        self.assertFalse(self.lines())
        self.send("translation", "Hi", 2)
        self.assertEqual(self.lines()[0]["text"], "Hi")
        self.panel.fields["mic"].setChecked(False)
        self.panel.fields["mic"].setChecked(True)
        self.assertFalse(self.lines())

    def test_dual_sources_and_expiry(self):
        self.panel.fields["system"].setChecked(True)
        self.panel.fields["partial"].setChecked(True)
        self.send("partial", "Раз")
        self.send("final", "Два", key="system")
        self.assertEqual(len(self.lines()), 2)
        self.panel.rows.expire("mic")
        self.assertEqual(self.lines()[0]["text"], "Два")
        self.panel.show_example()
        self.assertEqual(self.lines()[0]["label"], "Тест OBS")
        self.panel.clear()
        self.assertFalse(self.lines())

    def test_restore_same_url_until_manually_disabled(self):
        self.panel.port.setValue(self.panel.server.server_port)
        self.panel.stop()
        self.panel.switch()
        url = self.panel.url.text()
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        self.panel.shutdown()
        other = ObsPanel(self.settings, self.panel.style_values)
        self.addCleanup(other.shutdown)
        other.restore()
        self.assertEqual(other.url.text(), url)
        self.assertEqual(json.loads(other.server.frame)["lines"], [])
        other.switch()
        other.shutdown()
        third = ObsPanel(self.settings, self.panel.style_values)
        self.addCleanup(third.shutdown)
        third.restore()
        self.assertIsNone(third.server)
        third.switch()
        self.assertEqual(third.url.text(), url)
