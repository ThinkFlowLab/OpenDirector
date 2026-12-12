"""Translations for concrete capability failures, preserving their input detail."""
import re

from opendirector.domain.providers.capabilities import Capability, LABELS
from opendirector.domain.projects import ProjectError


_TOOL_OPERATIONS = {
    'text.chat': 'chat', 'image.generate': 'text-to-image generation', 'image.edit': 'image editing',
    'image.cutout': 'subject cutout', 'video.generate': 'text-to-video generation',
    'video.first_frame': 'first-frame video generation', 'video.edit': 'video inpainting',
    'audio.speech': 'speech synthesis', 'audio.music': 'music generation', 'audio.score': 'music transcription',
    'image.segment': 'image segmentation', 'video.matting': 'video matting',
    'video.motion_capture': 'depth motion capture', 'video.camera': 'camera and scene estimation',
    'video.body_capture': '3D body reconstruction', 'audio.separate': 'audio separation',
}


_TOOL_OPERATIONS_AR = {
    'text.chat': 'محادثة',
    'image.generate': 'إنشاء صورة من نص',
    'image.edit': 'تحرير الصور',
    'image.cutout': 'قص الموضوع',
    'video.generate': 'إنشاء فيديو من نص',
    'video.first_frame': 'إنشاء فيديو من إطار أول',
    'video.edit': 'ترميم الفيديو الداخلي',
    'audio.speech': 'تركيب الكلام',
    'audio.music': 'إنشاء الموسيقى',
    'audio.score': 'تفريغ الموسيقى نوتةً',
    'image.segment': 'تجزئة الصور',
    'video.matting': 'عزل الفيديو',
    'video.motion_capture': 'التقاط حركة العمق',
    'video.camera': 'تقدير الكاميرا والمشهد',
    'video.body_capture': 'إعادة بناء الجسم ثلاثي الأبعاد',
    'audio.separate': 'فصل الصوت',
}


def missing_tool_model_message(capability: Capability | None, *, english=False, arabic=False):
    if arabic:
        operation = _TOOL_OPERATIONS_AR.get(capability, 'مناسب')
        return f'لا يتوفر نموذج {operation}. أضف واحدًا في اتصالات النماذج.'
    if english:
        operation = _TOOL_OPERATIONS.get(capability, 'suitable')
        return f'No {operation} model is available. Add one in Model connections.'
    return f'没有可用的「{LABELS[capability]}」模型，请在“模型接入”中添加。'


class MissingToolModelError(ProjectError):
    """Keep the required operation separate from its presentation language."""
    def __init__(self, capability: Capability):
        super().__init__(missing_tool_model_message(capability), 409, code='tool_model_missing')
        self.capability = capability


_MESSAGES = {
    '服务已暂停，请恢复后重试。': 'Service paused. Resume it and try again.',
    '请补充所需素材。': 'Add the required inputs.',
    '图片文件过大，请压缩后重试。': 'The image is too large. Compress it and try again.',
    '图片总大小超出限制，请减少图片或压缩后重试。': 'The images exceed the total size limit. Remove or compress images.',
    '标注参考图片需要配合选区使用。': 'Add a selection to use the annotation reference.',
    '当前图片尺寸或数量不支持选区输入。': 'The image dimensions or count do not support selection input.',
    '选区与图片的尺寸不一致。': 'The selection and image dimensions must match.',
    '请先选择需要修改的区域。': 'Select the area to edit.',
    '无法读取图片或选区，请重新选择。': 'Cannot read the image or selection. Select it again.',
    '来源素材必须是图片。': 'Source assets must be images.',
}
_OPERATIONS = {'文字回复': 'text replies', '图片回复': 'image replies', '图片生成': 'image generation',
    '图片编辑': 'image editing', '文字生成视频': 'text-to-video generation', '图片生成视频': 'image-to-video generation',
    '视频编辑': 'video editing', '视频续写': 'video continuation',
    '语音合成': 'speech synthesis', '音乐生成': 'music generation', '此操作': 'this operation'}
