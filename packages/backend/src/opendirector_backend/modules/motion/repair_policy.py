"""Purpose budgets and progress checks, frozen per Job and shared by hosts."""
from .generation_contract import require


def counts(state):
    result = {'generate': 0, 'repair': 0, 'refine': 0}
    for index, row in enumerate(state.get('rounds', [])):
        result[row.get('purpose', 'generate' if index == 0 else 'repair')] += 1
    return result


def error_set(record):
    rows = record.get('related') or [record]
    return {(v.get('stage', record['stage']), v['code'], v.get('layerId') or v.get('path', ''),
             v.get('field', '')) for v in rows}


def progress(state):
    """A resolved error or an advanced check stage is progress; new bytes alone aren't."""
    diagnostics = [d for d in state.get('diagnostics', []) if d.get('repairable')]
    if not diagnostics:
        return False
    current = diagnostics[-1]
    previous = next((d for d in reversed(diagnostics[:-1]) if d.get('round') != current.get('round')), None)
    if previous is None:
        return True  # First repair is permitted, without claiming a measured improvement.
    if current.get('candidateFingerprint') and current.get('candidateFingerprint') == previous.get('candidateFingerprint'):
        return False
    if (not current.get('candidateFingerprint') and not previous.get('candidateFingerprint')
            and current.get('authorFingerprint') and current['authorFingerprint']==previous.get('authorFingerprint')):
        return False  # A rejected patch did not change its author, even if its error code changed.
    stage = {'parse': 0, 'check': 1, 'evaluate': 2, 'draw': 3}
    a, b = stage.get(previous['stage'], 0), stage.get(current['stage'], 0)
    resolved=bool(error_set(previous) - error_set(current))
    old=[*previous.get('related',[]),previous];new=[*current.get('related',[]),current]
    reduced=any(x['code']==y['code']=='MOTION_SOURCE_BUDGET' and x.get('field')==y.get('field')=='totalCalls'
        and x.get('expected')==y.get('expected') and all(str(v.get(k,'')).isdigit() for v in [x,y] for k in ['actual','expected'])
        and int(x['actual'])>int(y['actual'])>int(y['expected']) for x in old for y in new)
    return b > a or b == a and (resolved or reduced)


def admit(state, fixed, purpose):
    limits = fixed['limits'];used = counts(state)
    require(len(state.get('rounds', [])) < limits['maxRequests'], 'MOTION_GENERATION_BUDGET', '动效总请求次数已用尽。')
    if purpose == 'generate':
        require(used['generate'] < 1, 'MOTION_GENERATION_BUDGET', '同一任务不重复执行首次生成。')
    elif purpose == 'refine':
        require(used['refine'] < limits.get('maxVisualRefinements', 0), 'MOTION_GENERATION_BUDGET', '视觉打磨次数已用尽。')
    elif purpose == 'repair':
        require(used['repair'] < limits['maxRepairs'], 'MOTION_GENERATION_BUDGET', '技术修复次数已用尽。')
        if used['repair']:
            require(progress(state), 'MOTION_REPAIR_NO_PROGRESS', '相关错误没有实际改善，已停止继续请求。')
    else:
        require(False, 'MOTION_GENERATION_POLICY', '不支持的模型请求目的。')
