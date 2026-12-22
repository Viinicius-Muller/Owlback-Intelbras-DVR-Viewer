"""Closing to the tray: the setting, how long Owlback runs, and the icon's window."""
import threading
import unittest
from unittest import mock

from owlback import browser_window, server, tray
from owlback.config import LANGUAGES, Settings
from test_server import ServerTestCase, SlowJob


class FakeTray:
    """Only whether it is shown."""

    def __init__(self):
        self.shown = False

    def show(self):
        self.shown = True

    def hide(self):
        self.shown = False


class LifetimeTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.app.close_after = 0            # no window, and none coming

    def test_off_by_default(self):
        self.assertFalse(Settings().close_to_tray)
        self.app.tray = FakeTray()
        self.app.update_tray()
        self.assertFalse(self.app.tray.shown)
        self.assertTrue(self.app.should_close())

    def test_stays_in_the_tray_while_chosen(self):
        self.app.tray = FakeTray()
        self.assertTrue(self.post('/api/settings', {'close_to_tray': True})['close_to_tray'])
        self.assertTrue(self.app.tray.shown)
        self.assertFalse(self.app.should_close())
        self.post('/api/settings', {'close_to_tray': False})
        self.assertFalse(self.app.tray.shown)
        self.assertTrue(self.app.should_close())

    def test_without_a_tray_the_setting_changes_nothing(self):
        self.post('/api/settings', {'close_to_tray': True})
        self.assertTrue(self.app.should_close())

    def test_quit_stops_the_job_and_closes_with_a_window_open(self):
        self.app.tray, self.app.settings.close_to_tray = FakeTray(), True
        self.app.window_opened()
        release = threading.Event()
        self.addCleanup(release.set)
        job = self.app.jobs[self.app.start_job(lambda: SlowJob(release))]
        self.app.quit()
        self.assertTrue(job.cancelled)
        self.assertFalse(self.app.should_close())   # until the job stops
        release.set()
        job.thread.join(10)
        self.assertTrue(self.app.should_close())


class ShowWindowTest(ServerTestCase):
    """The icon asked for the window while none is found."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(browser_window, 'bring_to_front', return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.opened = 0
        self.icon = server.make_tray(self.app, self.open_window)

    def open_window(self):
        self.app.window_opening()
        self.opened += 1

    def test_a_double_click_opens_one_window(self):
        self.icon.on_open()
        self.icon.on_open()
        self.assertEqual(self.opened, 1)

    def test_opens_again_right_after_closed(self):
        self.icon.on_open()
        self.app.window_opened()
        self.app.window_closed()
        self.icon.on_open()
        self.assertEqual(self.opened, 2)

    def test_tries_again_if_the_window_never_came(self):
        with mock.patch.object(server, 'OPENING_TIMEOUT', 0):
            self.icon.on_open()
        self.icon.on_open()
        self.assertEqual(self.opened, 2)


class MenuTest(unittest.TestCase):
    def test_in_every_language(self):
        for language in LANGUAGES:
            self.assertTrue(all(server.tray_labels(language)), language)


@mock.patch.object(tray, 'WINDOW_CLASS', 'OwlbackTrayTest')     # not an Owlback running on this PC
class TrayWindowTest(unittest.TestCase):
    def test_a_second_start_asks_the_first_for_its_window(self):
        opened = threading.Event()
        icon = tray.Tray(browser_window.ICON, lambda: ('', ''), opened.set, lambda: None)
        self.addCleanup(icon.hide)
        self.assertFalse(tray.ask_running_to_open())
        icon.show()
        self.assertTrue(tray.ask_running_to_open())
        self.assertTrue(opened.wait(5))
        icon.hide()
        self.assertFalse(tray.ask_running_to_open())

    def test_shown_again_after_hidden(self):
        opened = threading.Event()
        icon = tray.Tray(browser_window.ICON, lambda: ('', ''), opened.set, lambda: None)
        self.addCleanup(icon.hide)
        for _ in range(2):
            icon.show()
            icon.show()                         # nothing more: one icon
            self.assertTrue(tray.ask_running_to_open())
            self.assertTrue(opened.wait(5))
            opened.clear()
            icon.hide()