_INPUTS = {'图片': 'images', '音频': 'audio', '视频': 'video', '文字': 'text', '音色': 'a voice',
    '参考音频': 'reference audio', '风格说明': 'a style description', '参考文本': 'a reference transcript',
    '选区': 'a selection', '标注参考图片': 'an annotation reference', '素材': 'inputs',
    '参考图片': 'reference images', '首帧图片': 'a first-frame image', '尾帧图片': 'a last-frame image',
    '参考视频': 'a reference video', '编辑源视频': 'a source video for editing',
    '视频编辑蒙版': 'a video editing mask', '音频编辑蒙版': 'an audio editing mask'}
_PARAMETERS = {'图片尺寸': 'Image size', '图片宽度': 'Image width', '图片高度': 'Image height', '时长': 'Duration', '音色': 'Voice',
    '语速': 'Speech speed', '语言': 'Language', '帧率': 'Frame rate', '帧数': 'Frame count',
    '音频生成选项': 'Audio generation setting', '所选参数': 'The selected parameter',
    '视频生成模式': 'Video task mode', '画面比例': 'Aspect ratio'}
for _label, _english in _OPERATIONS.items():
    _MESSAGES[f'该模型不支持{_label}。'] = f'This model does not support {_english}.'
    _MESSAGES[f'服务未开放{_label}。'] = f'The service has not enabled {_english}.'
for _label, _english in _INPUTS.items():
    _MESSAGES[f'该模型不支持{_label}输入。'] = f'This model does not accept {_english}.'
    _MESSAGES[f'请添加{_label}。'] = f'Add {_english}.'
for _label, _english in _PARAMETERS.items():
    _MESSAGES[f'{_label}不符合服务要求。'] = f'{_english} does not meet the service requirements.'
_MESSAGES['图片尺寸不符合服务要求。'] = 'Image dimensions do not meet the service requirements.'

