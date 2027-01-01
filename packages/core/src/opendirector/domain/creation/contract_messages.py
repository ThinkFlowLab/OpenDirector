import re

from pydantic_core import PydanticCustomError

CONTRACT_MESSAGES = {
    'video_input_frames': ('当前模型不支持这个首尾帧组合，请检查服务能力设置。', 'This frame combination is disabled. Check the service settings.'),
    'video_input_media': ('该模型未启用所选参考素材类型。', 'This reference type is disabled for this model.'),
    'video_input_text': ('该模型未启用纯文字生成，请添加参考素材。', 'Text-only generation is disabled. Add reference media.'),
    'video_input_modes': ('原生视频配置至少需要一种可用输入方式。', 'Native H3 configuration needs at least one supported input mode.'),
    'preview_expired': (
        '项目或方案已更改，请重新预览并确认后再提交。',
        'The project or plan changed. Preview again and confirm the new version before submitting.',
    ),
    'storyboard_save': (
        '请在完整预览时保存草稿，去掉单镜参数并指定新的可写文件路径。',
        'Save the full preview without --shot and choose a new writable file path.',
    ),
    'storyboard_revision': (
        '请提供原草稿中的 1 至 12 个不同镜头 ID 及完整非空文本。文件上限为 524,288 字节。',
        'Supply 1 to 12 distinct shot IDs from the original draft and their full nonblank text. Maximum 512 KiB of JSON.',
    ),
    'storyboard_draft': (
        '请使用分镜预览保存的草稿和用户确认的版本。草稿文件上限为 4,194,304 字节。',
        'Use the saved storyboard draft and its confirmed version. Draft files are limited to 4 MiB.',
    ),
    'canvas_run_layout_extent': (
        '坐标或尺寸超出可排列范围，请缩小相关节点。',
        'Canvas positions or dimensions are too large to arrange. Resize the affected items.',
    ),
    'storyboard_input': (
        '请检查分镜方案格式。每场至少一镜，须填写镜号、文字和出处，时长须为正整数毫秒。文件上限为 524,288 字节。',
        'Check the storyboard JSON, nonempty scenes, shot labels, text, citations and positive integer milliseconds. Maximum 512 KiB.',
    ),
    'storyboard_source': (
        '请使用当前项目中已登记的文本或文件素材 ID。',
        'Cite a registered text or file asset ID from this project.',
    ),
    'storyboard_range': (
        '镜头序号超出范围，请按全片顺序从 1 开始选择。',
        'Shot index out of range. Count from 1 across all scenes.',
    ),
    'storyboard_limit': (
        '分镜节点超过单次批量操作上限，请按场次拆分。',
        'Too many nodes for one batch. Split the storyboard by scene.',
    ),
    'csv_page_input': (
        '请在项目中选择逗号分隔文件，或移除分页参数后重试。',
        'Paging requires a CSV project asset. Choose a CSV file or remove the paging option.',
    ),
    'csv_cursor': (
        '分页游标无效或文件版本已变化。请从第一页重新读取当前文件。',
        'Invalid cursor or changed file version. Restart the current CSV from the first page.',
    ),
    'csv_record_limit': (
        '单条记录超出分页容量。请拆分过长的记录后重试。',
        'A single CSV record exceeds the page limit. Split the long record and retry.',
    ),
    'storyboard_l5_blocked': (
        '请先处理分镜质检清单中的阻断项，再放置或生成。',
        'Resolve blocking storyboard checks before placing or generating.',
    ),
    'storyboard_asset_reference': (
        '分镜引用的角色、场景或道具键未在素材清单中定义，或关联的工程素材无效。',
        'A character, scene, or prop key referenced by a shot is missing from the asset manifest, or its linked project asset is invalid.',
    ),
    'storyboard_segment_missing': (
        '无法定位所选段落，请刷新分镜后重试。',
        'The selected segment could not be identified. Refresh the storyboard and try again.',
    ),
    'storyboard_table_mixed_sources': (
        '每次只能导入一张 10 列导演分镜表。请将其他剧本文本、表格或工作表分开导入。',
        'Import one 10-column director storyboard table at a time. Submit other script text, tables or worksheets separately.',
    ),
    'storyboard_source_conflict': (
        '请选择一种剧本来源，使用已登记的素材或直接提供剧本文本。',
        'Choose one script source, either registered assets or script text.',
    ),
    'storyboard_script_empty': (
        '请提供已上传的剧本文档素材 ID 或非空的剧本文本。',
        'Supply an uploaded script asset ID or nonblank script text.',
    ),
    'storyboard_shot_key_duplicate': (
        '分镜方案中存在重复或截断后冲突的镜头标识，请确保每镜标识唯一。',
        'Duplicate or colliding effective shotKey values were found in the storyboard. Ensure every shot key is unique.',
    ),
    'storyboard_llm_unconfigured': (
        '未找到已配置的语言模型。请先在设置中配置对话/文本模型，或切换为规则快速拆镜。',
        'No configured language model was found. Configure a chat/text model in Settings or switch to rule-based breakdown.',
    ),
    'storyboard_llm_invalid_model': (
        '所选拆镜语言模型不存在或不是对话/文本模型，请重新选择可用的语言模型。',
        'The selected breakdown language model does not exist or is not a chat/text model. Choose an available language model.',
    ),
    'storyboard_llm_failed': (
        '导演模型（{model}）拆镜调用或连戏与溯源校验未通过：{reason}。请重试、切换其他语言模型或改用规则快速拆镜。',
        'AI director model ({model}) failed to complete or pass continuity and source validation: {reason}. Retry, choose another language model, or switch to rule-based breakdown.',
    ),
    'command_conflict': (
        '同一操作 ID 不能用于不同参数的请求，请使用新的操作 ID。',
        'The same operationId cannot be reused with different request parameters. Supply a new operationId.',
    ),
    'csv_encoding': (
        '文件编码不受支持。请另存为 UTF-8 编码的逗号分隔文件后重试。',
        'Cannot decode this CSV. Save it as UTF-8 and try again.',
    ),
    'csv_invalid': (
        '表格格式有误。请检查引号是否成对，或重新导出为逗号分隔的文本。',
        'Invalid CSV. Check for unclosed quotes or export the file again as comma-separated text.',
    ),
    'csv_empty': (
        '表格中没有可读内容。请添加数据后重试。',
        'This CSV has no readable content. Add data and try again.',
    ),
    'csv_limit': (
        '表格原件或读取结果超过 65,536 字节。请分成较小的文件后重试。',
        'The CSV file or its read result exceeds 64 KiB. Split it into smaller files and try again.',
    ),
    'xlsx_invalid': (
        '无法读取此工作簿。请检查文件是否损坏，另存为未加密的工作簿副本后重试。',
        'Cannot read this workbook. Check for damage, save an unencrypted copy and try again.',
    ),
    'xlsx_empty': (
        '可见工作表中没有可读单元格。请检查内容或取消隐藏所需工作表。',
        'No readable cells in visible sheets. Check the contents or unhide the required sheet.',
    ),
    'xlsx_limit': (
        '工作簿超出读取限制。请拆分工作表或缩小数据范围后重试。',
        'Workbook exceeds the read limit. Split the sheets or reduce the data range and try again.',
    ),
    'document_incomplete': (
        '无法完整放入画布。请简化或拆分表格，保存公式计算结果后重试。',
        'Cannot place the entire document. Simplify or split tables and save formula results before retrying.',
    ),
    'asset_not_readable': (
        '无法读取该素材。请选择支持的文档、工作簿、逗号分隔文件或不超过 65,536 字节的文本素材。',
        'Cannot read this asset. Choose DOCX, XLSX, CSV or a text asset up to 64 KB (65,536 bytes).',
    ),
    'docx_invalid': (
        '无法解析此文件。请用文字处理软件打开文档，另存为未加密的副本后重试。',
        'Cannot parse this file. Open it in Word and save it as an unencrypted DOCX.',
    ),
    'docx_empty': (
        '未找到可读的正文段落或普通表格。请将图片或复杂表格中的文字转为正文。',
        'No readable DOCX body paragraphs or simple tables. Convert images or complex tables to body paragraphs.',
    ),
    'docx_size_limit': (
        '文档或其内部数据超出读取限制。请压缩图片或拆分文档。',
        'The DOCX file or its internal XML exceeds the read limit. Compress images or split the document.',
    ),
    'docx_text_limit': (
        '文档读取结果超过 65,536 字节。请按场次拆分后重试。',
        'DOCX content exceeds 64 KiB. Split the script by scene and try again.',
    ),
    'session_expired': (
        '工程已关闭或会话已过期，请重新打开工程后再试。',
        'The project was closed or the session expired. Reopen the project and try again.',
    ),
    'motion_source_limit': (
        '动效 {section} 超过 {limit} 字符上限（当前 {size} 字符）。请缩短内容。',
        'Motion {section} exceeds the {limit} character limit ({size} characters). Shorten the source.',
    ),
    'motion_theme_object': ('主题配置必须是对象。', 'theme must be a JSON object.'),
    'motion_theme_fields': (
        '不支持的主题字段：{fields}。支持字段：{allowed}。',
        'Unsupported theme fields: {fields}. Allowed fields: {allowed}.',
    ),
    'motion_theme_color': (
        '主题颜色 {field} 无效，请使用六位十六进制颜色。',
        'Invalid theme color {field}. Use #RRGGBB.',
    ),
    'motion_version_invalid': (
        '请提供动效文档 {editor} 的有效正整数版本，且与期望版本号一致。',
        'Supply editor_document:{editor}:REVISION with a positive integer revision matching expectedRevision.',
    ),
    'motion_kind_invalid': ('目标文档必须为动效文档。', 'The target document must have kind=motion.'),
    'motion_document_invalid': ('动效文档字段校验失败：{fields}。', 'Motion document validation failed for fields: {fields}.'),
    'motion_edit_failed': (
        '动效编辑未通过校验，请检查片段、样式或脚本参数后重试。',
        'Motion edit did not pass validation. Check the clip, stylesheet, or script parameters and retry.',
    ),
    'motion_contract_violation': (
        '动效内容未通过结构化契约校验（{codes}），请按诊断提示修复后重试。',
        'Motion composition failed structural contract checks ({codes}). Fix the reported diagnostics and retry.',
    ),
    'motion_repair_no_progress': (
        '动效自动修复未取得进展，已停止继续重试并保留最近正常版本。',
        'Motion repair made no progress; stopped retrying and preserved the last clean checkpoint.',
    ),
    'motion_budget_exhausted': (
        '本轮动效修复或检查预算已用尽，请基于当前已保存版本继续调整。',
        'Motion repair or inspection budget exhausted for this turn; continue from the current checkpoint.',
    ),
    'role_restricted': (
        '动效片段已锁定，无法修改、重排或删除：{clips}。如需修改请显式启用解锁。',
        'Locked motion clip(s) cannot be modified, reordered, or removed: {clips}. Pass unlock=true to edit locked clips.',
    ),
    'motion_html_empty': (
        '页面源码必须包含至少一个带片段 ID 的非空元素。',
        'html must be a non-empty HTML/SVG string containing [data-clip-id] clips.',
    ),
    'motion_script_invalid': (
        '动效脚本未通过语法或安全校验，请检查脚本后重试。',
        'Motion script failed syntax or safety validation. Check script and retry.',
    ),
    'motion_frame_format': (
        '动效渲染帧格式或尺寸无效，请重试。',
        'Motion PNG frame dimensions or color format mismatch.',
    ),
    'motion_patches_empty': (
        '补丁列表不能为空。',
        'patches must be a non-empty list.',
    ),
    'motion_clip_not_found': (
        '未找到目标动效片段：{clips}。',
        'Target motion clip(s) not found: {clips}.',
    ),
    'motion_patch_noop': (
        '本次补丁未产生有效变化，提供的值与当前覆盖项一致。',
        'Patch produced no effective changes; supplied values already match current overrides.',
    ),
    'motion_upsert_args_invalid': (
        '更新或插入片段需要提供片段 ID 与非空页面源码。',
        'upsert_clip requires clipId and non-empty html.',
    ),
    'motion_find_not_found': (
        '在当前 {section} 中未找到目标查找片段，请先读取对应源码后再修改。',
        'Target find snippet was not found in current {section}. Read the current source with motion scene before patching.',
    ),
    'motion_find_ambiguous': (
        '目标查找片段在当前 {section} 中匹配了 {count} 处，请补充更多上下文或启用全部替换。',
        'find matched {count} times in current {section}. Supply more surrounding context or pass replaceAll=true.',
    ),
    'motion_patch_args_invalid': (
        '请提供查找与替换片段，或提供完整的 {section} 源码。',
        'Provide either find and replace, or the full {section} source.',
    ),
    'motion_ids_empty': (
        '片段 ID 列表不能为空。',
        'ids must be a non-empty list.',
    ),
    'motion_position_invalid': (
        '不支持的层级位置：{position}。可选值：置顶、置底、上移一层、下移一层。',
        'Unsupported layer position: {position}. Allowed values: front, back, forward, backward.',
    ),
    'motion_inspect_sheet_limit': (
        '检帧输出目录中的同名文件过多，请更换目录。',
        'Too many inspect contact-sheet files in the output directory. Choose another directory.',
    ),
    'motion_theme_empty': (
        '请至少提供一个主题颜色字段或时长。',
        'Supply at least one theme color or duration.',
    ),
    'motion_action_invalid': (
        '不支持的动效编辑操作：{action}。',
        'Unsupported Motion edit action: {action}.',
    ),
    'motion_skill_not_found': (
        '未找到动效导演技能或参考文件：{name}/{file}。请先查看可用技能列表。',
        'Motion Director skill or reference file not found: {name}/{file}. Run motion skills to list available skills.',
    ),
    'motion_skill_invalid': (
        '无法读取动效导演技能文件：{name}/{file}。请使用技能目录内不超过 65536 字节的受支持文本或配置格式文件。',
        'Cannot read Motion Director skill file: {name}/{file}. Use an md, txt or json file within the skill directory, at most 65536 bytes.',
    ),
    'motion_create_action': (
        '新建动效文档请使用文件保存操作。',
        'Use save_files to create a Motion document.',
    ),
    'motion_position_required': (
        '创建动效画布节点需要同时提供横纵坐标。',
        'Supply both x and y to create a Motion canvas node.',
    ),
    'motion_editor_required': (
        '修改已有动效文档需要提供文档 ID。',
        'Supply editorId to edit an existing Motion document.',
    ),
    'version_required': (
        'expectedVersions 缺少本命令修改对象的当前版本。请读取每个对象的当前版本（query object.get --object-id ID），'
        '并一次全部提供：expectedVersions += [{entries}]；CLI：{options}',
        'expectedVersions missing current versions for objects this command changes. '
        'Read each current revision (query object.get --object-id ID) and send all of them: '
        'expectedVersions += [{entries}]; CLI: {options}',
    ),
    'use_canvas_move': (
        'canvas.update 只带 position、不带 parentId 时是移动节点，请改用 canvas.move（如需换分组，再加 parentId）：'
        '{command}；CLI：{cli}',
        'canvas.update with position but no parentId is a move. Use canvas.move instead '
        '(add parentId only to change its group): {command}; CLI: {cli}',
    ),
    'split_canvas_update': (
        'canvas.update 同时修改了 position 和 {fields}，但没有 parentId；位置只能用 canvas.move 修改。请按顺序提交两条命令。'
        '第 1 步：{first}；CLI：{first_cli}；第 2 步使用第 1 步回执中该节点的新版本（NEXT_REVISION）：{second}；CLI：{second_cli}',
        'canvas.update changes position and {fields} without parentId; position changes go through canvas.move. '
        'Send two commands in order. Step 1: {first}; CLI: {first_cli}; step 2, with the node revision from the step 1 '
        'receipt (NEXT_REVISION): {second}; CLI: {second_cli}',
    ),
    'revision_conflict': (
        '内容在读取后已被修改：当前版本为 {current}，提供的是 {expected}。请重新读取后再试。',
        'This item changed since it was loaded: it is at revision {current}, expected {expected}. Reload it and try again.',
    ),
    'result_not_adoptable': (
        '附加产物（音轨、字幕）不能替代主结果采用。',
        'A side artifact (audio track or subtitle) cannot replace the adopted result.',
    ),
    'result_not_rejectable': (
        '附加产物（音轨、字幕）不能单独否决。',
        'A side artifact (audio track or subtitle) cannot be rejected on its own.',
    ),
    'help_field_invalid': (
        '字段路径 {requested} 无效。最近的合法路径：{nearest}；{level} 层可用字段：{fields}；示例：{example}',
        'Invalid schema field path {requested}. Nearest valid path: {nearest}; fields at {level}: {fields}; example: {example}',
    ),
}


