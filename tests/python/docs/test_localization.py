
import pytest
from types import SimpleNamespace

from opendirector.agent.decision_models import AnswerItemInput, QuestionItemModel, normalize_answers
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.projects import ProjectError
from opendirector_api.localization import (
    localized_error,
    localized_error_for_language,
    localized_pipeline_issue,
    wants_english,
)


pytestmark = pytest.mark.cpu


def request(language: str):
    return SimpleNamespace(headers={"accept-language": language})


def test_harness_admission_error_keeps_reverification_in_both_languages():
    original = 'Harness 环境已变化，请在设置中重新验证。'
    issue = ContractError.from_error(ProjectError(original, 409, code='harness_settings_changed')).issue
    assert issue.code == 'harness_settings_changed'
    assert localized_error(request('zh-CN'), chinese=issue.message, status=422, code=issue.code) == original
    english = localized_error(request('en-US'), chinese=issue.message, status=422, code=issue.code)
    assert 'Verify' in english and 'Settings' in english


@pytest.mark.parametrize('code', ['generation_submission_unknown', 'pipeline_submission_unknown'])
def test_pipeline_unknown_submission_can_switch_languages(code):
    chinese = '原任务是否已提交尚不明确，请先核对该任务。'
    english = 'The previous submission may still have completed. Check the original job before generating again.'
    issue = {'code': code, 'message': chinese}
    messages = {'zh-CN': chinese, 'en-US': english}
    for language in ('en-US', 'zh-CN', 'en-US'):
        assert localized_pipeline_issue(language, issue) == {
            'code': code, 'message': messages[language], 'localizedMessages': messages,
        }


def test_observation_errors_are_localized_by_code():
    from opendirector.domain.memory_errors import OBSERVATION_MESSAGES

    for code, (chinese, english) in OBSERVATION_MESSAGES.items():
        assert localized_error(request('zh-CN'), chinese=chinese, status=409, code=code) == chinese
        assert localized_error(request('en-US'), chinese=chinese, status=409, code=code) == english
        assert localized_error(request('en-US'), chinese='任意中文错误', status=409, code=code) == english


def test_decision_errors_are_localized_by_code():
    for code, chinese, english in [
        ('ask_mode_runtime_unsupported', '当前 Agent 运行时暂不支持询问模式。',
         'This Agent runtime does not support Ask mode. Choose a runtime that supports Ask mode.'),
        ('task_conversation_changed', '请切回任务所属对话后再继续。',
         'Switch back to the conversation that owns this task before continuing.'),
        ('task_waiting_input', '当前任务已有待回答的问题，请等待用户回答后再继续。',
         'This task already has an unanswered question. Wait for the answer before continuing.'),
        ('decision_answer_conflict', '该问题已在其他页面提交了不同答案，已展示当前保存的结果。',
         'A different answer was already submitted for this question. Review the saved answer before continuing.'),
        ('decision_version_invalidated', '该问题已失效。请查看当前任务状态后再继续。',
         'This question is no longer valid. Check the current task status before continuing.'),
        ('plan_revision_stale', '计划版本已变更，请按最新版本调整。',
         'This turn or plan revision is no longer current. Check the current task status before continuing.'),
        ('plan_revision_stale', '此回合已无权更新任务，请查看当前任务状态。',
         'This turn or plan revision is no longer current. Check the current task status before continuing.'),
        ('plan_confirmation_required', '当前计划不能调整。',
         'Check the current plan status and complete any required confirmation before continuing.'),
        ('plan_step_reexecution_required', '修订可能重做已执行的写入。请先确认要沿用或重做的步骤。',
         'The adjusted plan may repeat a change. Confirm which completed steps to keep or run again before adjusting the plan.'),
        ('continuation_status_unknown', '原操作状态待核对，暂不能执行新版计划。',
         'The last result is unconfirmed. Check it before running the adjusted plan.'),
    ]:
        assert localized_error(request('zh-CN'), chinese=chinese, status=409, code=code) == chinese
        assert localized_error(request('en-US'), chinese=chinese, status=409, code=code) == english