_MESSAGES_AR = {
    '服务已暂停，请恢复后重试。': 'الخدمة متوقفة مؤقتًا. استأنفها وحاول مرة أخرى.',
    '请补充所需素材。': 'أضف الإدخالات المطلوبة.',
    '图片文件过大，请压缩后重试。': 'الصورة كبيرة جدًا. اضغطها وحاول مرة أخرى.',
    '图片总大小超出限制，请减少图片或压缩后重试。': 'تتجاوز الصور حد الحجم الإجمالي. أزل الصور أو اضغطها.',
    '标注参考图片需要配合选区使用。': 'أضف تحديدًا لاستخدام مرجع التعليق التوضيحي.',
    '当前图片尺寸或数量不支持选区输入。': 'لا تدعم أبعاد الصور أو عددها إدخال التحديد.',
    '选区与图片的尺寸不一致。': 'يجب أن تتطابق أبعاد التحديد والصورة.',
    '请先选择需要修改的区域。': 'حدّد المنطقة المراد تحريرها.',
    '无法读取图片或选区，请重新选择。': 'تعذّرت قراءة الصورة أو التحديد. حدّدها مرة أخرى.',
    '来源素材必须是图片。': 'يجب أن تكون أصول المصدر صورًا.',
    '该模型不支持文字回复。': 'لا يدعم هذا النموذج الردود النصية.',
    '服务未开放文字回复。': 'لم تُفعّل الخدمة الردود النصية.',
    '该模型不支持图片回复。': 'لا يدعم هذا النموذج ردود الصور.',
    '服务未开放图片回复。': 'لم تُفعّل الخدمة ردود الصور.',
    '该模型不支持图片生成。': 'لا يدعم هذا النموذج إنشاء الصور.',
    '服务未开放图片生成。': 'لم تُفعّل الخدمة إنشاء الصور.',
    '该模型不支持图片编辑。': 'لا يدعم هذا النموذج تحرير الصور.',
    '服务未开放图片编辑。': 'لم تُفعّل الخدمة تحرير الصور.',
    '该模型不支持文字生成视频。': 'لا يدعم هذا النموذج إنشاء فيديو من نص.',
    '服务未开放文字生成视频。': 'لم تُفعّل الخدمة إنشاء فيديو من نص.',
    '该模型不支持图片生成视频。': 'لا يدعم هذا النموذج إنشاء فيديو من صورة.',
    '服务未开放图片生成视频。': 'لم تُفعّل الخدمة إنشاء فيديو من صورة.',
    '该模型不支持视频编辑。': 'لا يدعم هذا النموذج تحرير الفيديو.',
    '服务未开放视频编辑。': 'لم تُفعّل الخدمة تحرير الفيديو.',
    '该模型不支持视频续写。': 'لا يدعم هذا النموذج متابعة الفيديو.',
    '服务未开放视频续写。': 'لم تُفعّل الخدمة متابعة الفيديو.',
    '该模型不支持语音合成。': 'لا يدعم هذا النموذج تركيب الكلام.',
    '服务未开放语音合成。': 'لم تُفعّل الخدمة تركيب الكلام.',
    '该模型不支持音乐生成。': 'لا يدعم هذا النموذج إنشاء الموسيقى.',
    '服务未开放音乐生成。': 'لم تُفعّل الخدمة إنشاء الموسيقى.',
    '该模型不支持此操作。': 'لا يدعم هذا النموذج هذه العملية.',
    '服务未开放此操作。': 'لم تُفعّل الخدمة هذه العملية.',
    '该模型不支持图片输入。': 'لا يقبل هذا النموذج الصور.',
    '请添加图片。': 'أضف صورًا.',
    '该模型不支持音频输入。': 'لا يقبل هذا النموذج مقاطع صوتية.',
    '请添加音频。': 'أضف مقطعًا صوتيًا.',
    '该模型不支持视频输入。': 'لا يقبل هذا النموذج الفيديو.',
    '请添加视频。': 'أضف فيديو.',
    '该模型不支持文字输入。': 'لا يقبل هذا النموذج النص.',
    '请添加文字。': 'أضف نصًا.',
    '该模型不支持音色输入。': 'لا يقبل هذا النموذج صوتًا.',
    '请添加音色。': 'أضف صوتًا.',
    '该模型不支持参考音频输入。': 'لا يقبل هذا النموذج صوتًا مرجعيًا.',
    '请添加参考音频。': 'أضف صوتًا مرجعيًا.',
    '该模型不支持风格说明输入。': 'لا يقبل هذا النموذج وصف أسلوب.',
    '请添加风格说明。': 'أضف وصف أسلوب.',
    '该模型不支持参考文本输入。': 'لا يقبل هذا النموذج نصًا مرجعيًا مفرّغًا.',
    '请添加参考文本。': 'أضف نصًا مرجعيًا مفرّغًا.',
    '该模型不支持选区输入。': 'لا يقبل هذا النموذج تحديدًا.',
    '请添加选区。': 'أضف تحديدًا.',
    '该模型不支持标注参考图片输入。': 'لا يقبل هذا النموذج مرجع تعليق توضيحي.',
    '请添加标注参考图片。': 'أضف مرجع تعليق توضيحي.',
    '该模型不支持素材输入。': 'لا يقبل هذا النموذج إدخالات.',
    '请添加素材。': 'أضف إدخالات.',
    '该模型不支持参考图片输入。': 'لا يقبل هذا النموذج صورًا مرجعية.',
    '请添加参考图片。': 'أضف صورًا مرجعية.',
    '该模型不支持首帧图片输入。': 'لا يقبل هذا النموذج صورة إطار أول.',
    '请添加首帧图片。': 'أضف صورة إطار أول.',
    '该模型不支持尾帧图片输入。': 'لا يقبل هذا النموذج صورة إطار أخير.',
    '请添加尾帧图片。': 'أضف صورة إطار أخير.',
    '该模型不支持参考视频输入。': 'لا يقبل هذا النموذج فيديو مرجعيًا.',
    '请添加参考视频。': 'أضف فيديو مرجعيًا.',
    '该模型不支持编辑源视频输入。': 'لا يقبل هذا النموذج فيديو مصدر للتحرير.',
    '请添加编辑源视频。': 'أضف فيديو مصدر للتحرير.',
    '该模型不支持视频编辑蒙版输入。': 'لا يقبل هذا النموذج قناع تحرير فيديو.',
    '请添加视频编辑蒙版。': 'أضف قناع تحرير فيديو.',
    '该模型不支持音频编辑蒙版输入。': 'لا يقبل هذا النموذج قناع تحرير صوت.',
    '请添加音频编辑蒙版。': 'أضف قناع تحرير صوت.',
    '图片尺寸不符合服务要求。': 'لا تستوفي أبعاد الصورة متطلبات الخدمة.',
    '图片宽度不符合服务要求。': 'لا يستوفي عرض الصورة متطلبات الخدمة.',
    '图片高度不符合服务要求。': 'لا يستوفي ارتفاع الصورة متطلبات الخدمة.',
    '时长不符合服务要求。': 'لا تستوفي المدة متطلبات الخدمة.',
    '音色不符合服务要求。': 'لا يستوفي الصوت متطلبات الخدمة.',
    '语速不符合服务要求。': 'لا تستوفي سرعة الكلام متطلبات الخدمة.',
    '语言不符合服务要求。': 'لا تستوفي اللغة متطلبات الخدمة.',
    '帧率不符合服务要求。': 'لا يستوفي معدل الإطارات متطلبات الخدمة.',
    '帧数不符合服务要求。': 'لا يستوفي عدد الإطارات متطلبات الخدمة.',
    '音频生成选项不符合服务要求。': 'لا يستوفي إعداد إنشاء الصوت متطلبات الخدمة.',
    '所选参数不符合服务要求。': 'لا تستوفي المعلمة المحددة متطلبات الخدمة.',
    '视频生成模式不符合服务要求。': 'لا يستوفي وضع مهمة الفيديو متطلبات الخدمة.',
    '画面比例不符合服务要求。': 'لا تستوفي نسبة العرض إلى الارتفاع متطلبات الخدمة.',
}
_INPUTS_AR = {
    '图片': 'صور',
    '音频': 'مقطع صوتي',
    '视频': 'فيديو',
    '文字': 'نص',
    '音色': 'صوت',
    '参考音频': 'صوت مرجعي',
    '风格说明': 'وصف أسلوب',
    '参考文本': 'نص مرجعي مفرّغ',
    '选区': 'تحديد',
    '标注参考图片': 'مرجع تعليق توضيحي',
    '素材': 'إدخالات',
    '参考图片': 'صور مرجعية',
    '首帧图片': 'صورة إطار أول',
    '尾帧图片': 'صورة إطار أخير',
    '参考视频': 'فيديو مرجعي',
    '编辑源视频': 'فيديو مصدر للتحرير',
    '视频编辑蒙版': 'قناع تحرير فيديو',
    '音频编辑蒙版': 'قناع تحرير صوت',
}


