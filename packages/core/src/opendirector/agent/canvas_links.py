from __future__ import annotations

from typing import Any, Mapping
import re
from urllib.parse import unquote, urlsplit
from uuid import UUID
from markdown_it import MarkdownIt


def link_targets(text: str) -> list[str]:
    targets: list[str] = []
    for token in MarkdownIt().parse(text):
        if token.type != 'inline' or not token.children:
            continue
        for child in token.children:
            if child.type == 'link_open' and child.attrs:
                href = child.attrs.get('href')
                if href is not None and str(href).strip():
                    targets.append(str(href))
    return targets


_MENTION_END_ANY = '\u3001\u201d\u2026\u2014\uff09\u300d\u300f\u3011\u300b\u3009'
_MENTION_END_AFTER_SPACE = '.:"\'\uff1a'


def _boundary_indexes(value: str) -> list[int]:
    indexes = []
    for index, char in enumerate(value):
        if char in _MENTION_END_ANY:
            indexes.append(index)
        elif char in _MENTION_END_AFTER_SPACE and (
                index + 1 == len(value) or value[index + 1].isspace()):
            indexes.append(index)
    return indexes


def _mention_base(value: str) -> str:
    value = value.strip()
    indexes = _boundary_indexes(value)
    return value[:indexes[0]].rstrip() if indexes else value.rstrip()


def _mention_targets(text: str) -> list[str]:
    targets = []
    for token in MarkdownIt().parse(text):
        if token.type != 'inline' or not token.children:
            continue
        in_link = False
        for child in token.children:
            if child.type == 'link_open':
                in_link = True
            elif child.type == 'link_close':
                in_link = False
            elif child.type == 'text' and not in_link:






                for match in re.finditer(
                        r"(?<![A-Za-z0-9_])@([^@\n,;!?()[\]{}<>`\u3002\uff1b\uff0c\uff01\uff1f\uff1a]+)",
                        child.content):
                    targets.append('@' + match.group(1).strip())
    return targets


def _uuid(value: str) -> str | None:
    try:
        return str(UUID(str(value).strip()))
    except (ValueError, TypeError, AttributeError):
        return None


def _identity(target: str) -> tuple[str, Any]:
    raw = target.strip()
    if raw.startswith('<') and raw.endswith('>'):
        raw = raw[1:-1].strip()
    if raw.startswith(('#', '?')):

        return 'external', raw
    if raw.startswith('@'):
        return 'title', raw[1:].strip()
    if raw.startswith('project:'):
        project, separator, remainder = raw[len('project:'):].partition('/')
        if not separator:
            return 'missing', raw
        for prefix in ('canvas:', 'node:'):
            if remainder.startswith(prefix):
                project_id = _uuid(project)
                node_id = _uuid(remainder[len(prefix):])
                if project_id is None or node_id is None:
                    return 'missing', raw
                return 'project', (project_id, node_id)
        return 'missing', raw
    for prefix in ('canvas:', 'node:'):
        if raw.startswith(prefix):
            node_id = _uuid(raw[len(prefix):])
            return ('node', node_id) if node_id is not None else ('missing', raw)
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return 'missing', raw
    if parsed.scheme or parsed.netloc:


        return 'external', raw
    path = unquote(parsed.path).replace('\\', '/')
    while path.startswith('./'):
        path = path[2:]
    path = path.lstrip('/')
    if not path or path in {'.', '..'} or path.endswith('/'):
        return 'missing', raw
    name = path
    if not name or name.rsplit('/', 1)[-1] in {'.', '..'}:
        return 'missing', raw
    return 'name', name


def canvas_link_rule() -> str:
    sample = '00000000-0000-4000-8000-000000000000'
    item = format_canvas_link(sample)
    cross = format_canvas_link(sample, sample)
    return ('Link content the user should open from the chat: a file you delivered as [name](name), '
            f'a canvas item in this project as [title]({item}), or an item in another project as '
            f'[title]({cross}). Use the real canvas item id, and the target project id for another project.')


def format_canvas_link(node_id: str, project_id: str | None = None) -> str:
    node = _uuid(node_id)
    if node is None:
        raise ValueError('Canvas item id must be a UUID')
    if project_id is None:
        return f'canvas:{node}'
    project = _uuid(project_id)
    if project is None:
        raise ValueError('Project id must be a UUID')
    return f'project:{project}/canvas:{node}'


def _items(snapshot: Any) -> tuple[Any, ...]:
    return tuple(getattr(snapshot, 'canvasItems', ()) or ())


def _assets(snapshot: Any) -> tuple[Any, ...]:
    return tuple(getattr(snapshot, 'assets', ()) or ())


def _project_id(snapshot: Any) -> str:
    project = getattr(snapshot, 'project', None)
    return str(getattr(project, 'id', ''))


def _base_name(value: str) -> str:
    return str(value or '').replace('\\', '/').rsplit('/', 1)[-1]