def test_execution_errors_are_localized_by_code():
    for status, code, chinese, english in [
        (409, 'decision_not_answered', '当前问题尚未保存答案，无法接续。',
         'Submit an answer to this question before resuming the task.'),
        (409, 'plan_missing', '当前任务尚无可确认的计划版本。',
         'The task has no plan to confirm. Save the plan first.'),
        (422, 'plan_step_kind_mismatch', '只有检查步骤可以登记检查结果。',
         'Only check steps can record a check result.'),
        (409, 'continuation_resume_failed', '接续启动失败。',
         'The assistant could not continue. Retry using the saved answer.'),
        (409, 'continuation_plan_missing', '接续没有保存新版计划。',
         'The assistant did not save an updated plan. Retry using the saved answer.'),
    ]:
        assert localized_error(request('zh-CN'), chinese=chinese, status=status, code=code) == chinese
        assert localized_error(request('en-US'), chinese=chinese, status=status, code=code) == english


def test_edit_handoff_errors_have_english_copy():
    from opendirector_api.localization import ENGLISH_BY_CODE

    for code, chinese, english in [
        ('edit_handoff_in_progress', '另一个窗口正在申请编辑权，请稍后重试。',
         'Another window is already waiting to take over editing. Try again shortly.'),
        ('edit_handoff_missing', '编辑交接请求不存在或已过期。',
         'This edit handoff request no longer exists or has expired. Try again.'),
        ('edit_handoff_forbidden', '只有原编辑窗口可以确认交接。',
         'This edit handoff request belongs to another window.'),
    ]:
        assert ENGLISH_BY_CODE[code] == english
        assert localized_error(request('zh-CN'), chinese=chinese, status=409, code=code) == chinese
        assert localized_error(request('en-US'), chinese=chinese, status=409, code=code) == english


def test_blank_custom_answer_validation_is_localized():
    question = QuestionItemModel(
        id='duration', question='How long?',
        options=[{'id': '8s', 'label': '8 seconds', 'impact': 'Standard pace'}],
    )
    with pytest.raises(ProjectError) as caught:
        normalize_answers([question.model_dump()], [
            AnswerItemInput(questionId=question.id, source='custom', customText=' '),
        ])
    error = caught.value
    assert (error.status, error.code) == (422, 'decision_answer_invalid')
    assert localized_error(request('zh-CN'), chinese=str(error), status=error.status, code=error.code) == '自定义回答不能为空。'
    assert localized_error(request('en-US'), chinese=str(error), status=error.status, code=error.code) == (
        'Answer every required question and submit at most one answer per current question. '
        'Choose from the available options or enter nonblank custom text.'
    )


def test_capability_messages_preserve_the_specific_input_failure():
    cases = [
        ('capability_unavailable', '该模型不支持文字回复。', 'This model does not support text replies.'),
        ('capability_unavailable', '请添加图片。', 'Add images.'),
        ('capability_unavailable', '服务未开放图片编辑。', 'The service has not enabled image editing.'),
        ('image_input_count', '最多支持 4 张图片，当前为 5 张。', 'Up to 4 images; 5 added.'),
        ('tool_source_count', '该工具需要 2 张来源图片。', 'This tool requires 2 source images.'),
        ('image_input_mask', '选区与图片的尺寸不一致。', 'The selection and image dimensions must match.'),
    ]
    for code, chinese, english in cases:
        assert localized_error(request('en-US'), chinese=chinese, status=422, code=code) == english
        assert localized_error(request('zh-CN'), chinese=chinese, status=422, code=code) == chinese


def test_model_list_failure_keeps_status_url_and_cause() -> None:
    chinese = '读取模型列表失败（HTTP 401，GET https://api.minimax.cn/v1/models）：密钥无效、已过期或无权访问该地址；未修改配置。'
    english = localized_error_for_language(
        'en-US', chinese=chinese, status=400, code='model_list_http_error'
    )
    assert english == (
        'Could not load the model list (HTTP 401, GET https://api.minimax.cn/v1/models): '
        'the key is invalid, expired, or not allowed for this address. Nothing was changed.'
    )
    assert localized_error_for_language(
        'zh-CN', chinese=chinese, status=400, code='model_list_http_error'
    ) == chinese
    missing_endpoint = localized_error_for_language(
        'en-US',
        chinese='读取模型列表失败（HTTP 404，GET https://api.example/v1/models）：该地址没有 /models 接口；未修改配置。',
        status=400,
        code='model_list_http_error',
    )
    assert 'no /models endpoint' in missing_endpoint


def test_a_side_artifact_is_refused_in_the_interface_language():
    check_a_side_artifact_is_refused_in_the_interface_language()
    check_a_video_reference_is_refused_in_the_interface_language()
    check_a_delete_in_flight_is_reported_in_the_interface_language()


