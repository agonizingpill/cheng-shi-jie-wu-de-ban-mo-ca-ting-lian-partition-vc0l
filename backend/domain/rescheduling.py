"""同班次围挡批量改派方案。

只读推算：给定课程时段的快照，为同一时段内受围挡的课程安排同舞室改派。
方案以快照摘要作凭证；预排不写库、不占位，确认时重新推算并比对摘要。
"""

import hashlib
import json
import re
from statistics import median

_SPLIT = re.compile(r'(\d+)')


def _natural(value):
    """自然排序键，让 SUR-E-02 排在 SUR-E-10 之前。"""
    return tuple((0, int(part)) if part.isdigit() else (1, part)
                 for part in _SPLIT.split(str(value)))


def _order(rows, field='code'):
    return sorted(rows, key=lambda row: _natural(row[field]))


def latest_scan(scans, panel_code):
    """该分区最近一次签认的分析簿；没有则返回 None。"""
    own = [row for row in scans if row['panel'] == panel_code]
    if not own:
        return None
    return max(own, key=lambda row: (_natural(row['survey']), _natural(row['code'])))


def panel_feel(panel_code, scans, readings):
    """最近签认中最大密度组的滑步读数中位数；没有密度组返回 None。"""
    scan = latest_scan(scans, panel_code)
    if scan is None:
        return None
    groups = {name: list(codes) for name, codes in (scan.get('members') or {}).items() if codes}
    if not groups:
        return None
    label = min(groups, key=lambda name: (-len(groups[name]), _natural(name)))
    members = set(groups[label])
    slides = [float(row['slide']) for row in readings if row['code'] in members]
    if not slides:
        return None
    return round(float(median(slides)), 6)


def _digest(payload):
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(body.encode('utf-8')).hexdigest()


