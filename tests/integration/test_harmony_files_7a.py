"""File boundaries use the original UI/commands on desktop and product Harmony hosts."""
from hashlib import sha256
import inspect

import pytest
from playwright.sync_api import expect

from tests.e2e.test_prompt_mentions import workbench as desktop_workbench
from tests.integration.test_harmony_canvas_5b import harmony_host, product_workbench
from tests.e2e import test_file_imports as originals
from tests.e2e.test_node_content import settle


@pytest.fixture(params=['desktop', 'harmony'])
def files_workbench(request, tmp_path):
    if request.param == 'desktop':
        return request.getfixturevalue('desktop_workbench'), tmp_path
    value = request.getfixturevalue('product_workbench')
    return value, request.getfixturevalue('harmony_host')[2].data


@pytest.mark.parametrize('scenario', [
    originals.test_picker_mixed_files_create_owned_nodes_and_library_content,
    originals.test_unsupported_and_corrupt_batch_creates_nothing_and_cleans_staging,
    originals.test_staging_locks_switching_and_duplicate_input_does_not_start_second_batch,
    originals.test_file_disappears_before_commit_rejects_whole_batch_and_original_receipt_is_stable,
], ids=lambda f: f.__name__)
def test_existing_import_boundaries(files_workbench, scenario):
    workbench, directory = files_workbench
    kwargs = {'workbench': workbench}
    if 'tmp_path' in inspect.signature(scenario).parameters:
        kwargs['tmp_path'] = directory
    scenario(**kwargs)


def test_owned_import_survives_source_deletion_and_same_file_reselection(files_workbench):
    (client, pid, page, errors), directory = files_workbench
    source = directory / '外部原件 中文.md'
    source.parent.mkdir(parents=True, exist_ok=True)
    body = '# 独立入库\n原文件删除后仍可读取。\n'.encode()
    source.write_bytes(body)
    before = client.snapshot(pid)
    # Dismissing the chooser is represented by an empty selection in Chromium;
    # actual system picker cancellation is part of device acceptance.
    originals.choose_files(page, [])
    assert client.snapshot(pid) == before
    with page.expect_response(originals.is_import) as first:
        page.get_by_label('批量导入素材', exact=True).set_input_files(str(source))
    receipt = first.value.json()
    assert receipt['outcome'] == 'applied'
    settle(page)
    source.unlink()
    item = receipt['location']['items'][0]
    owned = directory / 'projects' / pid / 'assets' / item['assetId']
    assert owned.read_bytes() == body
    page.reload(); settle(page)
    originals.open_library(page); originals.enter(page, before['project']['name'])
    originals.choose(page, item['assetId'])
    with page.expect_download() as exported:
        originals.library(page).get_by_role('button', name='下载', exact=True).click()
    assert sha256(exported.value.path().read_bytes()).digest() == sha256(body).digest()
    page.keyboard.press('Escape')
    source.write_bytes(body)
    with page.expect_response(originals.is_import) as second:
        page.get_by_label('批量导入素材', exact=True).set_input_files(str(source))
    assert second.value.json()['outcome'] == 'applied'
    settle(page)
    state = client.snapshot(pid)
    assert len(state['nodes']) == len(before['nodes']) + 2
    assert not errors


def test_lost_receipt_keeps_original_import_until_explicit_reconcile(files_workbench):
    (client, pid, page, errors), directory = files_workbench
    submissions, discards = [], []
    page.on('request', lambda r: discards.append(r.url)
            if r.method == 'DELETE' and '/uploads/' in r.url else None)
    def lose(route):
        command = route.request.post_data_json
        if command['command'] == 'nodes.import_files':
            submissions.append(command)
            route.fetch(); route.abort('failed')
        else:
            route.continue_()
    page.route('**/api/v1/commands', lose)
    originals.choose_files(page, [originals.file('回执待核对.txt', '正式内容'.encode())])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.unroute('**/api/v1/commands', lose)
    assert len(submissions) == 1 and not discards
    state = client.snapshot(pid)
    page.reload()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.get_by_role('button', name='核对结果', exact=True).click()
    settle(page)
    assert client.snapshot(pid) == state
    assert len(submissions) == 1 and not discards and not errors
