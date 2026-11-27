# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from unittest import mock

from django.test import SimpleTestCase, override_settings

from store import smileweb


class RobotConfigTests(SimpleTestCase):
    @override_settings(SMILEONE_WEB_COOKIE='PHPSESSID=abc', SMILEONE_WEB_USER_AGENT='Bad\nAgent')
    def test_bad_header_value_is_a_robot_error_not_a_crash(self):
        with self.assertRaises(smileweb.SmileOneError if hasattr(smileweb, 'SmileOneError') else Exception) as ctx:
            smileweb.query_points()
        self.assertNotIsInstance(ctx.exception, ValueError)
        self.assertIn('настроен неверно', str(getattr(ctx.exception, 'message', ctx.exception)))
