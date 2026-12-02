"""Check a declared business workflow rubric without running it."""
import argparse
from collections import Counter, defaultdict, deque
import json
from pathlib import Path
import re
import sys

IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
MAX_FILE = 2_000_000
MAX_STATES = 500
MAX_TRANSITIONS = 5000


def _exact(data, required, context, optional=()):
    if type(data) is not dict or not set(required) <= set(data) <= set(required) | set(optional):
        raise ValueError(f"{context}: missing or unexpected fields")


def _list(data, minimum, maximum, context):
    if type(data) is not list or not minimum <= len(data) <= maximum:
        raise ValueError(f"{context}: expected list of length {minimum}–{maximum}")
    return data


def _identifier(data, context):
    if type(data) is not str or not IDENT.fullmatch(data):
        raise ValueError(f"{context}: invalid opaque identifier")
    return data


def _identifiers(data, minimum, maximum, context):
    result = [_identifier(s, context) for s in _list(data, minimum, maximum, context)]
    if len(set(result)) != len(result):
        raise ValueError(f"{context}: duplicate identifier")
    return result


def validate(rubric):
    _exact(rubric, ("version","start","acceptable_labels","states","transitions"), "rubric")
    if type(rubric["version"]) is not int or rubric["version"] != 1:
        raise ValueError("expected version 1")
    start = _identifier(rubric["start"], "start")
    labels = set(_identifiers(rubric["acceptable_labels"], 1, MAX_STATES, "acceptable_labels"))
    states = {}
    for index,row in enumerate(_list(rubric["states"],1,MAX_STATES,"states")):
        at = f"states[{index}]"
        _exact(row, ("id",), at, ("terminal_label","requires"))
        ident = _identifier(row["id"], at)
        if ident in states:
            raise ValueError(f"{at}: duplicate state")
        if "terminal_label" in row:
            _identifier(row["terminal_label"], at + ".terminal_label")
            _identifiers(row.get("requires", []),0,MAX_STATES-1,at + ".requires")
        elif "requires" in row:
            raise ValueError(f"{at}: requires is only valid on terminal states")
        states[ident] = row
    if start not in states:
        raise ValueError("start references an unknown state")
    for ident, row in states.items():
        for need in row.get("requires", []):
            if need not in states or need == ident or "terminal_label" in states[need]:
                raise ValueError(f"{ident}: prerequisites must refer to distinct nonterminal states")
    transitions = []
    for index,row in enumerate(_list(rubric["transitions"],0,MAX_TRANSITIONS,"transitions")):
        at = f"transitions[{index}]"
        _exact(row, ("from","event","to"), at)
        source, event, target = [_identifier(row[key], at+"."+key) for key in ("from","event","to")]
        if source not in states or target not in states:
            raise ValueError(f"{at}: transition references an unknown state")
        transitions.append((source,event,target))
    return start, labels, states, transitions


def _paths(adjacency, starters, avoid=None):
    """Shortest-path predecessor map, with deterministic neighbor order."""
    predecessor = {s:None for s in starters if s != avoid}
    queue = deque(predecessor)
    while queue:
        source = queue.popleft()
        for target in adjacency[source]:
            if target != avoid and target not in predecessor:
                predecessor[target] = source
                queue.append(target)
    return predecessor


def _witness(predecessor,target):
    result = []
    while target is not None:
        result.append(target)
        target = predecessor[target]
    return list(reversed(result))


def _cycles(graph, subset):
    """Return strongly connected components that contain a directed cycle."""
    edges = {s:[t for t in graph[s] if t in subset] for s in subset}
    backwards = {s:[] for s in subset}
    for s in sorted(edges):
        for t in edges[s]:
            backwards[t].append(s)
    order, visited = [], set()
    for s in sorted(edges):
        if s in visited:
            continue
        visited.add(s)
        pending = [(s,iter(edges[s]))]
        while pending:
            source, iterator = pending[-1]
            nxt = next(iterator,None)
            if nxt is None:
                order.append(source)
                pending.pop()
            elif nxt not in visited:
                visited.add(nxt)
                pending.append((nxt,iter(edges[nxt])))
    assigned = set()
    for s in reversed(order):
        if s in assigned:
            continue
        queue, component = [s], {s}
        while queue:
            for nxt in backwards[queue.pop()]:
                if nxt not in assigned and nxt not in component:
                    component.add(nxt)
                    queue.append(nxt)
        assigned.update(component)
        if len(component) > 1 or s in edges[s]:
            yield sorted(component)