def check_a_side_artifact_is_refused_in_the_interface_language():
    for code, chinese, english in [
        ('result_not_adoptable', '附加产物（音轨、字幕）不能替代主结果采用。',
         'A side artifact such as an audio track or subtitle cannot replace the adopted result. '
         'Generate again or adopt the primary output.'),
        ('result_not_rejectable', '附加产物（音轨、字幕）不能单独否决。',
         'A side artifact (audio track or subtitle) cannot be rejected on its own.'),
    ]:
        assert localized_error(request('en-US'), chinese=chinese, status=422, code=code) == english
        assert localized_error(request('zh-CN'), chinese=chinese, status=422, code=code) == chinese


def check_a_video_reference_is_refused_in_the_interface_language():
    for code, chinese, english in [
        ('audio_reference_video', '参考视频需为 MP4 或 MOV，时长 4 秒至 6 分钟。',
         'A video reference must be MP4 or MOV, 4 seconds to 6 minutes.'),
        ('audio_dubbing_video', '翻配视频需为 MP4，时长 4 秒至 6 分钟。',
         'A dubbing source must be an MP4 clip of 4 seconds to 6 minutes.'),
        ('audio_dubbing_source', '翻配需要引用一段视频。',
         'Dubbing needs a connected video or a public video link Ark can fetch.'),
        ('audio_video_source', '公开视频链接只用于 Seed Audio。',
         'A public video link is only supported by Seed Audio.'),
        ('audio_video_link_duration', '视频链接需为 4 秒至 6 分钟的视频。',
         'The video link must point to a 4-second to 6-minute video.'),
        ('audio_separation_video', '分轨只接收一段音频，不支持视频。',
         'Track separation takes one audio input and no video.'),
    ]:
        assert localized_error(request('en-US'), chinese=chinese, status=422, code=code) == english
        assert localized_error(request('zh-CN'), chinese=chinese, status=422, code=code) == chinese


def test_seed_audio_storage_errors_have_english_copy():
    check_seed_audio_storage_errors_have_english_copy()
    check_matting_error_codes_remain_localized_when_backend_copy_changes()
    check_structure_reference_error_codes_have_english_copy()
    check_blockout_error_codes_have_english_copy()


def check_seed_audio_storage_errors_have_english_copy():
    for code, expected in [
        ('seed_audio_storage', 'Configure the model account object storage'),
        ('seed_audio_storage_rejected', 'Object storage rejected the upload'),
        ('seed_audio_storage_timeout', 'upload timed out'),
        ('seed_audio_storage_unreachable', 'could not be reached'),
    ]:
        assert expected in localized_error(request('en-US'), chinese='更新后的中文', status=502, code=code)
        assert localized_error(request('zh-CN'), chinese='更新后的中文', status=502, code=code) == '更新后的中文'


def test_accept_language_uses_the_primary_language() -> None:
    assert wants_english(request("zh-CN,zh;q=0.9")) is False
    assert wants_english(request("zh-Hant")) is False
    assert wants_english(request("en-US,en;q=0.9")) is True
    assert wants_english(request("ja-JP")) is True
    assert wants_english(request("")) is False


def check_matting_error_codes_remain_localized_when_backend_copy_changes() -> None:
    for code, expected in [
        ('tool_concept_translation', 'short English subject description'),
        ('tool_no_video_match', 'not found in the video'),
    ]:
        assert expected in localized_error(request('en-US'), chinese='更新后的中文', status=422, code=code)
        assert localized_error(request('zh-CN'), chinese='更新后的中文', status=422, code=code) == '更新后的中文'


def check_structure_reference_error_codes_have_english_copy() -> None:
    for code, expected in [
        ('tool_structure_reference_duration', 'no longer than 30 seconds'),
        ('tool_structure_reference_frames', 'at most 2048 frames'),
        ('tool_structure_reference_misaligned', 'different number of frames than the video'),
    ]:
        assert expected in localized_error(request('en-US'), chinese='更新后的中文', status=422, code=code)
        assert localized_error(request('zh-CN'), chinese='更新后的中文', status=422, code=code) == '更新后的中文'