CONTRACT_MESSAGES_AR = {
    'motion_contract_violation': 'لم يجتز محتوى الحركة فحص العقد الهيكلي ({codes}). أصلح التشخيصات المُبلَّغ عنها وحاول مجددًا.',
    'motion_repair_no_progress': 'لم يحقق الإصلاح التلقائي للحركة تقدمًا؛ توقفت إعادة المحاولة وحُفظت أحدث نسخة سليمة.',
    'motion_budget_exhausted': 'استُنفدت ميزانية إصلاح الحركة أو فحصها في هذه الجولة؛ تابع من النسخة المحفوظة الحالية.',
    'motion_frame_format': 'صيغة إطار عرض الحركة أو أبعاده غير صالحة. حاول مجددًا.',
    'preview_expired': 'تغيّر المشروع أو الخطة. عاين من جديد وأكّد النسخة الجديدة قبل الإرسال.',
    'storyboard_save': 'احفظ المعاينة الكاملة دون --shot واختر مسار ملف جديد قابل للكتابة.',
    'storyboard_revision': 'قدّم من 1 إلى 12 معرّف لقطة مختلفًا من المسودة الأصلية ونصّها الكامل غير الفارغ. الحد الأقصى 524,288 بايت.',
    'storyboard_draft': 'استخدم مسودة الستوري بورد المحفوظة ونسختها المؤكدة. حد ملفات المسودة 4,194,304 بايت.',
    'canvas_run_layout_extent': 'مواضع اللوحة أو أبعادها أكبر من أن تُرتَّب. غيّر حجم العناصر المتأثرة.',
    'storyboard_input': 'تحقق من JSON الستوري بورد: مشاهد غير فارغة، وعناوين لقطات، ونص، واستشهادات، ومللي ثانية صحيحة موجبة. الحد الأقصى 524,288 بايت.',
    'storyboard_source': 'استشهد بمعرّف أصل نصي أو ملف مسجل في هذا المشروع.',
    'storyboard_range': 'رقم اللقطة خارج النطاق. عدّ من 1 عبر كل المشاهد.',
    'storyboard_limit': 'عقد كثيرة جدًا لدفعة واحدة. قسّم الستوري بورد حسب المشهد.',
    'csv_page_input': 'تتطلب القراءة على صفحات أصل CSV في المشروع. اختر ملف CSV أو أزل خيار القراءة على صفحات.',
    'csv_cursor': 'المؤشر غير صالح أو تغيّر إصدار الملف. ابدأ قراءة ملف CSV الحالي من الصفحة الأولى.',
    'csv_record_limit': 'يتجاوز سجل CSV واحد حد الصفحة. قسّم السجل الطويل ثم حاول مرة أخرى.',
    'csv_encoding': 'تعذّرت قراءة ترميز ملف CSV هذا. احفظه بترميز UTF-8 ثم حاول مرة أخرى.',
    'csv_invalid': 'ملف CSV غير صالح. تحقّق من علامات الاقتباس غير المغلقة أو صدّر الملف مرة أخرى كنص مفصول بفواصل.',
    'csv_empty': 'لا يحتوي ملف CSV هذا على محتوى قابل للقراءة. أضف بيانات ثم حاول مرة أخرى.',
    'csv_limit': 'يتجاوز ملف CSV أو نتيجة قراءته حد 64 KiB. قسّمه إلى ملفات أصغر ثم حاول مرة أخرى.',
    'xlsx_invalid': 'تعذّرت قراءة مصنف العمل هذا. تحقّق من سلامته واحفظ نسخة غير مشفّرة ثم حاول مرة أخرى.',
    'xlsx_empty': 'لا توجد خلايا قابلة للقراءة في الأوراق المرئية. تحقّق من المحتوى أو أظهر الورقة المطلوبة.',
    'xlsx_limit': 'يتجاوز مصنف العمل حد القراءة. قسّم الأوراق أو قلّص نطاق البيانات ثم حاول مرة أخرى.',
    'document_incomplete': 'تعذّر وضع المستند بالكامل. بسّط الجداول أو قسّمها واحفظ نتائج الصيغ قبل المحاولة مرة أخرى.',
    'asset_not_readable': 'تعذّرت قراءة هذا الأصل. اختر DOCX أو XLSX أو CSV أو أصلًا نصيًا حتى 64 KB (65,536 بايت).',
    'docx_invalid': 'تعذّر تحليل هذا الملف. افتحه في Word واحفظه بصيغة DOCX غير مشفّرة ثم حاول مرة أخرى.',
    'docx_empty': 'لم يُعثر على فقرات نص DOCX قابلة للقراءة. حوّل النص في الصور أو الجداول إلى فقرات نصية.',
    'docx_size_limit': 'يتجاوز ملف DOCX أو بيانات XML الداخلية فيه حد القراءة. اضغط الصور أو قسّم المستند.',
    'docx_text_limit': 'يتجاوز نص DOCX حد 64 KiB (65,536 بايت). قسّم السيناريو حسب المشهد وحاول مرة أخرى.',
    'session_expired': 'أُغلق المشروع أو انتهت الجلسة. أعد فتح المشروع وحاول مرة أخرى.',
    'motion_source_limit': 'تتجاوز حركة {section} حد {limit} حرفًا ({size} حرفًا). اختصر المصدر.',
    'motion_theme_object': 'يجب أن يكون theme كائن JSON.',
    'motion_theme_fields': 'حقول سمة غير مدعومة: {fields}. الحقول المسموح بها: {allowed}.',
    'motion_theme_color': 'لون سمة غير صالح {field}. استخدم #RRGGBB.',
    'motion_version_invalid': 'قدّم editor_document:{editor}:REVISION مع رقم مراجعة صحيح موجب يطابق expectedRevision.',
    'motion_kind_invalid': 'يجب أن يكون المستند المستهدف من نوع kind=motion.',
    'motion_document_invalid': 'فشل التحقق من مستند الحركة للحقول: {fields}.',
    'motion_edit_failed': 'لم يجتز تحرير الحركة التحقق. تحقق من معلمات المقطع أو ورقة الأنماط أو النص البرمجي وأعد المحاولة.',
    'role_restricted': 'لا يمكن تعديل مقاطع الحركة المقفلة أو إعادة ترتيبها أو إزالتها: {clips}. مرّر unlock=true لتحرير المقاطع المقفلة.',
    'motion_html_empty': 'يجب أن يكون html سلسلة HTML/SVG غير فارغة تحتوي على مقاطع [data-clip-id].',
    'motion_script_invalid': 'فشل النص البرمجي للحركة في التحقق من الصياغة أو السلامة. تحقق من script وأعد المحاولة.',
    'motion_patches_empty': 'يجب أن تكون patches قائمة غير فارغة.',
    'motion_clip_not_found': 'لم يُعثر على مقاطع الحركة المستهدفة: {clips}.',
    'motion_patch_noop': 'لم يُحدث التصحيح أي تغييرات فعلية؛ القيم المقدمة تطابق بالفعل التجاوزات الحالية.',
    'motion_upsert_args_invalid': 'يتطلب upsert_clip وجود clipId وhtml غير فارغ.',
    'motion_find_not_found': 'لم يُعثر على مقتطف find المستهدف في {section} الحالي. اقرأ المصدر الحالي باستخدام motion scene قبل التصحيح.',
    'motion_find_ambiguous': 'طابق find عدد {count} مرة في {section} الحالي. قدّم سياقًا محيطًا إضافيًا أو مرّر replaceAll=true.',
    'motion_patch_args_invalid': 'قدّم إما find وreplace، أو مصدر {section} الكامل.',
    'motion_ids_empty': 'يجب أن تكون ids قائمة غير فارغة.',
    'motion_position_invalid': 'موضع طبقة غير مدعوم: {position}. القيم المسموح بها: front, back, forward, backward.',
    'motion_inspect_sheet_limit': 'عدد كبير جدًا من ملفات ورقة اتصال الفحص في مجلد الإخراج. اختر مجلدًا آخر.',
    'motion_theme_empty': 'قدّم لون سمة واحدًا على الأقل أو مدة.',
    'motion_action_invalid': 'إجراء تحرير حركة غير مدعوم: {action}.',
    'motion_skill_not_found': 'لم يُعثر على مهارة Motion Director أو ملف مرجعها: {name}/{file}. شغّل motion skills لسرد المهارات المتاحة.',
    'motion_skill_invalid': 'تعذّرت قراءة ملف مهارة Motion Director: {name}/{file}. استخدم ملف md أو txt أو json داخل مجلد المهارة، بحجم 65536 بايت كحد أقصى.',
    'motion_create_action': 'استخدم save_files لإنشاء مستند حركة.',
    'motion_position_required': 'قدّم كلًا من x وy لإنشاء عقدة لوحة حركة.',
    'motion_editor_required': 'قدّم editorId لتحرير مستند حركة موجود.',
    'version_required': 'تفتقد expectedVersions الإصدارات الحالية للكائنات التي يغيّرها هذا الأمر. اقرأ كل مراجعة حالية (query object.get --object-id ID) وأرسلها جميعًا: expectedVersions += [{entries}]; CLI: {options}',
    'use_canvas_move': 'يُعد canvas.update مع position دون parentId نقلًا. استخدم canvas.move بدلًا من ذلك (أضف parentId فقط لتغيير مجموعته): {command}; CLI: {cli}',
    'split_canvas_update': 'يغيّر canvas.update الموضع و{fields} دون parentId؛ تمر تغييرات الموضع عبر canvas.move. أرسل أمرين بالترتيب. الخطوة 1: {first}; CLI: {first_cli}; الخطوة 2، باستخدام مراجعة العقدة من إيصال الخطوة 1 (NEXT_REVISION): {second}; CLI: {second_cli}',
    'revision_conflict': 'تغيّر هذا العنصر منذ تحميله: إنه عند المراجعة {current}، والمتوقع {expected}. أعد تحميله وحاول مرة أخرى.',
    'result_not_adoptable': 'لا يمكن لمصنوع جانبي (مسار صوتي أو ترجمة) أن يحل محل النتيجة المعتمدة.',
    'result_not_rejectable': 'لا يمكن رفض مصنوع جانبي (مسار صوتي أو ترجمة) وحده.',
    'help_field_invalid': 'مسار حقل مخطط غير صالح {requested}. أقرب مسار صالح: {nearest}; الحقول عند {level}: {fields}; مثال: {example}',
}


