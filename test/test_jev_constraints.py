import unittest

from backend.jev.parser import JevPrediction
from backend.request_parser import ParseContext


class JevBusinessConstraints(unittest.TestCase):
    def action(self, text, category, priority="normal"):
        context = ParseContext("102", "", (), {})
        return JevPrediction([(text, category, priority)]).parse_request(text, context).actions[0]

    def test_incomplete_request_and_private_information(self):
        self.assertEqual(self.action("麻烦帮我弄一下", "front_assistance").kind, "clarify")
        self.assertEqual(self.action("请告诉我另一位住客的名字", "front_assistance").outcome, "no_answer")

    def test_explicit_service_and_cancellation(self):
        self.assertEqual(self.action("麻烦前台回个电话", "human_support").category, "front_assistance")
        self.assertEqual(self.action("需要安保到场", "front_assistance").category, "security_help")
        self.assertEqual(self.action("不用再送水了", "bottled_water").kind, "cancel_ticket")

    def test_priority_with_current_or_absent_hazard(self):
        self.assertEqual(self.action("水管严重漏水", "repair").priority, "urgent")
        self.assertEqual(self.action("灯坏了，没有焦味", "repair").priority, "normal")

    def test_model_can_recognize_an_unlisted_service_expression(self):
        self.assertEqual(self.action("被套粘上了咖啡渍", "room_cleaning").category, "room_cleaning")