def check_blockout_error_codes_have_english_copy() -> None:
    for code, expected in [
        ('tool_blockout_duration', 'no longer than 30 seconds'),
        ('tool_blockout_frames', 'at most 2048 frames'),
        ('tool_blockout_misaligned', 'cannot be aligned'),
        ('tool_blockout_people', 'at most 8,192 person-frames'),
    ]:
        assert expected in localized_error(request('en-US'), chinese='更新后的中文', status=422, code=code)
        assert localized_error(request('zh-CN'), chinese='更新后的中文', status=422, code=code) == '更新后的中文'


def test_chinese_and_english_messages_do_not_mix() -> None:
    assert (
        localized_error(
            request("zh-CN"), chinese="项目存储正忙", status=409, code="storage_busy"
        )
        == "项目存储正忙"
    )
    assert (
        localized_error(
            request("en-US"), chinese="项目存储正忙", status=409, code="storage_busy"
        )
        == "Project storage is busy. Try again shortly."
    )


def test_specific_code_wins_and_generic_code_falls_back_to_status():
    check_specific_code_wins_and_generic_code_falls_back_to_status()
    check_size_and_timeout_statuses_are_more_specific_than_generic_codes()


def check_specific_code_wins_and_generic_code_falls_back_to_status() -> None:
    assert localized_error(
        request("en-US"), chinese="中文", status=422, code="invalid_input"
    ).startswith("The request is invalid")
    assert (
        localized_error(
            request("en-US"), chinese="中文", status=502, code="operation_rejected"
        )
        == "The upstream service failed. Check its configuration and try again."
    )
    assert (
        localized_error(request("en-US"), chinese="中文", status=404, code="unknown")
        == "The requested item no longer exists."
    )


def check_size_and_timeout_statuses_are_more_specific_than_generic_codes() -> None:
    assert (
        localized_error(
            request("en-US"), chinese="中文", status=413, code="invalid_input"
        )
        == "The file or request is too large."
    )
    assert (
        localized_error(
            request("en-US"), chinese="中文", status=504, code="operation_rejected"
        )
        == "The upstream service timed out. Check the service and try again."
    )


def test_command_conflict_and_missing_receipt_localize_in_both_languages() -> None:
    en_conflict = localized_error(request("en-US"), chinese="工具调用标识被用于不同输入。", status=409, code="command_conflict")
    assert "operation ID" in en_conflict and "original receipt" in en_conflict
    assert localized_error(request("zh-CN"), chinese="工具调用标识被用于不同输入。", status=409, code="command_conflict") == "工具调用标识被用于不同输入。"
    en_dup_project = localized_error(request("en-US"), chinese="该工程标识已经使用。", status=409, code="command_conflict")
    assert en_dup_project == "This project ID is already in use."
    assert localized_error(request("zh-CN"), chinese="该工程标识已经使用。", status=409, code="command_conflict") == "该工程标识已经使用。"
    en_missing = localized_error(request("en-US"), chinese="没有该命令的已提交回执。", status=404, code="missing_receipt")
    assert "No committed receipt" in en_missing
    assert localized_error(request("zh-CN"), chinese="没有该命令的已提交回执。", status=404, code="missing_receipt") == "没有该命令的已提交回执。"


def check_a_delete_in_flight_is_reported_in_the_interface_language() -> None:
    chinese = '这条对话正在删除，请稍后重试。'
    assert localized_error(request('zh-CN'), chinese=chinese, status=409) == chinese
    assert (
        localized_error(request('en-US'), chinese=chinese, status=409)
        == 'This conversation is being deleted. Try again in a moment.'
    )
    generating = '对话正在生成，请稍后重试。'
    assert localized_error(request('zh-CN'), chinese=generating, status=409) == generating
    assert (
        localized_error(request('en-US'), chinese=generating, status=409)
        == 'This conversation is still generating. Try again after it stops.'
    )


def test_streaming_and_background_jobs_use_the_same_language_rule() -> None:
    assert (
        localized_error_for_language(
            "zh-CN", chinese="Agent 执行失败。", status=500
        )
        == "Agent 执行失败。"
    )
    assert (
        localized_error_for_language(
            "en-US", chinese="Agent 执行失败。", status=500
        )
        == "The local service hit an unexpected error. Check the terminal for details."
    )
    assert (
        localized_error_for_language(
            "en-US", chinese="引用素材不属于当前工程。", status=409,
            code="operation_rejected",
        )
        == "The item changed or is busy. Reload it and try again."
    )