def _solve(candidates, target_order, capacity, deltas):
    """先最大化改派节数，再最小化脚感差合计；同分按分区编号定序。

    候选按（人数、可选分区、脚感差）归组；同组课程可互换，按组做记忆化，
    状态规模只与组数和不断缩小的余位有关，不受同质课程数量放大。
    搜索量超过工作上限时改用确定性组合退路 `_portfolio`，保证可行且可复现。
    """
    total = len(candidates)
    if total == 0:
        return (), 0.0
    seat = {code: position for position, code in enumerate(target_order)}
    buckets = {}
    for candidate in candidates:
        signature = (candidate['headcount'], tuple(candidate['options']),
                     tuple(deltas[(candidate['code'], code)] for code in candidate['options']))
        buckets.setdefault(signature, []).append(candidate['code'])
    groups = []
    for signature in sorted(buckets):
        headcount, options, group_deltas = signature
        groups.append({'members': sorted(buckets[signature], key=_natural),
                       'headcount': headcount, 'options': options,
                       'deltas': group_deltas})

    # 每组之后还能用掉多少余位；超过它的余位对结果没有区别，可折叠成同一状态。
    suffix = [dict.fromkeys(target_order, 0) for _ in range(len(groups) + 1)]
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        for code in target_order:
            prior = suffix[index + 1][code]
            usable = group['headcount'] * len(group['members']) if code in group['options'] else 0
            suffix[index][code] = prior + usable

    def clamp(group_index, caps):
        ceiling = suffix[group_index]
        return tuple(min(caps[position], ceiling[code])
                     for position, code in enumerate(target_order))

    memo = {}

    class _OverBudget(Exception):
        pass

    work = [0]
    LIMIT = 300000

    def allocations(group, caps, limit):
        """枚举本组改派 limit 节以内、落在各可选分区的分配方案。"""
        options = group['options']
        headcount = group['headcount']
        found = []

        def walk(index, remaining, chosen):
            work[0] += 1
            if work[0] > LIMIT:
                raise _OverBudget
            if index == len(options) or remaining == 0:
                found.append((sum(count for _, count in chosen), chosen.copy()))
                return
            # 跳过当前分区，继续看后面的可选分区。
            walk(index + 1, remaining, chosen)
            code = options[index]
            room = min(remaining, caps[seat[code]] // headcount)
            for count in range(1, room + 1):
                chosen.append((code, count))
                walk(index + 1, remaining - count, chosen)
                chosen.pop()

        walk(0, limit, [])
        return found

    def visit(group_index, caps):
        if group_index == len(groups):
            return (0, 0.0, ())
        work[0] += 1
        if work[0] > LIMIT:
            raise _OverBudget
        key = (group_index, caps)
        if key in memo:
            return memo[key]
        group = groups[group_index]
        best = None
        for placed, chosen in allocations(group, caps, len(group['members'])):
            remaining = list(caps)
            cost = 0.0
            for code, count in chosen:
                remaining[seat[code]] -= group['headcount'] * count
                cost += group['deltas'][group['options'].index(code)] * count
            tail = visit(group_index + 1, clamp(group_index + 1, tuple(remaining)))
            trial = (tail[0] + placed, round(tail[1] + cost, 6), (tuple(chosen),) + tail[2])
            if best is None or _better(trial, best):
                best = trial
        memo[key] = best
        return best

    start = clamp(0, tuple(capacity[code] for code in target_order))
    try:
        count, cost, plan = visit(0, start)
    except _OverBudget:
        return _portfolio(candidates, groups, capacity)
    mapping = {}
    for group, allocation in zip(groups, plan):
        targets = [code for code, times in allocation for _ in range(times)]
        for code in group['members']:
            mapping[code] = targets.pop(0) if targets else ''
    return tuple(mapping.get(row['code'], '') for row in candidates), cost


def _portfolio(candidates, groups, capacity):
    """搜索量过大时的确定性退路：多种贪心顺序里取（节数优先、脚感差其次）最好的一组。"""
    def cheapest(group):
        return sorted(group['options'],
                      key=lambda code: (group['deltas'][group['options'].index(code)], _natural(code)))

    orders = [
        list(groups),
        sorted(groups, key=lambda g: (-g['headcount'], _natural(g['members'][0]))),
        sorted(groups, key=lambda g: (g['headcount'], _natural(g['members'][0]))),
    ]
    best = None
    for order in orders:
        free = dict(capacity)
        mapping = {}
        cost = 0.0
        for group in order:
            ranked = cheapest(group)
            for member in group['members']:
                pick = next((code for code in ranked if free.get(code, 0) >= group['headcount']), '')
                mapping[member] = pick
                if pick:
                    free[pick] -= group['headcount']
                    cost += group['deltas'][group['options'].index(pick)]
        trial = (sum(1 for value in mapping.values() if value), round(cost, 6), mapping)
        if best is None or _better((trial[0], trial[1], ()), (best[0], best[1], ())):
            best = trial
    mapping = best[2]
    return tuple(mapping.get(row['code'], '') for row in candidates), round(best[1], 6)


def _better(left, right):
    if left[0] != right[0]:
        return left[0] > right[0]
    if abs(left[1] - right[1]) > 1e-9:
        return left[1] < right[1]
    # 前两项同分时，按分区编号的自然顺序定序，保证方案可复现。
    return _flatten(left[2]) < _flatten(right[2])


def _flatten(plan):
    return tuple(_natural(code) for allocation in plan for code, _ in allocation)


def build_plan(snapshot):
    shift = snapshot['shift']
    all_panels = _order(snapshot['panels'])
    panel_by = {row['code']: row for row in all_panels}
    holds = sorted((row for row in snapshot['holds'] if row.get('shift', shift) == shift),
                   key=lambda row: (_natural(row['panel']), _natural(row.get('code', ''))))
    blocked = {row['panel'] for row in holds if row['status'] == '停练'}
    classes = _order(row for row in snapshot['classes'] if row.get('shift', shift) == shift)

    # 只处理本时段当前分区受挡、且尚未开课的班级；已开课不挪。
    movable = [row for row in classes
               if row['state'] != '已开课' and row['live_panel'] in blocked
               and row['live_panel'] in panel_by]
    rooms = sorted({panel_by[row['live_panel']]['room'] for row in movable})
    panels = [row for row in all_panels if row['room'] in rooms]
    panel_codes = {row['code'] for row in panels}
    feels = {row['code']: panel_feel(row['code'], snapshot['scans'], snapshot['readings'])
             for row in panels}

    # 空位扣除当班已排人数（含已开课、已调区班级）。
    used = {row['code']: 0 for row in panels}
    for row in classes:
        if row['live_panel'] in used:
            used[row['live_panel']] += row['headcount']

    unplaced = []
    candidates = []
    target_codes = set()
    for row in movable:
        source = row['live_panel']
        if feels.get(source) is None:
            unplaced.append({'code': row['code'], 'course': row['course'],
                             'reason': '原分区最近签认没有密度组'})
            continue
        room = panel_by[source]['room']
        options = []
        for panel in panels:
            code = panel['code']
            if code == source or panel['room'] != room or code in blocked:
                continue
            if feels.get(code) is None:
                continue
            if used.get(code, 0) + row['headcount'] > panel['people']:
                continue
            options.append(code)
        if not options:
            unplaced.append({'code': row['code'], 'course': row['course'],
                             'reason': '同舞室没有可用余位或可用分区'})
            continue
        candidates.append({'code': row['code'], 'course': row['course'], 'source': source,
                           'headcount': row['headcount'], 'options': options})
        target_codes.update(options)

    target_order = sorted(target_codes, key=_natural)
    capacity = {code: panel_by[code]['people'] - used.get(code, 0) for code in target_order}
    # 超过该分区潜在生源总人数的余位对结果没有区别，先截断以缩小搜索状态。
    demand = {code: 0 for code in target_order}
    for row in candidates:
        for code in row['options']:
            demand[code] += row['headcount']
    capacity = {code: min(capacity[code], demand[code]) for code in target_order}
    deltas = {(row['code'], code): round(abs(feels[row['source']] - feels[code]), 6)
              for row in candidates for code in row['options']}
    choice, cost = _solve(candidates, target_order, capacity, deltas)

    moves = []
    for row, selected in zip(candidates, choice):
        if not selected:
            unplaced.append({'code': row['code'], 'course': row['course'],
                             'reason': '余位被更优组合占用，本方案未改派'})
            continue
        moves.append({'code': row['code'], 'course': row['course'],
                      'from_panel': row['source'], 'to_panel': selected,
                      'headcount': row['headcount'],
                      'feel_before': feels[row['source']], 'feel_after': feels[selected],
                      'feel_delta': deltas[(row['code'], selected)]})

    moves = _order(moves)
    unplaced = _order(unplaced)
    relevant_scans = _order(row for row in snapshot['scans'] if row['panel'] in panel_codes)
    payload = {
        'shift': shift,
        'panels': [{key: row[key] for key in ('code', 'room', 'people')} for row in panels],
        'holds': [{key: row.get(key) for key in ('code', 'panel', 'status')} for row in holds],
        'classes': [{key: row[key] for key in ('code', 'live_panel', 'state', 'headcount')}
                    for row in classes],
        'scans': [{key: row[key] for key in ('code', 'panel', 'survey', 'members')}
                  for row in relevant_scans],
        'feels': feels,
        'moves': moves,
    }
    message = ('当前时段没有受挡课程' if not movable else
               '没有课程可改派' if not moves else '')
    return {'shift': shift, 'saved': len(moves), 'feel_cost': round(cost, 6),
            'moves': moves, 'unplaced': unplaced, 'feels': feels,
            'message': message, 'token': _digest(payload)}