def constraint_rejection(reason, details):
    """The same specific diagnostic for admission and frozen execution checks."""
    code = 'capability_unavailable'
    roles = {'image': '图片', 'audio': '音频', 'video': '视频', 'text': '文字',
             'voice': '音色', 'reference_audio': '参考音频', 'instructions': '风格说明',
             'reference_text': '参考文本', 'mask_image': '选区', 'reference_image': '参考图片',
             'first_frame': '首帧图片', 'last_frame': '尾帧图片', 'reference_video': '参考视频',
             'source_video': '编辑源视频', 'video_noise_mask': '视频编辑蒙版', 'audio_noise_mask': '音频编辑蒙版'}
    name = roles.get(details.get('input'), '素材')
    if reason == 'input_count_exceeded':
        if details['input'] == 'image':
            return 'image_input_count', f"最多支持 {details['maximum']} 张图片，当前为 {details['actual']} 张。"
        message = f"最多支持 {details['maximum']} 个{name}输入，当前为 {details['actual']} 个。"
    elif reason == 'input_unsupported':
        message = f'该模型不支持{name}输入。'
    elif reason == 'required_inputs_missing':
        if 'inputs' in details:
            choices = '或'.join(roles.get(role, '素材') for role in details['inputs'])
            message = f'请提供{choices}。'
        elif 'minimum' in details and 'actual' in details:
            message = f"{name}输入数量不足：至少需要 {details['minimum']}，当前请求提供 {details['actual']}。"
        else:
            message = f'请添加{name}。'
    else:
        parameter = {'size': '图片尺寸', 'width': '图片宽度', 'height': '图片高度', 'duration': '时长', 'seconds': '时长',
                     'voice': '音色', 'speed': '语速', 'language': '语言', 'fps': '帧率',
                     'num_frames': '帧数', 'generate_audio': '音频生成选项',
                     'task': '视频生成模式', 'aspect_ratio': '画面比例'}.get(details.get('parameter'), '所选参数')
        message = f'{parameter}不符合服务要求。'
    return code, message