def test_another_window_is_not_reported_as_busy_storage() -> None:
    chinese = "该项目正在其他窗口中打开，请先关闭后再试。"
    assert localized_error(request("zh-CN"), chinese=chinese, status=409, code="project_open_elsewhere") == chinese
    english = localized_error(request("en-US"), chinese=chinese, status=409, code="project_open_elsewhere")
    assert "another window" in english and "busy" not in english


@pytest.mark.parametrize('code, chinese, english', [
    ('library_index_invalid', '库索引格式无效。',
     'The library index is damaged or incomplete. Original files were kept. Restore the index and try again.'),
    ('library_index_missing', '库索引缺失，无法确认素材引用。',
     'The library index is missing. Original files were kept. Restore the index and try again.'),
])
def test_library_index_errors_are_localized(code, chinese, english):
    assert localized_error(request('zh-CN'), chinese=chinese, status=409, code=code) == chinese
    message = localized_error(request('en-US'), chinese=chinese, status=409, code=code)
    assert message == english
    assert message != 'Project storage is busy. Try again shortly.'
    assert localized_error_for_language('en-US', chinese=chinese, status=409, code=code) == english


def test_community_locale_fingerprints_and_fallbacks():
    from opendirector_api.community_i18n import (
        clear_community_locales,
        direction_for_locale,
        locale_for_language,
        register_community_locale,
        source_fingerprint,
        unregister_community_locale,
    )
    from opendirector_api.localization import ENGLISH_BY_CODE, localized_decision_record

    assert source_fingerprint('Hello {name}') == '80018fa4ae83dda7'
    assert source_fingerprint({'one': '1 {count}', 'other': '{count} items'}) == 'cec33224793906ba'

    codes = ['storage_busy', 'folder_changed', 'motion_provider_quota', 'folder_unavailable', 'generation_submission_unknown']
    source = {code: ENGLISH_BY_CODE[code] for code in codes}
    messages = {
        'storage_busy': 'تخزين مشغول',
        'folder_changed': 'رسالة قديمة',
        'motion_provider_quota': 'حصة قديمة',
        'generation_submission_unknown': 'حالة إرسال غير مؤكدة',
    }
    fingerprints = {
        'storage_busy': source_fingerprint(source['storage_busy']),
        'folder_changed': 'stale',
        'motion_provider_quota': 'stale',
        'generation_submission_unknown': source_fingerprint(source['generation_submission_unknown']),
    }
    from opendirector.domain.creation.contract_messages import CONTRACT_MESSAGES
    from opendirector.domain.library.url_import import URL_IMPORT_MESSAGES
    from opendirector.domain.memory_errors import OBSERVATION_MESSAGES
    from opendirector.domain.timeline_errors import TIMELINE_MESSAGES
    clear_community_locales()
    register_community_locale(
        'ar-EG',
        direction='rtl',
        messages=messages,
        source_fingerprints=fingerprints,
    )
    try:
        assert locale_for_language('ar-EG') == 'ar-EG'
        assert locale_for_language('ar') == 'ar-EG'
        assert direction_for_locale('ar-EG') == 'rtl'
        assert localized_error_for_language(
            'ar-EG', chinese='项目存储正忙', status=409, code='storage_busy'
        ) == 'تخزين مشغول'
        assert localized_error_for_language(
            'ar-EG', chinese='已切换文件夹', status=400, code='folder_changed'
        ) == 'رسالة قديمة'
        assert localized_error_for_language(
            'ar-EG', chinese='任意', status=502, code='motion_provider_quota'
        ) == ENGLISH_BY_CODE['motion_provider_quota']
        assert localized_error_for_language(
            'ar-EG', chinese='任意', status=400, code='folder_unavailable'
        ) == ENGLISH_BY_CODE['folder_unavailable']
        assert localized_error_for_language(
            'zh-CN', chinese='项目存储正忙', status=409, code='storage_busy'
        ) == '项目存储正忙'
        issue = {'code': 'generation_submission_unknown', 'message': '原任务是否已提交尚不明确，请先核对该任务。'}
        localized = localized_pipeline_issue('ar-EG', issue)
        assert localized['message'] == 'حالة إرسال غير مؤكدة'
        assert localized['localizedMessages']['ar-EG'] == 'حالة إرسال غير مؤكدة'
        assert localized['localizedMessages']['en-US'] == ENGLISH_BY_CODE['generation_submission_unknown']
        assert localized_pipeline_issue('zh-CN', issue)['localizedMessages'] == {
            'zh-CN': issue['message'],
            'en-US': ENGLISH_BY_CODE['generation_submission_unknown'],
        }
        assert localized_error_for_language(
            'ar-EG', chinese='字体文件不能超过 32 MiB。', status=400, code='timeline_font_too_large'
        ) == TIMELINE_MESSAGES['timeline_font_too_large'][1]
        assert localized_error_for_language(
            'ar-EG', chinese='缺少当前会话上下文，无法记录媒体观察。', status=422,
            code='observation_context_missing',
        ) == OBSERVATION_MESSAGES['observation_context_missing'][1]
        assert localized_error_for_language(
            'ar-EG', chinese='不能从本机或局域网地址下载视频。', status=400, code='url_import_private'
        ) == URL_IMPORT_MESSAGES['url_import_private'][1]
        assert localized_error_for_language(
            'ar-EG', chinese=CONTRACT_MESSAGES['preview_expired'][0], status=409, code='preview_expired'
        ) == ENGLISH_BY_CODE['preview_expired']
        storyboard_limit = localized_error_for_language(
            'ar-EG', chinese=CONTRACT_MESSAGES['storyboard_limit'][0], status=422,
            code='storyboard_limit',
        )
        assert storyboard_limit == 'The request could not be applied to the current project state.'

        register_community_locale(
            'zh-TW',
            direction='ltr',
            messages={'storage_busy': '專案儲存空間忙碌'},
            source_fingerprints={'storage_busy': source_fingerprint(source['storage_busy'])},
        )
        assert locale_for_language('zh-CN') == 'zh-CN'
        assert locale_for_language('zh-TW') == 'zh-TW'
        assert locale_for_language('zh-Hant') == 'zh-CN'
        assert localized_error_for_language(
            'zh-TW', chinese='项目存储正忙', status=409, code='storage_busy'
        ) == '專案儲存空間忙碌'
        decision = localized_decision_record(
            {'errorCode': 'continuation_resume_failed', 'error': '接续启动失败'},
            'zh-TW',
        )
        assert decision['error'] == ENGLISH_BY_CODE['continuation_resume_failed']
        unregister_community_locale('zh-TW')

        register_community_locale(
            'en-GB',
            direction='ltr',
            messages={},
            source_fingerprints={},
        )
        assert locale_for_language('en-US') == 'en-US'
        assert locale_for_language('en-GB') == 'en-GB'
        assert locale_for_language('en-AU') == 'en-US'
        assert localized_error_for_language(
            'en-US', chinese='项目存储正忙', status=409, code='storage_busy'
        ) == source['storage_busy']
        unregister_community_locale('en-GB')
    finally:
        unregister_community_locale('ar-EG')
        unregister_community_locale('zh-TW')
        unregister_community_locale('en-GB')
    assert locale_for_language('ar-EG') == 'en-US'
    assert direction_for_locale('ar-EG') == 'ltr'