def _pattern(template: str) -> re.Pattern:
    parts = re.split(r'\{(\w+)\}', template)
    return re.compile(''.join(re.escape(part) if index % 2 == 0 else f'(?P<{part}>.*?)'
                              for index, part in enumerate(parts)), re.DOTALL)


_PATTERNS = {code: _pattern(texts[1]) for code, texts in CONTRACT_MESSAGES.items()}


def kebab(name: str) -> str:
    return re.sub(r'(?<!^)(?=[A-Z])', '-', name).replace('_', '-').lower()


def contract_text(code: str, **fields: object) -> str:
    return CONTRACT_MESSAGES[code][1].format(**fields)


def contract_error(code: str, **fields: str) -> PydanticCustomError:
    return PydanticCustomError(code, '{message}', {'message': contract_text(code, **fields), 'fields': fields})


def contract_message(code: str | None, language: str | None, message: str,
                     fields: dict[str, str] | None = None) -> str | None:
    if code not in CONTRACT_MESSAGES:
        return None
    if fields is None:
        match = _PATTERNS[code].fullmatch(message)
        if match is None:
            return None
        fields = match.groupdict()
    primary = (language or '').strip().split(',', 1)[0].split(';', 1)[0].strip().lower()
    subtag = primary.replace('_', '-').split('-', 1)[0]
    if subtag == 'ar':
        template = CONTRACT_MESSAGES_AR.get(code)
        return template.format(**fields) if template is not None else message
    if subtag and subtag != 'zh':
        return message
    return CONTRACT_MESSAGES[code][0].format(**fields)