def english_capability_message(message):
    if message in _MESSAGES:
        return _MESSAGES[message]
    count = re.fullmatch(r'(.+)输入数量不足：至少需要 (\d+)，当前请求提供 (\d+)。', message)
    if count and count[1] in _INPUTS:
        return f'Not enough inputs ({_INPUTS[count[1]]}): at least {count[2]} required; this request provides {count[3]}.'
    count = re.fullmatch(r'最多支持 (\d+) 张图片，当前为 (\d+) 张。', message)
    if count:
        return f'Up to {count[1]} images; {count[2]} added.'
    count = re.fullmatch(r'该工具需要 (\d+) 张来源图片。', message)
    if count:
        return f'This tool requires {count[1]} source images.'
    count = re.fullmatch(r'最多支持 (\d+) 个(.+)输入，当前为 (\d+) 个。', message)
    if count and count[2] in _INPUTS:
        return f'Up to {count[1]} {_INPUTS[count[2]]} inputs; {count[3]} added.'
    if message.startswith('请提供') and message.endswith('。'):
        roles = message[3:-1].split('或')
        if all(role in _INPUTS for role in roles):
            return 'Provide ' + ' or '.join(_INPUTS[role] for role in roles) + '.'
    return None


def arabic_capability_message(message):
    if message in _MESSAGES_AR:
        return _MESSAGES_AR[message]
    count = re.fullmatch(r'(.+)输入数量不足：至少需要 (\d+)，当前请求提供 (\d+)。', message)
    if count and count[1] in _INPUTS_AR:
        return f'مدخلات غير كافية ({_INPUTS_AR[count[1]]}): يلزم {count[2]} على الأقل؛ يوفر هذا الطلب {count[3]}.'
    count = re.fullmatch(r'最多支持 (\d+) 张图片，当前为 (\d+) 张。', message)
    if count:
        return f'حتى {count[1]} من الصور؛ أُضيفت {count[2]}.'
    count = re.fullmatch(r'该工具需要 (\d+) 张来源图片。', message)
    if count:
        return f'تتطلب هذه الأداة {count[1]} من الصور المصدرية.'
    count = re.fullmatch(r'最多支持 (\d+) 个(.+)输入，当前为 (\d+) 个。', message)
    if count and count[2] in _INPUTS_AR:
        return f'حتى {count[1]} من مدخلات {_INPUTS_AR[count[2]]}؛ أُضيف {count[3]}.'
    if message.startswith('请提供') and message.endswith('。'):
        roles = message[3:-1].split('或')
        if all(role in _INPUTS_AR for role in roles):
            return 'قدّم ' + ' أو '.join(_INPUTS_AR[role] for role in roles) + '.'
    return None
