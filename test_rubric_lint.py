from copy import deepcopy
import json
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
import unittest

from rubric_lint import _cycles, lint

HERE = Path(__file__).resolve().parent
DEMO = json.loads((HERE/"demo.json").read_text(encoding="utf-8"))


def add(d, a, e, b):
    d["transitions"].append({"from":a,"event":e,"to":b})


class RubricTest(unittest.TestCase):
    def setUp(self):
        self.d = deepcopy(DEMO)

    def test_valid(self):
        r = lint(DEMO)
        self.assertEqual(r["status"],"PASS")
        self.assertEqual(r["reachable_accepted_terminals"],["closed","manual-referral"])

    def test_nondeterminism_and_exact_duplicate_distinct(self):
        add(self.d,"intake","attach-evidence","reviewed")
        add(self.d,"intake","attach-evidence","evidence-attached")
        r = lint(self.d)
        self.assertIn({"code":"DUPLICATE_TRANSITION","state":"intake","event":"attach-evidence","target":"evidence-attached","count":2},r["findings"])
        self.assertIn({"code":"NONDETERMINISTIC_EVENT","state":"intake","event":"attach-evidence","targets":["evidence-attached","reviewed"]},r["findings"])

    def test_bypass_existing_happy_path(self):
        add(self.d,"intake","mistaken-close","closed")
        self.assertEqual(lint(self.d)["findings"],[
            {"code":"PREREQUISITE_BYPASS","state":"closed","required":"evidence-attached","path":["intake","closed"]},
            {"code":"PREREQUISITE_BYPASS","state":"closed","required":"reviewed","path":["intake","closed"]}])

    def test_unreachable_and_required_labels(self):
        self.d["transitions"].pop()
        result = lint(self.d)["findings"]
        self.assertEqual({f["code"] for f in result},{"UNREACHABLE_TERMINAL","NO_REACHABLE_ACCEPTABLE_LABEL","DEAD_END"})
        dead = [f for f in result if f["code"]=="DEAD_END"][0]
        self.assertEqual(dead["path"],["intake","evidence-attached","reviewed"])

    def test_terminal_transition_not_used_for_reachability(self):
        self.d["transitions"].pop()
        add(self.d,"manual-referral","start-again","closed")
        r = lint(self.d)
        self.assertNotIn("closed",r["reachable_states"])
        self.assertIn({"code":"TERMINAL_HAS_TRANSITION","state":"manual-referral","target":"closed"},r["findings"])

    def test_unacceptable_terminal_path(self):
        self.d["states"].append({"id":"cancelled","terminal_label":"cancelled"})
        add(self.d,"intake","drop","cancelled")
        self.assertEqual(lint(self.d)["findings"],[{"code":"UNACCEPTABLE_TERMINAL","state":"cancelled","label":"cancelled","path":["intake","cancelled"]}])

    def test_non_escaping_cycle_with_dead_end_branch(self):
        for state in ["cycle-a","cycle-b","dead"]:
            self.d["states"].append({"id":state})
        add(self.d,"intake","extra","cycle-a")
        add(self.d,"cycle-a","working","cycle-b")
        add(self.d,"cycle-b","working","cycle-a")
        add(self.d,"cycle-b","abort","dead")
        r = lint(self.d)
        self.assertIn({"code":"NO_ACCEPTABLE_EXIT_CYCLE","states":["cycle-a","cycle-b"],"path":["intake","cycle-a"]},r["findings"])
        self.assertIn({"code":"DEAD_END","state":"dead","path":["intake","cycle-a","cycle-b","dead"]},r["findings"])

    def test_escapable_retry_is_not_reported_and_self_loop_is(self):
        add(self.d,"evidence-attached","needs-more","evidence-attached")
        self.assertEqual(lint(self.d)["status"],"PASS")
        self.d["transitions"] = self.d["transitions"][:2] + self.d["transitions"][3:]
        self.assertIn({"code":"NO_ACCEPTABLE_EXIT_CYCLE","states":["evidence-attached"],"path":["intake","evidence-attached"]},lint(self.d)["findings"])

    def test_malformed_data_rejected(self):
        for changes in [dict(version=True),dict(start="absent"),dict(acceptable_labels=[]),
                        dict(states=[{"id":"a","requires":[]}]),dict(transitions=[{"from":"intake","event":"sample","to":"absent"}])]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                lint(dict(DEMO,**changes))

    def test_smoke_randomized_scc_against_mutual_reachability(self):
        rng = Random(467)
        nodes = list("abcdef")
        for _ in range(150):
            graph = {s:[t for t in nodes if rng.random()<.25] for s in nodes}
            def reachable(s):
                seen = set()
                todo = graph[s][:]
                while todo:
                    t = todo.pop()
                    if t not in seen:
                        seen.add(t)
                        todo.extend(graph[t])
                return seen
            result = set()
            for s in nodes:
                group = tuple(t for t in nodes if t in reachable(s) and s in reachable(t))
                if group:
                    result.add(group)
            self.assertEqual(set(map(tuple,_cycles(graph,set(nodes)))),result)

    def test_input_order_does_not_affect_result(self):
        add(self.d,"intake","fast","closed")
        result = lint(self.d)
        self.d["transitions"].reverse()
        self.d["states"].reverse()
        self.assertEqual(lint(self.d),result)

    def test_cli_pass_block_malformed(self):
        cmd = [sys.executable,str(HERE/"rubric_lint.py")]
        p = subprocess.run(cmd+[str(HERE/"demo.json")],capture_output=True,check=True)
        self.assertEqual(json.loads(p.stdout),lint(DEMO))
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)/"case.json"
            add(self.d,"intake","bad","closed")
            fixture.write_text(json.dumps(self.d),encoding="utf-8")
            p = subprocess.run(cmd+[str(fixture)],capture_output=True)
            self.assertEqual(p.returncode,1)
            self.assertEqual(json.loads(p.stdout)["status"],"BLOCK")
            fixture.write_text('{"version":1,"version":2}',encoding="utf-8")
            p = subprocess.run(cmd+[str(fixture)],capture_output=True)
            self.assertEqual(p.returncode,2)
            self.assertEqual(p.stdout,b"")


if __name__=="__main__":
    unittest.main()
