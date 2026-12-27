
import pytest
from types import SimpleNamespace

from opendirector.agent.decision_models import AnswerItemInput, QuestionItemModel, normalize_answers
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.projects import ProjectError
from opendirector.domain.creation.contract_messages import contract_message
from opendirector.domain.library.url_import import url_import_message
from opendirector.domain.timeline_errors import timeline_error_message
from opendirector_api.localization import (
    localized_error,
    localized_error_for_language,
    wants_arabic,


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
    arabic = 'قد يكون الإرسال السابق قد اكتمل بالفعل. تحقق من المهمة الأصلية قبل التوليد مرة أخرى.'
    messages = {'zh-CN': chinese, 'en-US': english, 'ar-EG': arabic}
    for language in ('en-US', 'zh-CN', 'ar-EG', 'ar', 'en-US'):
        expected = messages['ar-EG'] if language == 'ar' else messages[language]
        assert localized_pipeline_issue(language, issue) == {
            'code': code, 'message': expected, 'localizedMessages': messages,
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


def test_conversation_storage_errors_have_arabic_copy():
    for code, arabic in [
        ('conversation_corrupt',
         'رسائل المحادثة أو مسودتها غير سليمة. أعد تحميل المحادثة وحاول مرة أخرى.'),
        ('conversation_append_only',
         'سجل المحادثة للإضافة فقط. أرسل رسالة جديدة بدل إعادة كتابة الرسائل السابقة أو حذفها.'),
        ('conversation_storage_corrupt',
         'تخزين المحادثة تالف أو غير مكتمل. استعد ملفات المشروع وحاول مرة أخرى.'),
        ('conversation_migration_failed',
         'تعذّر تحويل ملف المحادثة القديم. احتُفظ بالملف الأصلي؛ أصلحه وحاول مرة أخرى.'),
    ]:
        assert localized_error(
            request('ar-EG'), chinese='更新后的中文', status=409, code=code
        ) == arabic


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

def test_accept_language_recognizes_arabic_primary_tag() -> None:
    assert wants_arabic(request("ar-EG,ar;q=0.9")) is True
    assert wants_arabic(request("ar")) is True
    assert wants_arabic(request("en-US")) is False
    assert wants_english(request("ar-EG")) is False


def test_accept_language_matches_primary_subtag_exactly() -> None:
    assert wants_arabic(request("arn")) is False
    assert wants_arabic(request("arn-CL")) is False
    assert wants_english(request("arn")) is True
    assert localized_error(
        request("arn"), chinese="项目存储正忙", status=409, code="storage_busy"
    ) == "Project storage is busy. Try again shortly."
    assert localized_error(
        request("arn"), chinese="所选字体未覆盖全部文字字符。", status=422,
        code="timeline_font_coverage",
    ) == "The selected font does not cover all text characters."
    assert timeline_error_message("timeline_font_coverage", "arn") == (
        "The selected font does not cover all text characters."
    )
    assert timeline_error_message("timeline_font_coverage", "fr-FR") == (
        "The selected font does not cover all text characters."
    )
    assert timeline_error_message("timeline_font_coverage", "ar-EG") == (
        "لا يغطي الخط المحدد جميع أحرف النص."
    )
    assert timeline_error_message("timeline_font_coverage", "zh-CN") == (
        "所选字体未覆盖全部文字字符。"
    )
    assert url_import_message("url_import_playlist", "arn") == (
        "This link is a playlist or collection. Use the link of a single video."
    )
    assert url_import_message("url_import_playlist", "fr-FR") == (
        "This link is a playlist or collection. Use the link of a single video."
    )
    assert url_import_message("url_import_playlist", "ar-EG") == (
        "هذا الرابط قائمة تشغيل أو مجموعة. استخدم رابط فيديو واحد."
    )
    contract_fields = {"fields": "color", "allowed": "background"}
    assert contract_message(
        "motion_theme_fields", "arn",
        "Unsupported theme fields: color. Allowed fields: background.",
        contract_fields,
    ) == "Unsupported theme fields: color. Allowed fields: background."
    assert contract_message(
        "motion_theme_fields", "ar-EG",
        "Unsupported theme fields: color. Allowed fields: background.",
        contract_fields,
    ) == "حقول سمة غير مدعومة: color. الحقول المسموح بها: background."


def test_arabic_errors_are_localized_by_code_and_status() -> None:
    assert localized_error(
        request("ar-EG"), chinese="项目存储正忙", status=409, code="storage_busy"
    ) == 'تخزين المشروع مشغول. حاول مجددًا بعد قليل.'
    assert localized_error(
        request("ar-EG"), chinese="中文", status=404, code="unknown"
    ) == 'العنصر المطلوب لم يعد موجودًا.'
    assert localized_error(
        request("ar-EG"), chinese="中文", status=502, code="operation_rejected"
    ) == 'فشلت الخدمة الأولية. تحقق من إعداداتها وحاول مجددًا.'
    assert localized_error(
        request("ar-EG"), chinese="该工程标识已经使用。", status=409, code="command_conflict"
    ) == 'معرّف المشروع هذا مستخدم بالفعل.'
    assert localized_error(
        request("ar-EG"),
        chinese="聊天引用 abc-123 的来源或素材版本已失效，请重新选择此引用。",
        status=422,
        code="reference_invalid",
    ) == 'مرجع المحادثة \u2066abc-123\u2069 له مصدر أو إصدار أصل قديم. اختره مجددًا وحاول مرة أخرى.'
    assert localized_error(
        request("ar-EG"),
        chinese="请按已发布计划恢复锚点、导帧来源和帧顺序。",
        status=422,
        code="reference_invalid",
    ) == 'استعد نقطة التثبيت ومصدر إطار التوجيه وترتيب الإطارات من الخطة المنشورة.'
    assert localized_error(
        request("ar-EG"),
        chinese="提示词中的肖像编号与该片段的图片引用不匹配。",
        status=422,
        code="reference_invalid",
    ) == 'أرقام الصور في الموجّه لا تطابق مراجع الصور في هذا المقطع.'


@pytest.mark.parametrize(('status', 'code', 'chinese', 'arabic'), [
    (409, 'decision_not_answered', '当前问题尚未保存答案，无法接续。',
     'قدّم إجابة عن هذا السؤال قبل استئناف المهمة.'),
    (409, 'plan_missing', '当前任务尚无可确认的计划版本。',
     'ليست لدى المهمة خطة لتأكيدها. احفظ الخطة أولًا.'),
    (422, 'plan_step_kind_mismatch', '只有检查步骤可以登记检查结果。',
     'يمكن لخطوات الفحص فقط تسجيل نتيجة فحص.'),
    (409, 'continuation_resume_failed', '接续启动失败。',
     'تعذّر على المساعد بدء الاستئناف. حاول مجددًا باستخدام الإجابة المحفوظة.'),
    (409, 'continuation_plan_missing', '接续没有保存新版计划。',
     'لم يحفظ المساعد خطة محدّثة. حاول مجددًا باستخدام الإجابة المحفوظة.'),
])
def test_arabic_execution_errors_are_localized_by_code(status, code, chinese, arabic):
    assert localized_error(request('ar-EG'), chinese=chinese, status=status, code=code) == arabic


@pytest.mark.parametrize(('status', 'code', 'english', 'arabic'), [
    (422, 'csv_encoding', 'Cannot decode this CSV. Save it as UTF-8 and try again.',
     'تعذّرت قراءة ترميز ملف CSV هذا. احفظه بترميز UTF-8 ثم حاول مرة أخرى.'),
    (422, 'csv_invalid', 'Invalid CSV. Check for unclosed quotes or export the file again as comma-separated text.',
     'ملف CSV غير صالح. تحقّق من علامات الاقتباس غير المغلقة أو صدّر الملف مرة أخرى كنص مفصول بفواصل.'),
    (422, 'csv_empty', 'This CSV has no readable content. Add data and try again.',
     'لا يحتوي ملف CSV هذا على محتوى قابل للقراءة. أضف بيانات ثم حاول مرة أخرى.'),
    (413, 'csv_limit', 'The CSV file or its read result exceeds 64 KiB. Split it into smaller files and try again.',
     'يتجاوز ملف CSV أو نتيجة قراءته حد 64 KiB. قسّمه إلى ملفات أصغر ثم حاول مرة أخرى.'),
])
def test_arabic_csv_errors_are_localized_by_code(status, code, english, arabic):
    assert localized_error(request('ar-EG'), chinese=english, status=status, code=code) == arabic


def test_arabic_capability_messages_preserve_the_specific_input_failure() -> None:
    cases = [
        ('capability_unavailable', '该模型不支持文字回复。', 'لا يدعم هذا النموذج الردود النصية.'),
        ('capability_unavailable', '请添加图片。', 'أضف صورًا.'),
        ('capability_unavailable', '服务未开放图片编辑。', 'لم تُفعّل الخدمة تحرير الصور.'),
        ('image_input_count', '最多支持 4 张图片，当前为 5 张。', 'حتى 4 صور؛ أُضيفت 5 صور.'),
        ('tool_source_count', '该工具需要 2 张来源图片。', 'تتطلب هذه الأداة صورتين مصدريتين.'),
        ('image_input_mask', '选区与图片的尺寸不一致。', 'يجب أن تتطابق أبعاد التحديد والصورة.'),
    ]
    for code, chinese, arabic in cases:
        assert localized_error(request('ar-EG'), chinese=chinese, status=422, code=code) == arabic


def test_arabic_model_list_failure_keeps_status_url_and_cause() -> None:
    chinese = '读取模型列表失败（HTTP 401，GET https://api.minimax.cn/v1/models）：密钥无效、已过期或无权访问该地址；未修改配置。'
    assert localized_error_for_language(
        'ar-EG', chinese=chinese, status=400, code='model_list_http_error'
    ) == (
        'تعذّر تحميل قائمة النماذج (HTTP 401، \u2066GET https://api.minimax.cn/v1/models\u2069): '
        'المفتاح غير صالح أو منتهٍ أو غير مسموح له بهذا العنوان. لم يتغيّر شيء.'
    )


def test_arabic_domain_helpers_and_missing_tool_model() -> None:
    assert localized_error_for_language(
        'ar-EG', chinese='所选字体未覆盖全部文字字符。', status=422, code='timeline_font_coverage'
    ) == 'لا يغطي الخط المحدد جميع أحرف النص.'
    assert localized_error_for_language(
        'ar-EG', chinese='该链接是播放列表或合集，请改用单个视频的链接。', status=422, code='url_import_playlist'
    ) == 'هذا الرابط قائمة تشغيل أو مجموعة. استخدم رابط فيديو واحد.'
    assert localized_error_for_language(
        'ar-EG',
        chinese='Unsupported theme fields: color. Allowed fields: background.',
        status=422,
        code='motion_theme_fields',
    ) == 'حقول سمة غير مدعومة: color. الحقول المسموح بها: background.'
    assert localized_error_for_language(
        'ar-EG', chinese='中文', status=422, code='asset_download_integrity'
    ) == 'يختلف التنزيل عن البصمة أو الحجم المسجل. تحقق من المصدر وأعد المحاولة باسم ملف جديد.'
    assert localized_error_for_language(
        'ar-EG',
        chinese='没有可用的「图生图/图片编辑」模型，请在“模型接入”中添加。',
        status=409,
        code='tool_model_missing',
        required_capability='image.edit',
    ) == 'لا يتوفر نموذج تحرير الصور. أضف واحدًا في اتصالات النماذج.'


def test_arabic_error_catalog_covers_every_english_code():
    from opendirector_api.localization import ARABIC_BY_CODE, ENGLISH_BY_CODE
    missing = sorted(set(ENGLISH_BY_CODE) - set(ARABIC_BY_CODE))
    assert missing == [], f"codes without Arabic text: {missing}"


def test_new_decision_and_busy_codes_are_arabic_and_decision_records_follow_language():
    from opendirector_api.localization import (
        ARABIC_BY_CODE,
        DECISION_ERRORS,
        ENGLISH_BY_CODE,
        localized_decision_record,
    )
    expected = {
        'plan_execution_already_claimed': 'قُبل تنفيذ الخطة بالفعل. تحقق من مقطع التنفيذ الأصلي.',
        'plan_execution_start_failed': 'تعذّر على المساعد بدء تنفيذ الخطة. حاول مجددًا بتأكيد الخطة من جديد.',
        'task_model_unavailable': 'تعذّر تحديد إعداد نموذج الوكيل الأصلي.',
        'project_assistant_busy': 'يوجد رد آخر قيد التشغيل في هذا المشروع. انتظر حتى ينتهي ثم تابع.',
    }
    for code, arabic in expected.items():
        assert ARABIC_BY_CODE[code] == arabic
    for code in DECISION_ERRORS:
        record = {'errorCode': code, 'error': '原始错误'}
        assert localized_decision_record(record, 'ar-EG')['error'] == ARABIC_BY_CODE[code]
        assert localized_decision_record(record, 'en-US')['error'] == ENGLISH_BY_CODE[code]
        assert localized_decision_record(record, 'zh-CN')['error'] == DECISION_ERRORS[code]
    unknown = {'errorCode': 'not_a_decision_code', 'error': '原始错误'}
    assert localized_decision_record(unknown, 'ar-EG') == unknown


def test_seedance_error_codes_are_arabic():
    from opendirector_api.localization import ARABIC_BY_CODE, ENGLISH_BY_CODE
    expected = {
        'seedance_frames': 'استخدم وضع الإطارات بإطار أول واحد وإطار أخير اختياري.',
        'seedance_count': 'تسمح المراجع المحلية ومراجع Ark معاً بما يصل إلى 30 صورة و10 فيديوهات و10 مقاطع صوتية.',
        'seedance_model': 'تتطلب هذه الخيارات Seedance 2.6 من Volcano Ark.',
        'seedance_ratio': 'اختر نسبة أبعاد يدعمها Seedance 2.6.',
        'seedance_reference': 'بدّل إلى وضع المراجع وأضف وسائط مرجعية.',
        'seedance_video': 'التحرير يحتاج إلى فيديو من 4 إلى 30 ثانية. التمديد يحتاج إلى فيديو من 2 إلى 30 ثانية.',
        'seedance_dimensions': 'تحقق من أبعاد المراجع وعدد البكسلات ومعدل الإطارات مقابل حدود Seedance 2.6.',
    }
    for code, arabic in expected.items():
        assert code in ENGLISH_BY_CODE
        assert ARABIC_BY_CODE[code] == arabic


def test_folder_and_dsh_denial_codes_are_arabic():
    from opendirector_api.localization import ARABIC_BY_CODE, ENGLISH_BY_CODE
    expected = {
        'folder_changed': 'تغيّر تحديد المجلد. أعد التشغيل وحاول مرة أخرى.',
        'folder_unavailable': 'اختر مجلدًا موجودًا قابلًا للكتابة.',
        'folder_browse_failed': 'تعذّر فتح هذا المجلد. تحقق من أذونات القراءة أو اختر مجلدًا آخر.',
        'dsh_workspace_denied': 'رُفض الوصول إلى مساحة العمل. لم يبدأ DeepSeek Harness ولم يُرسل أي توليد. تحقق من أذونات القراءة والكتابة لهذا الحساب على هذا المجلد فقط، ثم اختر «تعديل وإعادة إرسال».',
        'dsh_launch_denied': 'حظر النظام تشغيل dsh قبل إرسال أي توليد. تحقق مما إذا كان هذا الحساب يستطيع تشغيل dsh في هذا المجلد، ثم اختر «تعديل وإعادة إرسال».',
        'dsh_sandbox_denied': 'تعذّر على إحدى أدوات DeepSeek Harness استخدام مساحة العمل. تحقق من توفر بيئة العزل وأذونات القراءة والكتابة لهذا المجلد، وراجع المهام الحالية قبل اختيار «تعديل وإعادة إرسال» لتجنب التكرار.',
        'deepseek_login': 'سجّل الدخول إلى DeepSeek Harness، ثم حاول مرة أخرى.',
    }
    for code, arabic in expected.items():
        assert code in ENGLISH_BY_CODE
        assert ARABIC_BY_CODE[code] == arabic


def test_skill_error_codes_are_arabic():
    from opendirector_api.localization import ARABIC_BY_CODE
    from opendirector.agent.skill_resources import SKILL_ARABIC, SKILL_ENGLISH
    expected = {
        'skill_server_outdated': 'حدّث خادم OpenDirector لقراءة محتوى المهارة.',
        'skill_not_found': 'لا توجد مهارة بهذا الاسم.',
        'skill_ambiguous': 'توجد مهارات متعددة بهذا الاسم. حلّ التعارض قبل المتابعة.',
        'skill_resource_unavailable': 'مورد المهارة المطلوب غير متاح أو ليس نصاً بترميز UTF-8.',
        'skill_resource_too_large': 'تتجاوز المهارة حد حجم الموارد أو عدد الملفات.',
        'skill_script_forbidden': 'يمكن تشغيل مساعدات Python المدمجة المثبتة تحت scripts/ فقط.',
        'skill_version_mismatch': 'المهارة المحددة لا تطابق الإصدار المدمج المثبت.',
    }
    assert set(SKILL_ARABIC) == set(SKILL_ENGLISH) == set(expected)
    for code, arabic in expected.items():
        assert ARABIC_BY_CODE[code] == arabic


def test_context_budget_message_is_arabic():
    from opendirector_api.localization import ARABIC_BY_CODE
    message = ARABIC_BY_CODE['context_budget_exceeded']
    assert 'ميزانية الطلب' in message
    assert 'محادثة جديدة' in message


def test_local_model_platform_message_is_platform_generic():
    from opendirector_api.localization import ARABIC_BY_CODE
    message = ARABIC_BY_CODE['local_model_platform']
    assert message == 'هذا الجهاز لا يستوفي متطلبات محرك الاستدلال.'
    assert 'macOS' not in message and 'Apple Silicon' not in message


def test_domain_arabic_tables_match_their_base_tables():
    from opendirector.domain.creation.contract_messages import (
        CONTRACT_MESSAGES, CONTRACT_MESSAGES_AR)
    from opendirector.domain.library.url_import import (
        URL_IMPORT_MESSAGES, URL_IMPORT_MESSAGES_AR)
    from opendirector.domain.timeline_errors import (
        TIMELINE_MESSAGES, TIMELINE_MESSAGES_AR)
    assert set(CONTRACT_MESSAGES_AR) == set(CONTRACT_MESSAGES)
    assert set(URL_IMPORT_MESSAGES_AR) == set(URL_IMPORT_MESSAGES)
    assert set(TIMELINE_MESSAGES_AR) == set(TIMELINE_MESSAGES)


def test_storyboard_contract_messages_keep_limits_in_arabic():
    from opendirector.domain.creation.contract_messages import (
        CONTRACT_MESSAGES_AR, contract_message, contract_text)
    codes = (
        'preview_expired', 'storyboard_save', 'storyboard_revision',
        'storyboard_draft', 'canvas_run_layout_extent', 'storyboard_input',
        'storyboard_source', 'storyboard_range', 'storyboard_limit')
    for code in codes:
        localized = contract_message(code, 'ar-EG', contract_text(code))
        assert localized == CONTRACT_MESSAGES_AR[code]
    assert '524,288' in CONTRACT_MESSAGES_AR['storyboard_revision']
    assert '524,288' in CONTRACT_MESSAGES_AR['storyboard_input']
    assert '4,194,304' in CONTRACT_MESSAGES_AR['storyboard_draft']
    assert '--shot' in CONTRACT_MESSAGES_AR['storyboard_save']


def test_pi_compaction_failure_is_arabic_for_arabic_requests():
    chinese = 'Pi 自动压缩上下文连续失败，本轮已停止。请新建对话，或切换到上下文和输出上限更大的模型后重试。'
    arabic = localized_error(request('ar-EG'), chinese=chinese, status=502,
                             code='pi_compaction_failed')
    assert 'ضغط سياق المحادثة' in arabic
    assert 'ابدأ محادثة جديدة' in arabic
    assert arabic != localized_error(request('en-US'), chinese=chinese, status=502,
                                      code='pi_compaction_failed')


def test_underscore_locale_tags_route_like_hyphenated_ones():
    assert timeline_error_message('timeline_package_invalid', 'ar_EG') == \
        timeline_error_message('timeline_package_invalid', 'ar-EG')
    assert wants_arabic(SimpleNamespace(headers={'accept-language': 'ar_EG'}))


def test_git_dependency_error_is_arabic_for_arabic_requests():
    chinese = '内置 Agent 需要 Git：请安装 Git 并确保 git 在 PATH 中，然后重启服务。'
    for language in ('ar-EG', 'ar', 'ar_EG'):
        arabic = localized_error_for_language(
            language, chinese=chinese, status=503,
            code='agent_dependency_unavailable')
        assert arabic == ('يحتاج الوكيل المدمج إلى Git. ثبّت Git وتأكد من '
                          'وجود git في PATH، ثم أعد تشغيل الخدمة.')
        assert not any('\u3400' <= char <= '\u9fff' for char in arabic)
    for language in ('zh-CN', 'zh', None, ''):
        assert localized_error_for_language(
            language, chinese=chinese, status=503,
            code='agent_dependency_unavailable') == chinese
    for language in ('en-US', 'en'):
        assert localized_error_for_language(
            language, chinese=chinese, status=503,
            code='agent_dependency_unavailable').startswith(
                'Bundled Agent requires Git.')


def test_bailian_error_codes_are_arabic():
    from opendirector_api.localization import ARABIC_BY_CODE, ENGLISH_BY_CODE
    expected = {
        'bailian_connection': 'استخدم عنوان أساس وضع توافق Model Studio مع مصادقة مفتاح API.',
        'bailian_model': 'اختر نموذج Model Studio يدعم هذا النوع.',
        'bailian_image_prompt': 'أدخل مطالبة صورة Model Studio لا تتجاوز 8,000 حرف.',
        'bailian_image_reference': 'توليد صور Model Studio يقبل مطالبات نصية فقط. أزل الصور المرجعية.',
        'bailian_speech_text': 'أدخل نص كلام Model Studio لا يتجاوز 600 حرف.',
        'bailian_speech_voice': 'أدخل اسم صوت Model Studio صالحًا.',
        'bailian_speech_reference': 'تركيب كلام Model Studio لا يقبل المراجع. أدخل نص الكلام واختر صوتًا.',
        'connection_request_conflict': 'تغيّر محتوى الإرسال. أرسل الاتصال المحدّث مرة أخرى.',
    }
    for code, arabic in expected.items():
        assert code in ENGLISH_BY_CODE
        assert ARABIC_BY_CODE[code] == arabic


def test_linked_media_import_error_codes_are_arabic():
    from opendirector_api.localization import ARABIC_BY_CODE, ENGLISH_BY_CODE
    expected = {
        'media_too_large': 'يتجاوز هذا الملف الأصلي حد الذاكرة لهذه العملية. قصّه أولًا أو استخدم أداة بث.',
        'import_closed': 'لم يعد هذا الإجراء متاحًا لعملية الاستيراد هذه. تحقق من حالتها الحالية.',
        'source_ambiguous': 'تطابق أكثر من أصل. اختر ملفًا لإعادة ربط هذا الأصل.',
    }
    for code, arabic in expected.items():
        assert code in ENGLISH_BY_CODE
        assert ARABIC_BY_CODE[code] == arabic


def test_observation_errors_arabic_primary_subtag_only():
    from opendirector.domain.memory_errors import OBSERVATION_ARABIC, OBSERVATION_MESSAGES

    for code, (chinese, _english) in OBSERVATION_MESSAGES.items():
        for language in ('ar', 'ar-EG', 'ar_EG'):
            assert localized_error(request(language), chinese=chinese, status=409, code=code) == OBSERVATION_ARABIC[code]
        for language in ('arn', 'arn-CL', 'fr-FR', 'en-US'):
            assert localized_error(request(language), chinese=chinese, status=409, code=code) == _english
        for language in ('zh-CN', ''):
            assert localized_error(request(language), chinese=chinese, status=409, code=code) == chinese


def test_pipeline_issue_arabic_routing_exact_subtag():
    issue = {'code': 'harness_not_ready', 'message': '请先安装并登录所选 Harness。'}
    arabic = 'ثبّت Harness المحدد وسجّل الدخول إليه أولًا.'
    for language in ('ar-EG', 'ar', 'ar_EG'):
        result = localized_pipeline_issue(language, issue)
        assert result['message'] == arabic
        assert result['localizedMessages']['ar-EG'] == arabic
    for language in ('arn', 'arn-CL'):
        assert localized_pipeline_issue(language, issue)['message'] != arabic


@pytest.mark.parametrize('code, chinese, english, arabic', [
    ('library_index_invalid', '库索引格式无效。',
     'The library index is damaged or incomplete. Original files were kept. Restore the index and try again.',
     'فهرس المكتبة تالف أو غير مكتمل. احتُفظ بالملفات الأصلية. استعد الفهرس وحاول مرة أخرى.'),
    ('library_index_missing', '库索引缺失，无法确认素材引用。',
     'The library index is missing. Original files were kept. Restore the index and try again.',
     'فهرس المكتبة مفقود. احتُفظ بالملفات الأصلية. استعد الفهرس وحاول مرة أخرى.'),
])
def test_library_index_errors_are_localized(code, chinese, english, arabic):
    assert localized_error(request('zh-CN'), chinese=chinese, status=409, code=code) == chinese
    message = localized_error(request('en-US'), chinese=chinese, status=409, code=code)
    assert message == english
    assert message != 'Project storage is busy. Try again shortly.'
    assert localized_error_for_language('en-US', chinese=chinese, status=409, code=code) == english
    assert localized_error(request('ar-EG'), chinese=chinese, status=409, code=code) == arabic
