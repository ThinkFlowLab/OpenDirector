from threading import Lock

_TARGETS = ('itemId', 'publishItemId', 'originItemId', 'sourceItemId', 'groupId', 'specId', 'editorId', 'jobId',
            'referenceId', 'assetId', 'sourceAssetId', 'objectId')
_NESTED_TARGETS = (('item', 'id'), ('spec', 'id'), ('document', 'id'), ('reference', 'targetSpecId'))
_TARGET_LISTS = ('items', 'objectIds', 'specIds', 'assetIds')
_ASSET_PATH = 'asset:'
MAX_NAME = 200


def target_ids(tool, arguments):
    if not isinstance(arguments, dict):
        return []
    values = arguments.get('payload') if tool == 'execute_command' else arguments
    if not isinstance(values, dict):
        return []
    if arguments.get('type') == 'artifact.publish':
        return []
    found = [values.get(field) for field in _TARGETS]
    found += [values[outer].get(field) for outer, field in _NESTED_TARGETS if isinstance(values.get(outer), dict)]
    for field in _TARGET_LISTS:
        entries = values.get(field)
        if isinstance(entries, list) and len(entries) == 1:
            entry = entries[0]
            found.append(entry.get('itemId') if isinstance(entry, dict) else entry)
    path = values.get('path')
    if tool == 'read' and isinstance(path, str) and path.startswith(_ASSET_PATH):
        found.append(path.removeprefix(_ASSET_PATH))
    return [value for value in found if isinstance(value, str) and value]


def object_names(snapshot):
    names = {}

    def add(identity, title):
        title = ' '.join(title.split())[:MAX_NAME]
        names[identity] = title if names.get(identity, title) == title else ''

    for item in snapshot.canvasItems:
        add(item.id, item.title)
        binding = item.binding
        if binding.role in {'generation', 'editor'}:
            add(binding.objectRef.id, item.title)
        elif binding.role == 'empty' and binding.draftSpec is not None:
            add(binding.draftSpec.id, item.title)
        for editor in getattr(item, 'editors', ()):
            add(editor.id, item.title)
    for asset in snapshot.assets:
        add(asset.id, asset.name)
    for job in snapshot.jobs:
        add(job.id, names.get(job.originItemId, names.get(job.inputSnapshot.spec.id, '')))
    for reference in snapshot.references:
        add(reference.id, names.get(reference.targetSpecId, ''))
    return {str(identity): title for identity, title in names.items()}


class CallTargets:
    def __init__(self, projects, project_id):
        self.projects, self.project_id = projects, project_id
        self.head, self.names, self.lock = None, {}, Lock()

    def name(self, tool, arguments):
        targets = target_ids(tool, arguments)
        if not targets:
            return None
        with self.lock:
            head, snapshot = self.projects.snapshot_if_changed(self.project_id, self.head)
            if snapshot is not None:
                self.head, self.names = head, object_names(snapshot)
            return next((self.names[target] for target in targets if target in self.names), None)