def _asset_matches(name: str, asset: Any) -> bool:
    if '/' in name:


        return name in {str(getattr(asset, 'name', '') or '').replace('\\', '/'),
                        str(getattr(asset, 'path', '') or '').replace('\\', '/')}
    return name in {_base_name(getattr(asset, 'name', '')),
                    _base_name(getattr(asset, 'path', ''))}


def _binding_asset_ids(item: Any) -> list[str]:
    binding = getattr(item, 'binding', None)
    role = getattr(binding, 'role', None)
    reference = (getattr(binding, 'objectRef', None) if role == 'material'
                 else getattr(binding, 'materialOverride', None) if role == 'generation'
                 else None)
    asset_id = getattr(reference, 'assetId', None)
    return [str(asset_id)] if asset_id is not None else []


def _run_id(asset: Any, snapshot: Any) -> str:
    provenance = getattr(asset, 'provenance', None)
    run_id = str(getattr(provenance, 'agentRunId', '') or '')
    if run_id:
        return run_id
    job_id = str(getattr(provenance, 'jobId', '') or '')
    if not job_id:
        return ''
    job = next((value for value in (getattr(snapshot, 'jobs', ()) or ())
                if str(getattr(value, 'id', '')) == job_id), None)
    return str(getattr(job, 'agentRunId', '') or '') if job is not None else ''


def _node_result(item: Any, result: dict) -> dict:
    visible = bool(getattr(item, 'visible', True))
    return {**result,
            'status': 'focused' if visible else 'hidden',
            'nodeId': str(getattr(item, 'id', '')),
            'kind': str(getattr(item, 'kind', '')),
            **({} if visible else {'action': 'reveal'})}


def _node_candidate(item: Any, items: tuple[Any, ...]) -> dict:
    visible = _effective_visibility(item, items)
    return {'nodeId': str(getattr(item, 'id', '')),
            'kind': str(getattr(item, 'kind', '')),
            'title': str(getattr(item, 'title', '')),
            'hidden': not visible}


def _effective_visibility(item: Any, items: tuple[Any, ...]) -> bool:
    by_id = {str(getattr(value, 'id', '')): value for value in items}
    current = item
    seen: set[str] = set()
    while current is not None:
        identity = str(getattr(current, 'id', ''))
        if identity in seen or not bool(getattr(current, 'visible', True)):
            return False
        seen.add(identity)
        parent = getattr(current, 'parentId', None)
        current = by_id.get(str(parent)) if parent else None
    return True


def _resolved_node(item: Any, snapshot: Any, result: dict) -> dict:
    output = _node_result(item, result)
    visible = _effective_visibility(item, _items(snapshot))
    output['status'] = 'focused' if visible else 'hidden'
    if visible:
        output.pop('action', None)
    else:
        output['action'] = 'reveal'
    return output


def _asset_candidate(asset: Any) -> dict:
    return {'assetId': str(getattr(asset, 'id', '')),
            'kind': str(getattr(asset, 'kind', '')),
            'title': str(getattr(asset, 'name', ''))}