def lint(rubric):
    start, labels, states, transitions = validate(rubric)
    findings = []
    finding_count = 0
    terminals = {s:row["terminal_label"] for s,row in states.items() if "terminal_label" in row}
    rules = defaultdict(set)
    counts = Counter(transitions)
    def add(code, **detail):
        nonlocal finding_count
        finding_count += 1
        if len(findings) < 1000:
            findings.append(dict(code=code,**detail))
    for (source,event,target), count in sorted(counts.items()):
        rules[source,event].add(target)
        if count > 1:
            add("DUPLICATE_TRANSITION",state=source,event=event,target=target,count=count)
    for (source,event), targets in sorted(rules.items()):
        if len(targets)>1:
            add("NONDETERMINISTIC_EVENT",state=source,event=event,targets=sorted(targets))
    graph = {s:[] for s in states}
    reverse = {s:[] for s in states}
    for s,t in sorted({(a,c) for a,b,c in transitions}):
        if s in terminals:
            add("TERMINAL_HAS_TRANSITION",state=s,target=t)
            continue
        graph[s].append(t)
        reverse[t].append(s)
    reachable = _paths(graph,[start])
    accepted = {s for s, label in terminals.items() if label in labels}
    for label in sorted(labels - {terminals[s] for s in accepted & reachable.keys()}):
        add("NO_REACHABLE_ACCEPTABLE_LABEL",label=label)
    for s,label in sorted(terminals.items()):
        if s not in reachable:
            add("UNREACHABLE_TERMINAL",state=s,label=label)
            continue
        if s not in accepted:
            add("UNACCEPTABLE_TERMINAL",state=s,label=label,path=_witness(reachable,s))
    for s in sorted(reachable):
        if s not in terminals and not graph[s]:
            add("DEAD_END",state=s,path=_witness(reachable,s))
    can_finish = _paths(reverse,sorted(accepted))
    doomed = set(reachable) - can_finish.keys()
    for component in sorted(_cycles(graph,doomed)):
        add("NO_ACCEPTABLE_EXIT_CYCLE",states=component,path=_witness(reachable,component[0]))
    # Routes that bypass a mandatory milestone are found without enumerating paths.
    for need in sorted({n for s in accepted for n in states[s].get("requires",[])}):
        bypass = _paths(graph,[start],avoid=need)
        for s in sorted(accepted & bypass.keys()):
            if need in states[s].get("requires",[]):
                add("PREREQUISITE_BYPASS",state=s,required=need,
                    path=_witness(bypass,s) if len(findings)<1000 else None)
    return {"version":1,"status":"BLOCK" if findings else "PASS","findings":findings,
            "finding_count":finding_count,"findings_truncated":finding_count>len(findings),
            "reachable_states":sorted(reachable),"reachable_accepted_terminals":sorted(accepted & reachable.keys())}


def _pairs(rows):
    obj = {}
    for key,value in rows:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def _constant(token):
    raise ValueError("non-JSON constant")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rubric")
    args = parser.parse_args(argv)
    try:
        with Path(args.rubric).open("rb") as source:
            raw = source.read(MAX_FILE+1)
        if len(raw)>MAX_FILE:
            raise ValueError("input exceeds 2,000,000 bytes")
        rubric = json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs,parse_constant=_constant)
        report = lint(rubric)
    except (ValueError,OSError,RecursionError) as error:
        print(f"workflow-rubric-lint: {error}",file=sys.stderr)
        return 2
    print(json.dumps(report,sort_keys=True,indent=2))
    return 0 if report["status"]=="PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
