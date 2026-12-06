import json
import unittest

from core.task_planner import PlanError, TaskPlanner, parse_json, validate_plan
from tests.fakes import FakeService
from tools import load_all

load_all()


def plan_json(*steps):
    return json.dumps({"steps": list(steps)})


class PlannerTests(unittest.TestCase):
    def test_valid_plan(self):
        svc = FakeService([plan_json({"tool": "open_app", "args": {"name": "notepad"}})])
        plan = TaskPlanner(svc).make_plan("open notepad")
        self.assertEqual(plan.steps, [{"tool": "open_app", "args": {"name": "notepad"}}])
        self.assertTrue(svc.calls[0]["json"])

    def test_empty_plan_means_chat(self):
        plan = TaskPlanner(FakeService([plan_json()])).make_plan("what is a stack?")
        self.assertEqual(plan.steps, [])
        self.assertEqual(plan.error, "")

    def test_unknown_tool_is_retried_then_accepted(self):
        svc = FakeService([
            plan_json({"tool": "hack_nasa", "args": {}}),
            plan_json({"tool": "get_time", "args": {}}),
        ])
        plan = TaskPlanner(svc).make_plan("time?")
        self.assertEqual(plan.steps[0]["tool"], "get_time")
        self.assertEqual(len(svc.calls), 2)
        self.assertIn("invalid", svc.calls[1]["messages"][-1]["content"])

    def test_missing_argument_gives_error_after_retries(self):
        bad = plan_json({"tool": "open_app", "args": {}})
        plan = TaskPlanner(FakeService([bad, bad, bad])).make_plan("open")
        self.assertEqual(plan.steps, [])
        self.assertIn("needs argument", plan.error)

    def test_not_json_is_rejected(self):
        with self.assertRaises(PlanError):
            parse_json("sure, I will open it!")

    def test_json_inside_text_is_found(self):
        data = parse_json('Here you go: {"steps": []} thanks')
        self.assertEqual(data, {"steps": []})

    def test_number_strings_are_converted(self):
        steps = validate_plan({"steps": [{"tool": "shutdown_pc", "args": {"minutes": "30"}}]})
        self.assertEqual(steps[0]["args"]["minutes"], 30)

    def test_too_many_steps_rejected(self):
        many = [{"tool": "get_time", "args": {}}] * 20
        with self.assertRaises(PlanError):
            validate_plan({"steps": many})

    def test_extra_arguments_are_dropped(self):
        steps = validate_plan({"steps": [{"tool": "get_time", "args": {"evil": "rm -rf"}}]})
        self.assertEqual(steps[0]["args"], {})


if __name__ == "__main__":
    unittest.main()
