"""Stable ordering. Dependency presence and loading precedence are separate."""

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from heapq import heapify, heappop, heappush


def index(report):
    result = defaultdict(list)
    for mod in report.mods:
        result[mod.id.casefold()].append(mod)
    return result


def arrange(report, desired, extra=()):
    keys = [s.casefold() for s in desired]
    rank = {key: i for i, key in enumerate(keys)}
    if len(rank) != len(keys):
        raise ValueError("列表含重复 ID")
    groups = index(report)
    graph = {key: set() for key in keys}
    for key in keys:
        if len(groups[key]) != 1:
            raise ValueError(f"找不到唯一 Mod: {key}")
        mod = groups[key][0]
        for dep in mod.requires:
            if dep.casefold() not in rank:
                raise ValueError(f"{mod.id} 需要先启用 {dep}")
        for dep in mod.before:
            if dep.casefold() in rank:
                graph[dep.casefold()].add(key)
        for dep in mod.after:
            if dep.casefold() in rank:
                graph[key].add(dep.casefold())
    for left, right in extra:
        if left.casefold() in rank and right.casefold() in rank:
            graph[right.casefold()].add(left.casefold())
    children = defaultdict(list)
    for node, parents in graph.items():
        for parent in parents:
            children[parent].append(node)
    ready = [rank[key] for key in keys if not graph[key]]
    heapify(ready)
    result = []
    while ready:
        node = keys[heappop(ready)]
        result.append(groups[node][0].id)
        for child in children[node]:
            graph[child].remove(node)
            if not graph[child]:
                heappush(ready, rank[child])
    if len(result) < len(keys):
        try:
            TopologicalSorter(graph).prepare()
        except CycleError as e:
            raise ValueError("循环依赖: " + " → ".join(groups[k][0].id for k in e.args[1])) from e
        raise ValueError("无法排序")
    return result


def closure(report, roots):
    groups = index(report)
    pending = [s.casefold() for s in roots]
    selected = set()
    while pending:
        key = pending.pop()
        if key in selected:
            continue
        if len(groups[key]) != 1:
            raise ValueError(f"缺少或重复的依赖: {key}")
        selected.add(key)
        pending.extend(x.casefold() for x in groups[key][0].requires)
    return selected


def isolation(report, keep, suspects=None):
    """Return enabled sets in original order; dependency closures may overlap."""
    active = {x.casefold() for x in report.active}
    pinned = closure(report, keep)
    if not pinned <= active:
        raise ValueError("固定项及其前置必须已启用")
    tests = suspects if suspects is not None else report.active
    keys = list(dict.fromkeys(x.casefold() for x in tests if x.casefold() not in pinned))
    if len(keys) < 2 or not set(keys) <= active:
        raise ValueError("需至少两个已启用且未固定的候选项")
    offset = (len(keys) + 1) // 2
    groups = []
    for part in (keys[:offset], keys[offset:]):
        selected = closure(report, part) | pinned
        if not selected <= active:
            raise ValueError("当前启用配置缺少必要依赖，无法生成可靠分组")
        groups.append([s for s in report.active if s.casefold() in selected])
    if groups[0] == groups[1]:
        raise ValueError("两组依赖闭包一样，请调整候选项")
    return groups
