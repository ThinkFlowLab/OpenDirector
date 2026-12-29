from uuid import uuid4, uuid5

import pytest
from drama_fixtures import (
    import_project_file,
    make_shot,
    one_scene,
)
from opendirector.domain.creation.base import digest
from opendirector.domain.creation.drama_script import estimate_dialogue_duration_ms
from opendirector.domain.creation.drama_canvas_projector import prepare_storyboard
from test_creation_canvas_service import make_project_case

pytestmark = pytest.mark.cpu


def test_text_only_backward_compatibility_and_timing_warnings(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    script_asset = import_project_file(
        store, pid, session, 'ep01.md',
        '# 雨夜重逢\n第一场 天台\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？\n'.encode('utf-8'),
    )

    legacy_plan = one_scene(
        '雨夜重逢', '第一场 天台',
        overview='天台对峙开场。',
        shots=(
            make_shot(
                '01', 2000,
                '画面：雨水顺着伞骨滑落\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？',
                script_asset.id, 'L3',
            ),
            make_shot(
                '02', 1500,
                'Visual: Close-up on pocket watch.\n'
                'Gu Shen: Nobody leaves this rooftop tonight until every secret is finally laid bare on the table.',
                script_asset.id, 'L2',
            ),
        ),
    )

    snapshot_before = store.snapshot(pid)
    direct_batch, direct_preview = prepare_storyboard(snapshot_before, legacy_plan)
    assert store.snapshot(pid) == snapshot_before
    assert direct_preview['version'] == str(uuid5(pid, digest(direct_batch)))
    assert 'mode' not in direct_preview

    warnings = direct_preview['timingWarnings']
    assert len(warnings) == 2
    assert warnings[0]['shotIndex'] == 1 and warnings[0]['recommendedDurationMs'] > 2000
    assert warnings[0]['estimatedDurationMs'] == estimate_dialogue_duration_ms(
        '你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？'
    )
    assert warnings[1]['shotIndex'] == 2 and warnings[1]['recommendedDurationMs'] > 1500

@pytest.mark.parametrize(('first', 'second'), [
    (None, 'shot_001_01'),
    ('k' * 96 + '_alpha', 'k' * 96 + '_beta'),
])
def test_shot_key_collisions_after_defaulting_or_truncation(first, second):
    source = uuid4()
    with pytest.raises(ValueError, match='shotKey'):
        one_scene('Collision', 'A', overview='Test', shots=(
            make_shot('01', 2000, 'A', source, 'L1', shotKey=first),
            make_shot('02', 2000, 'B', source, 'L2', shotKey=second),
        ))



def test_packed_shot_ids_are_preserved_when_too_long_for_canvas_tags(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'source.md', b'A tide approaches.')
    keys = [str(uuid4()) for _ in range(3)]
    shots = tuple(make_shot(k, 2500, 'The tide rises.', src.id, 'L1', shotKey=k, beatGroupId='a') for k in keys)
    plan = one_scene('Tide', 'Beach', shots=shots, overview='On the shore.')
    batch, preview = prepare_storyboard(store.snapshot(pid), plan, mode='progressive_workflow')
    clip, = preview['clipPlans']
    assert clip['subShotKeys'] == clip['subShotNumbers'] == keys
    image, = (op.payload.item for op in batch.payload.operations if op.type == 'canvas.createGeneration')
    assert 'drama-packed:1' in image.tags
    assert not any(tag.startswith(('drama-subshots:', 'drama-subshot-nums:')) for tag in image.tags)