def _unique(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result = []
    for item in items:
        identity = str(getattr(item, 'id', ''))
        if identity not in seen:
            seen.add(identity)
            result.append(item)
    return result


def _generation_links(snapshot: Any) -> list[tuple[str, str, Any]]:
    results = {str(getattr(value, 'id', '')): value
               for value in (getattr(snapshot, 'results', ()) or ())}
    specs = {str(getattr(value, 'id', '')): value
             for value in (getattr(snapshot, 'generationSpecs', ()) or ())}
    links: list[tuple[str, str, Any]] = []
    for item in _items(snapshot):
        binding = getattr(item, 'binding', None)
        if getattr(binding, 'role', None) != 'generation' or getattr(binding, 'materialOverride', None) is not None:
            continue
        spec_ref = (getattr(binding, 'spec', None) or getattr(binding, 'generationSpec', None)
                    or getattr(binding, 'objectRef', None))
        spec = specs.get(str(getattr(spec_ref, 'id', '')))
        selected = results.get(str(getattr(spec, 'currentResultId', '')))
        asset_ref = getattr(selected, 'asset', None)
        asset_id = getattr(asset_ref, 'assetId', None)
        if asset_id is None:
            continue
        asset = next((value for value in _assets(snapshot) if str(getattr(value, 'id', '')) == str(asset_id)), None)
        if asset is not None:
            links.append((str(getattr(item, 'id', '')), str(asset_id), asset))
    return links


def _resolve_name(name: str, snapshot: Any, turn_id: str | None, result: dict) -> dict:
    assets = [asset for asset in _assets(snapshot) if _asset_matches(name, asset)]
    for _item_id, _asset_id, linked in _generation_links(snapshot):
        if _asset_matches(name, linked) and linked not in assets:
            assets.append(linked)
    if turn_id is not None and len(assets) > 1:
        preferred = [asset for asset in assets if _run_id(asset, snapshot) == str(turn_id)]
        if preferred:
            assets = preferred
    if assets:
        asset_ids = {str(getattr(asset, 'id', '')) for asset in assets}
        result_assets = {item_id: asset_id for item_id, asset_id, _asset in _generation_links(snapshot)}
        nodes = _unique([item for item in _items(snapshot)
                         if asset_ids.intersection(_binding_asset_ids(item)) or
                         result_assets.get(str(getattr(item, 'id', ''))) in asset_ids])
        if len(assets) == 1 and len(nodes) == 1:
            return _resolved_node(nodes[0], snapshot, result)
        if len(assets) == 1 and not nodes:
            asset = assets[0]
            return {**result, 'status': 'materialize',
                    'assetId': str(getattr(asset, 'id', '')),
                    'kind': str(getattr(asset, 'kind', '')),
                    'action': 'materialize'}
        return {**result, 'status': 'ambiguous',
                'candidates': [*map(_asset_candidate, assets),
                               *(_node_candidate(node, _items(snapshot)) for node in nodes)]}
    return {**result, 'status': 'missing'}


_PROSE_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*\Z")
_CJK_CHARACTER = re.compile('[㐀-䶿一-鿿豈-﫿'
                            '぀-ヿ가-힯]')


def _known_titles(snapshot: Any) -> list[str]:
    titles: list[str] = []
    for item in _items(snapshot):
        title = str(getattr(item, 'title', '') or '')
        if title and title not in titles:
            titles.append(title)
    return titles


def _title_prefix_accepts(remainder: str) -> bool:
    if not remainder:
        return True
    first = remainder[0]
    if first in _MENTION_END_ANY:
        return True
    if first in _MENTION_END_AFTER_SPACE:
        return len(remainder) == 1 or remainder[1].isspace()
    if first.isspace():


        rest = _mention_base(remainder.strip())
        return bool(rest) and all(
            _PROSE_WORD.fullmatch(word) for word in rest.split())
    return bool(_CJK_CHARACTER.match(remainder))


def _resolve_title(name: str, snapshot: Any, result: dict) -> dict:




    titles = _known_titles(snapshot)
    prefixes = [title for title in titles if name.startswith(title)]
    if prefixes:
        title = max(prefixes, key=len)
        if _title_prefix_accepts(name[len(title):]):
            nodes = _unique([item for item in _items(snapshot)
                             if str(getattr(item, 'title', '')) == title])
            if len(nodes) == 1:
                return _resolved_node(nodes[0], snapshot, {**result, 'target': '@' + title})
            if len(nodes) > 1:
                return {**result, 'target': '@' + title, 'status': 'ambiguous',
                        'candidates': [_node_candidate(item, _items(snapshot)) for item in nodes]}






    base = _mention_base(name)
    if not base or base in titles:
        return {**result, 'status': 'missing'}
    return {**result, 'target': '@' + base, 'status': 'missing'}


def resolve_canvas_link(target: str, snapshot: Any, turn_id: str | None = None) -> dict:
    raw = str(target)
    result = {'target': raw}
    try:
        kind, value = _identity(raw)
        if kind == 'external':
            return {**result, 'status': 'external'}
        if kind == 'missing':
            return {**result, 'status': 'missing'}
        if kind == 'title':
            return _resolve_title(value, snapshot, result)
        if kind == 'project':
            project_id, node_id = value
            if project_id != _project_id(snapshot):
                return {**result, 'status': 'cross-project',
                        'projectId': project_id, 'nodeId': node_id}
            item = next((item for item in _items(snapshot)
                         if str(getattr(item, 'id', '')) == node_id), None)
            return _resolved_node(item, snapshot, result) if item is not None else {**result, 'status': 'missing'}
        if kind == 'node':
            item = next((item for item in _items(snapshot)
                         if str(getattr(item, 'id', '')) == value), None)
            return _resolved_node(item, snapshot, result) if item is not None else {**result, 'status': 'missing'}
        return _resolve_name(value, snapshot, turn_id, result)
    except Exception:


        return {**result, 'status': 'missing'}


def canvas_links_for_text(text: str, snapshot: Any, turn_id: str | None = None) -> list[dict]:
    result: list[dict] = []
    seen: set[str] = set()

    def add(target: str, *, preserve_target: bool = False) -> None:
        if target in seen:
            return
        seen.add(target)
        resolved = resolve_canvas_link(target, snapshot, turn_id)
        if resolved['status'] == 'external':
            return
        if preserve_target:



            resolved['target'] = target
        result.append(resolved)

    for target in link_targets(text):
        add(target, preserve_target=True)
    for target in _mention_targets(text):
        add(target)
    return result


def with_canvas_links(message: Mapping[str, Any], snapshot: Any,
                      turn_id: str | None = None) -> dict:
    value = dict(message)
    if value.get('role') != 'assistant':
        return value
    links = canvas_links_for_text(str(value.get('text', '')), snapshot, turn_id)
    if links:
        value['canvasLinks'] = links
    return value