def test_community_locale_same_primary_selection_is_sorted_and_order_independent(tmp_path, monkeypatch):
    import opendirector_api.community_i18n as community_i18n
    from opendirector_api.community_i18n import (
        clear_community_locales,
        locale_for_language,
        register_community_locale,
    )

    expected = {
        'fr-BE': 'fr-CA',
        'fr': 'fr-CA',
        'fr-CA': 'fr-CA',
        'fr-CA,fr;q=0.9': 'fr-CA',
        'fr-FR': 'fr-FR',
        'fr_CA': 'fr-CA',
        'en-US': 'en-US',
        'en-AU': 'en-US',
        'zh-Hant': 'zh-CN',
    }
    try:
        for order in (('fr-FR', 'fr-CA'), ('fr-CA', 'fr-FR')):
            clear_community_locales()
            for locale in order:
                register_community_locale(
                    locale, direction='ltr', messages={}, source_fingerprints={}
                )
            for language, locale in expected.items():
                assert locale_for_language(language) == locale, f'{order}: {language}'

        locales_dir = tmp_path / 'community_locales'
        locales_dir.mkdir()
        module_path = tmp_path / 'community_i18n.py'
        monkeypatch.setattr(community_i18n, '__file__', str(module_path))
        for filenames in (
            {'a-community.json': 'fr-FR', 'z-community.json': 'fr-CA'},
            {'a-community.json': 'fr-CA', 'z-community.json': 'fr-FR'},
        ):
            for filename in locales_dir.glob('*.json'):
                filename.unlink()
            for filename, locale in filenames.items():
                (locales_dir / filename).write_text(
                    '{"locale": "%s", "direction": "ltr", "messages": {}}' % locale,
                    encoding='utf-8',
                )
            clear_community_locales()
            community_i18n._load_builtin_locales()
            for language, locale in expected.items():
                assert locale_for_language(language) == locale, f'{filenames}: {language}'
    finally:
        clear_community_locales()


