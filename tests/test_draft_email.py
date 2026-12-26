"""An email draft opens without an address too: the tool's description lets the model leave `to` out."""
import unittest
from unittest import mock

from jarvis_core import tools_skills


class DraftEmail(unittest.TestCase):
    def draft(self, **args):
        with mock.patch.object(tools_skills.sys, "platform", "win32"), mock.patch.object(tools_skills.os, "startfile", create=True) as opened:
            return tools_skills.draft_email(**args), opened.call_args.args[0]

    def test_without_an_address(self):
        done, link = self.draft(subject="Hello", body="Hi there")
        self.assertEqual((done["ok"], done["sent"], link), (True, False, "mailto:?subject=Hello&body=Hi%20there"))

    def test_with_an_address(self):
        self.assertTrue(self.draft(to="a@example.com", subject="x", body="y")[1].startswith("mailto:a%40example.com?"))


if __name__ == "__main__":
    unittest.main()
