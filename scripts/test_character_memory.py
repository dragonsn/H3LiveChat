"""Run with the local web server up: python -m scripts.test_character_memory -v"""
import unittest

from playwright.sync_api import sync_playwright


URL = "http://127.0.0.1:8870"


class CharacterMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(channel="chrome")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(base_url=URL)
        self.addCleanup(self.context.close)
        self.sessions = set()
        self.addCleanup(self.close_sessions)
        # Avoid starting GPU idle generation while exercising the real session API.
        self.context.route("**/idle/next", lambda route: route.fulfill(status=204))
        self.default = self.context.request.get("/api/characters").json()[0]["id"]
        self.assertEqual(self.default, "einstein")
        self.page = self.context.new_page()
        self.page.goto("/")
        self.check_character(self.default)

    def close_sessions(self):
        for page in self.context.pages:
            page.close()
        for sid in self.sessions:
            self.context.request.delete(f"/api/sessions/{sid}")

    def check_character(self, expected):
        self.page.wait_for_function("window.h3?.session && h3.connection.status === 'online'")
        sid = self.page.evaluate("h3.session")
        self.sessions.add(sid)
        self.assertEqual(self.page.locator("#character").count(), 0)
        self.assertEqual(self.page.evaluate("h3.player.character"), expected)
        state = self.context.request.get(f"/api/sessions/{sid}?lite=0").json()
        self.assertEqual(state["character"], expected)

    def test_einstein_survives_reload_and_new_tab(self):
        self.page.reload()
        self.check_character("einstein")
        self.page.close()
        self.page = self.context.new_page()
        self.page.goto("/")
        self.check_character("einstein")

    def test_clear_local_storage_restores_default(self):
        self.page.evaluate("localStorage.clear()")
        self.page.reload()
        self.check_character(self.default)

    def test_obsolete_character_key_cannot_override_the_session(self):
        self.page.evaluate("""() => {
            localStorage.setItem('unrelated', 'keep');
            localStorage.setItem('h3-character', 'missing-id');
        }""")
        self.page.reload()
        self.check_character(self.default)
        self.assertEqual(self.page.evaluate("localStorage.getItem('unrelated')"), "keep")


if __name__ == "__main__":
    unittest.main()