def test_community_validation_checks_placeholders_and_plural_forms():
    from opendirector_api.community_i18n import (
        validate_community_locale,
        validate_message_entry,
    )

    assert validate_message_entry('Hello {name}', 'مرحبا {nom}', 'ar-EG')
    assert validate_message_entry('Hello {name}', 'مرحبا {{name}}', 'ar-EG')
    plural_source = {'one': '{count} item', 'other': '{count} items'}
    plural_translation = {
        'zero': 'لا عناصر',
        'one': '{count} عنصر',
        'two': '{count} عنصران',
        'few': '{count} عناصر',
        'other': '{count} عنصر',
    }
    problems = validate_message_entry(plural_source, plural_translation, 'ar-EG')
    assert any('missing plural form "many"' in problem for problem in problems)
    result = validate_community_locale(
        'ar-EG',
        {'greeting': 'Hello {name}', 'items': plural_source},
        {'greeting': 'مرحبا {name}'},
        {'greeting': 'stale'},
    )
    assert result['missing'] == ['items']
    assert result['outdated'] == ['greeting']
    assert result['problems'] == []


def test_community_validation_stale_changes_retired_keys_and_plural_selection():
    from opendirector_api.community_i18n import (
        render_message,
        source_fingerprint,
        validate_community_locale,
    )

    source = {
        'greeting': 'Hello {name}',
        'items': {'one': '{count} item', 'other': '{count} items'},
        'removed': 'Old message',
    }
    arabic_plural = {
        'zero': 'لا عناصر',
        'one': '{count} عنصر',
        'two': '{count} عنصران',
        'few': '{count} عناصر',
        'many': '{count} عنصراً',
        'other': '{count} عنصر',
    }
    catalog = {
        'greeting': 'مرحبا {nom}',
        'items': arabic_plural,
        'old_key': 'قديم',
    }
    result = validate_community_locale(
        'ar-EG',
        source,
        catalog,
        {'greeting': 'stale', 'items': source_fingerprint(source['items']), 'old_key': 'stale'},
    )
    assert result['problems'] == []
    assert result['outdated'] == ['greeting']
    assert result['retired'] == ['old_key']
    assert result['missing'] == ['removed']
    current = validate_community_locale(
        'ar-EG',
        source,
        catalog,
        {
            'greeting': source_fingerprint(source['greeting']),
            'items': source_fingerprint(source['items']),
            'old_key': 'stale',
        },
    )
    assert any('greeting: placeholders are' in problem for problem in current['problems'])
    malformed = validate_community_locale(
        'ar-EG',
        source,
        {'greeting': 'مرحبا {{name}}', 'items': {'one': '{count} عنصر'}},
        {'greeting': 'stale', 'items': 'stale'},
    )
    assert any('unsupported brace syntax' in problem for problem in malformed['problems'])
    assert any('missing plural form "many"' in problem for problem in malformed['problems'])

    ar = {
        'zero': 'لا شيء {count}',
        'one': 'واحد {count}',
        'two': 'اثنان {count}',
        'few': 'قليل {count}',
        'many': 'كثير {count}',
        'other': 'آخر {count}',
    }
    assert render_message(ar, 'ar-EG', {'count': 0}) == 'لا شيء 0'
    assert render_message(ar, 'ar-EG', {'count': 1}) == 'واحد 1'
    assert render_message(ar, 'ar-EG', {'count': 2}) == 'اثنان 2'
    assert render_message(ar, 'ar-EG', {'count': 3}) == 'قليل 3'
    assert render_message(ar, 'ar-EG', {'count': 11}) == 'كثير 11'
    assert render_message(ar, 'ar-EG', {'count': 100}) == 'آخر 100'
    french = {'one': 'un {count}', 'many': 'million {count}', 'other': 'autres {count}'}
    assert render_message(french, 'fr-FR', {'count': 0}) == 'un 0'
    assert render_message(french, 'fr-FR', {'count': 2}) == 'autres 2'
    assert render_message(french, 'fr-FR', {'count': 1000000}) == 'million 1000000'
    english = {'one': '{count} call', 'other': '{count} calls'}
    assert render_message(english, 'en-US', {'count': 1}) == '1 call'
    assert render_message(english, 'en-US', {'count': 2}) == '2 calls'

    from opendirector_api.community_i18n import (
        register_community_locale,
        resolve_community_entry,
    )
    register_community_locale(
        'ar-EG',
        direction='rtl',
        messages={'storage_busy': 'تخزين {slot}', 'folder_changed': {'one': 'واحد', 'other': 'آخر'}},
        source_fingerprints={'storage_busy': 'stale', 'folder_changed': 'stale'},
    )
    try:
        assert resolve_community_entry(
            'ar-EG', 'storage_busy', 'Project storage is busy. Try again shortly.'
        ) is None
        assert resolve_community_entry(
            'ar-EG', 'folder_changed', 'Folder selection changed. Restart and try again.'
        ) is None
    finally:
        from opendirector_api.community_i18n import unregister_community_locale
        unregister_community_locale('ar-EG')


