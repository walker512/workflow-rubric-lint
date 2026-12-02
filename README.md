# Workflow Rubric Lint

Find contradictions in a **declared workflow rubric** before grading any run against it. In a fictional support-desk example, ordinary closure requires evidence and review, and a separate manual-referral outcome is allowed for missing information. A shortcut directly from intake to closure would make the rubric accept an unfinished case.

```sh
python rubric_lint.py demo.json
python -m unittest -v
```

Python 3.10+, standard library only. Exit 0 for PASS, 1 for BLOCK with JSON findings, and 2 for invalid input with no report on stdout. No network, commands, policy enforcement, workflow execution, or live systems. MIT · walker512.

## Contract

Input is a UTF-8 JSON object with exact version 1 fields:

| Field | Meaning |
|---|---|
| `start` | One state ID in the declaration. |
| `acceptable_labels` | Nonempty list of outcome labels, every one of which must be reachable. Different terminal states may share a label. |
| `states` | 1–500 objects. Each has a unique `id`. The optional `terminal_label` makes the state terminal. |
| `transitions` | 0–5,000 directed relations, each exactly `{"from":"...","event":"...","to":"..."}`. A named event is only a graph label. |
| `version` | Integer 1. |

Terminal states may have a `requires` list of known nonterminal state IDs. Each listed state must occur at least once before the terminal on **every** route from start. Prerequisites are unordered. A failed check includes a shortest witness in the declared graph, not a run log. Bound inputs to 2,000,000 bytes. Duplicate JSON keys, unknown fields, unexpected types and unknown state references are rejected. Opaque identifiers contain ASCII letters, digits, periods, hyphens or underscores; start with a letter or digit and contain at most 64 characters.

The output exposes `reachable_states`, `reachable_accepted_terminals`, `findings`, `finding_count` and `findings_truncated`. The tool retains up to 1,000 findings, sorted deterministically within each class. Any finding blocks the rubric. Terminal transitions are flagged and ignored for reachability; they cannot accidentally make another state reachable.

## Checks

- Repeated identical transition; or conflicting destinations for one source and event.
- Terminal with any outgoing transition; unreachable terminal; acceptable label never reached; reachable terminal with an unacceptable label.
- Reachable nonterminal without any outgoing transition.
- Reachable directed cycle from which **no graph path** reaches a terminal with an accepted label. A retry loop with a reachable acceptable exit does not trigger the cycle check. An actual run can still loop forever; no assumptions about timing or fairness are made.
- Premature accepted terminal reached by a route that bypasses a prerequisite. This is checked separately from cycle reachability; one acceptable terminal might still have an invalid path to it.

## Reproduce the difference

Run the demo and add `{"from":"intake","event":"mistaken-close","to":"closed"}` to its transitions. A reachability-only check sees both acceptable labels before and after. The included test shows the linter produces two prerequisite findings with the witness `["intake","closed"]`. This is a comparison with that one elementary baseline, not a benchmark against another project.

A runtime grader checks what happened on a specific run. This linter checks the shape of a finite declaration without requiring a run. It cannot establish that the real workflow, business rule, or label is correct; prove which event sequence will occur; inspect evidence content; or evaluate the authority of any actor. Keep a separate runtime review where needed. Independent project with a fictional fixture, not a contest entry or company integration.