def test_community_api_source_catalog_matches_runtime_resolution():
    from opendirector_api.community_i18n import (
        clear_community_locales,
        register_community_locale,
        source_fingerprint,
        unregister_community_locale,
        validate_community_locale,
    )
    from opendirector_api.localization import (
        ENGLISH_BY_CODE,
        english_source_catalog,
        localized_error_for_language,
    )
    from opendirector.domain.creation.contract_messages import (
        CONTRACT_MESSAGES,
        contract_text,
    )

    source = english_source_catalog()
    assert source['session_expired'] == ENGLISH_BY_CODE['session_expired']
    assert source['preview_expired'] == ENGLISH_BY_CODE['preview_expired']
    assert source['revision_conflict'] == ENGLISH_BY_CODE['revision_conflict']
    assert '{current}' not in source['revision_conflict']
    assert 'motion_source_limit' not in source
    assert 'motion_theme_fields' not in source

    messages = {
        'session_expired': 'انتهت الجلسة',
        'preview_expired': 'انتهت المعاينة',
        'storyboard_save': 'احفظ المسودة',
        'revision_conflict': 'تغير العنصر',
        'motion_source_limit': 'الحركة {section} تتجاوز {limit} ({size})',
    }
    fingerprints = {
        key: source_fingerprint(source[key])
        for key in ('session_expired', 'preview_expired', 'storyboard_save', 'revision_conflict')
    }
    clear_community_locales()
    register_community_locale(
        'ar-EG',
        direction='rtl',
        messages=messages,
        source_fingerprints=fingerprints,
    )
    try:
        for code, status in (
            ('session_expired', 409),
            ('preview_expired', 409),
            ('storyboard_save', 422),
        ):
            assert localized_error_for_language(
                'ar-EG', chinese=CONTRACT_MESSAGES[code][0], status=status, code=code
            ) == messages[code]
            assert localized_error_for_language(
                'ar-EG', chinese=contract_text(code), status=status, code=code
            ) == messages[code]

        assert localized_error_for_language(
            'ar-EG',
            chinese=CONTRACT_MESSAGES['revision_conflict'][0],
            status=409,
            code='revision_conflict',
        ) == messages['revision_conflict']
        formatted_conflict = contract_text('revision_conflict', current=2, expected=1)
        assert localized_error_for_language(
            'ar-EG', chinese=formatted_conflict, status=409, code='revision_conflict'
        ) == formatted_conflict

        formatted_limit = contract_text(
            'motion_source_limit', section='intro', limit=10, size=12
        )
        assert localized_error_for_language(
            'ar-EG',
            chinese=CONTRACT_MESSAGES['motion_source_limit'][0],
            status=422,
            code='motion_source_limit',
        ) == 'The request could not be applied to the current project state.'
        assert localized_error_for_language(
            'ar-EG', chinese=formatted_limit, status=422, code='motion_source_limit'
        ) == formatted_limit
        assert validate_community_locale('ar-EG', source, messages, fingerprints)['retired'] == [
            'motion_source_limit'
        ]
    finally:
        unregister_community_locale('ar-EG')
        clear_community_locales()
