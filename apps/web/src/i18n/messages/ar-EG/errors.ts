export const errors = {
  "errors.generationFailure.higgsfieldAccount":
    "تغيّر معرّف مفتاح Higgsfield API. استعد الاتصال الأصلي قبل استرداد هذه المهمة.",
  "errors.rules.referenceDuration":
    "يجب أن يكون كل مقطع فيديو أو صوت مرجعي بين {minimum} و{maximum} ثانية. ولا يمكن أن يتجاوز إجمالي كل نوع وسائط {maximum} ثانية.",
  "errors.rules.imageQualityUnsupported":
    "النموذج المحدد لا يدعم جودة الصورة هذه. اختر «تلقائي» أو نموذجًا آخر.",
  "errors.generationFailure.policy":
    "رفض المزوّد الموجّه أو الصور المرجعية وفق سياسة المحتوى لديه. عدّل المدخلات قبل التوليد مرة أخرى.",
  "errors.archive.identityConflict":
    "يشير مورد منطقي واحد في الخط الزمني إلى ملفات أو بيانات وصفية متعارضة.",
  "errors.archive.textResourceMissing":
    "خط الخط الزمني أو مصدر النص «{title}» مفقود. استعده قبل التصدير.",
  "errors.archive.integrity": "فشل التحقق من سلامة أصول الأرشيف.",
  "errors.export.textUnsupported":
    "لا يستطيع FCPXML الحفاظ على نص الخط الزمني. استخدم الحزمة الأصلية القابلة للتحرير أو MP4.",
  "errors.timeline.capabilityUnsupported":
    "يتطلب هذا الخط الزمني إمكانية غير مدعومة.",
  "errors.render.fontLoad": "تعذّر تحميل الخط «{title}».",
  "errors.render.fontMissing": "خط الخط الزمني «{fontId}» مفقود.",
  "errors.render.fontBudget": "يجب ألا يتجاوز إجمالي خطوط الخط الزمني 64 MiB.",
  "errors.render.fontCoverage": "الخط المحدد لا يغطي كل حروف النص.",
  "errors.tools.error.submissionUnknown":
    "قبول طلب التوليد غير معروف. تحقق مما إذا كان المزوّد قد استلمه قبل الإرسال مرة أخرى؛ ولن يُعاد إرساله تلقائيًا.",
  "errors.data.timelineShape":
    "حجم الخط الزمني أو معدل إطاراته أو مساراته غير صالحة.",
  "errors.data.timelineAssets":
    "تقبل مكتبة وسائط الخط الزمني الصور أو الفيديو أو الصوت الصالحة فقط.",
  "errors.data.timelineTrack":
    "معرّف مسار في الخط الزمني أو نوعه أو قائمة مقاطعه غير صالحة.",
  "errors.data.timelineClip":
    "مقطع في الخط الزمني أو نقطتا بدايته ونهايته في المصدر أو سرعته أو مستوى صوته غير صالحة.",
  "errors.data.timelineOutPoint":
    "يمتد مقطع إلى ما بعد المدة المعروفة للوسائط.",
  "errors.data.timelineVisualKind":
    "تقبل المسارات البصرية الصور أو الفيديو فقط؛ ويتبع التوقيت ترتيب المقاطع.",
  "errors.data.timelineStill":
    "تستخدم الصور الثابتة مدة عرضها، لا نقطة بداية في المصدر أو سرعة.",
  "errors.data.timelineAudio":
    "تحتاج المقاطع الصوتية إلى وسائط صوتية وبداية غير سالبة في الخط الزمني.",
  "errors.data.timelineOverlap":
    "لا يمكن أن تتداخل المقاطع على مسار الصوت نفسه. عدّل البداية أو استخدم مسارًا آخر.",
  "errors.data.timelineVisualTrack":
    "يجب أن يحتوي الخط الزمني على مسار بصري واحد بالضبط.",
  "errors.data.subject":
    "وصف الشخصية أو الوسائط الداعمة لها غير صالحة؛ يُسمح بثلاث صور داعمة كحد أقصى.",
  "errors.data.subjectMain":
    "يجب أن تكون الوسائط الرئيسية للشخصية صورة أو فيديو.",
  "errors.data.subjectVoice": "يجب أن يكون صوت الشخصية صوتًا.",
  "errors.data.subjectAuxiliary": "يجب أن تكون الوسائط الداعمة للشخصية صورًا.",
  "errors.data.subjectOrder":
    "أضف الوسائط الرئيسية للشخصية قبل الصور الداعمة أو الصوت.",
  "errors.data.subjectVideoExtras":
    "لا يمكن أن تتضمن شخصية الفيديو صورًا إضافية أو صوتًا منفصلًا.",
  "errors.data.subjectLibrary": "سجل مصدر مكتبة الشخصيات غير صالح.",
  "errors.data.subjectDuplicateAsset":
    "لا يمكن أن تشير الشخصية إلى معرّف الأصل نفسه مرتين.",
  "errors.data.subjectDuplicateNode":
    "لا يمكن أن تشير الشخصية إلى عقدة اللوحة نفسها مرتين.",
  "errors.data.subjectVideoDuration":
    "لا يمكن أن يكون فيديو الشخصية أطول من 15 ثانية.",
  "errors.data.subjectVoiceDuration":
    "يجب أن يكون صوت الشخصية 15 ثانية أو أقل.",
  "errors.data.stack": "مراجع المكدّس أو الاختيار النشط غير صالحة.",
  "errors.data.tool": "نوع الأداة أو قائمة حقولها غير صالحة.",
  "errors.data.toolFields":
    "تسمح حقول الأداة بـ32 قيمة كحد أقصى، كل منها حتى 256 حرفًا.",
  "errors.data.toolProvenance": "معرّف مصدر الأداة غير صالح.",
  "errors.data.paletteKind":
    "البيانات الوصفية للوحة الألوان صالحة لأداة لوحة الألوان فقط.",
  "errors.data.paletteName": "اسم لوحة الألوان غير صالح.",
  "errors.data.paletteSource":
    "يجب أن يكون مصدر لوحة الألوان URI تخزين خامًا، لا رابط ويب.",
  "errors.data.externalType": "يجب أن تستخدم العقد الخارجية نوع منصّة الإخراج.",
  "errors.data.externalVersion":
    "يجب أن يكون معرّف إصدار منصّة الإخراج الخارجية سلسلة عشرية من نوع uint64.",
  "errors.data.node":
    "عنوان العقدة أو موجّهها أو وسائطها أو إعداداتها غير صالحة.",
  "errors.data.contentReference": "مرجع محتوى مهيكل غير صالح.",
  "errors.data.contentLimit": "يتجاوز المحتوى المهيكل حد الطول أو المراجع.",
  "errors.data.mentionRange": "نطاق مرجع محتوى غير صالح.",
  "errors.data.agent": "إعدادات الوكيل غير صالحة.",
  "errors.data.evidence": "سجل مدخلات التوليد غير صالح.",
  "errors.data.media": "حجم بكسلات الوسائط أو مدتها غير صالحة.",
  "errors.data.taskDraft": "مسودة مهمة الأداة غير صالحة.",
  "errors.data.localStage": "المنصّة المحلية غير صالحة.",
  "errors.data.imageCrop": "مستند تحرير الصورة غير صالح.",
  "errors.data.layers": "محتوى الطبقات القابلة للتحرير غير صالح.",
  "errors.rules.firstLastReference":
    "لا يقبل وضع الإطار الأول/الأخير مراجع فيديو أو صوت.",
  "errors.rules.videoSubject":
    "لا يمكن أن تكون شخصية الفيديو مرجعًا إلا لعقدة فيديو.",
  "errors.rules.firstLastImage":
    "يتطلب وضع الإطار الأول/الأخير عقد صور لوسائط الإطارات.",
  "errors.rules.subjectEmpty": "ليس لدى الشخصية وسائط صالحة للاستخدام بعد.",
  "errors.rules.subjectReference":
    "النموذج أو الوضع الحالي لا يقبل وسائط من شخصية.",
  "errors.rules.nodeKind": "الخدمة المحلية لا تقبل نوع العقدة هذا بعد.",
  "errors.rules.textEmpty": "عقدة النص فارغة.",
  "errors.rules.textReference": "النموذج الحالي لا يقبل مراجع نصية.",
  "errors.rules.videoContinuation":
    "لا يمكن أن يكون الفيديو إلا المقطع السابق في وضع الاستكمال.",
  "errors.rules.videoReference": "النموذج الحالي لا يقبل مراجع فيديو.",
  "errors.rules.kindReference": "النموذج الحالي لا يقبل مراجع {kind}.",
  "errors.rules.mediaMissing": "لم تُستورد الوسائط أو فُقدت.",
  "errors.rules.modelMissing":
    "حُذف إعداد النموذج المحدد أو لم يُحمّل. اختره مرة أخرى في الإعدادات.",
  "errors.rules.modelKind":
    "نوع النموذج لا يناسب هذه العقدة. اختر نموذجًا آخر.",
  "errors.rules.depthModel":
    "نموذج عمق الفيديو مخصص لالتقاط حركة العمق فقط. اختر نموذج توليد.",
  "errors.rules.bodyModel":
    "تُستخدم نماذج الجسم ثلاثية الأبعاد لتخطيط حركة الفيديو فقط. اختر نموذج توليد.",
  "errors.rules.transcriptionModel":
    "نموذج النسخ مخصص لتوليد الموسيقى من مرجع فقط. اختر نموذج توليد موسيقى.",
  "errors.rules.segmentationModel":
    "نموذج التجزئة البصرية مخصص للتحديد والتجزئة والعزل فقط. اختر نموذج توليد.",
  "errors.rules.promptRequired": "أدخل موجّه التوليد.",
  "errors.rules.layoutReferences":
    "لا يمكن الجمع بين JSON تخطيط MOSS ومراجع نصية. ضع المتطلبات في JSON أو أزل المراجع النصية.",
  "errors.rules.promptTooLong":
    "يقبل هذا النموذج حتى {limit} حرف في الموجّه. قصّر الموجّه وحاول مرة أخرى.",
  "errors.rules.musicStyle": "صِف أسلوب الموسيقى.",
  "errors.rules.speechText": "أدخل النص المراد توليده صوتيًا.",
  "errors.rules.productViews":
    "هذه الخدمة لا تدعم إعداد عرض المنتج من ثلاث زوايا. استخدم الإنشاء الحر.",
  "errors.rules.imageSize":
    "محول الصور لا يدعم النسبة أو الحجم المحدد. اختر مرة أخرى.",
  "errors.rules.musicModel":
    "النموذج المحدد مخصص لتوليد الموسيقى. اختر نموذجًا آخر.",
  "errors.rules.musicDuration":
    "يجب أن تكون مدة الموسيقى بين {min} و{max} ثانية.",
  "errors.rules.lyricsLimit": "يمكن أن تكون كلمات الأغنية 5,000 حرف كحد أقصى.",
  "errors.rules.referenceMusic":
    "نموذج الموسيقى المحدد لا يدعم الموسيقى المرجعية. استخدم YuE2 أو افصل المرجع.",
  "errors.rules.transcriptionRequired":
    "تحتاج الموسيقى المرجعية إلى نسخ أولًا. أضف نموذج نسخ في اتصالات النماذج (نقطة اتصال نسخ vLLM-Omni).",
  "errors.rules.speechOnly":
    "خدمة الكلام الحالية تدعم تحويل النص إلى كلام فقط.",
  "errors.rules.voiceId":
    "أدخل معرّف صوت تدعمه الخدمة (حروف أو أرقام أو نقاط أو شرطات سفلية أو شرطات).",
  "errors.rules.voiceRequired":
    "أدخل Voice ID صالحًا من مكتبة أصوات الخدمة قبل التوليد.",
  "errors.rules.videoLinkInvalid": "يجب أن يكون رابط الفيديو العام عنوان http(s).",
  "errors.rules.videoLinkScope": "يُستخدم رابط الفيديو العام فقط لكلام Seed Audio أو الدبلجة.",
  "errors.rules.dubbingSource": "تحتاج الدبلجة إلى فيديو متصل أو رابط فيديو عام يستطيع Ark جلبه.",
  "errors.rules.outputVideoSource": "يحتاج الفيديو المعاد صوته القابل للتشغيل إلى فيديو متصل أو رابط فيديو عام.",
  "errors.rules.referencesUnsupported":
    "هذا النموذج لا يدعم المراجع. افصل المراجع قبل التوليد.",
  "errors.generationFailure.voiceNotFound":
    "لم يُعثر على الصوت أو غير متاح لهذا الحساب. اختر صوتًا متاحًا في مكتبة الأصوات.",
  "errors.rules.audioDisable": "محول الفيديو لا يدعم تعطيل الصوت المولّد.",
  "errors.rules.duration": "النموذج لا يدعم المدة المحددة. اختر مرة أخرى.",
  "errors.rules.resolution":
    "النموذج أو وضع المرجع لا يدعم الدقة المحددة. اختر مرة أخرى.",
  "errors.rules.videoMode": "النموذج لا يدعم وضع الفيديو المحدد.",
  "errors.rules.lastFrame":
    "الخدمة الحالية تدعم إطارًا أول فقط. أزل الإطار الأخير.",
  "errors.rules.lastFrameMissing":
    "وسائط الإطار الأخير مفصولة أو مفقودة. اخترها مرة أخرى.",
  "errors.rules.firstFrameMissing":
    "وسائط الإطار الأول مفصولة أو مفقودة. اخترها مرة أخرى.",
  "errors.rules.controlSource":
    "يحتاج التحكم في البنية إلى فيديو تحكم واحد بالضبط (مثل فيديو عمق لشخص)",
  "errors.rules.controlAudio": "التحكم في البنية لا يقبل مراجع صوتية",
  "errors.rules.controlDuration":
    "يجب أن يكون فيديو التحكم بين {low} و{high} ثانية",
  "errors.rules.continuationSource":
    "يحتاج الاستكمال إلى فيديو ولّدته خدمة H3 الحالية كمقطع سابق.",
  "errors.rules.keyframeUnsupported":
    "هذا النموذج لا يدعم الإطارات المفتاحية. امسح الأوقات على الصور أو اختر نموذجًا آخر.",
  "errors.rules.keyframeCount": "حتى {limit} إطار مفتاحي.",
  "errors.rules.keyframeTime":
    "يجب أن يكون الإطار المفتاحي قبل نهاية الفيديو ({seconds} ث).",
  "errors.rules.keyframeDuplicate":
    "لا يمكن أن يقع إطاران مفتاحيان على الإطار نفسه. اجعل بين وقتيهما 1/24 ثانية على الأقل.",
  "errors.rules.keyframeReference":
    "تحتاج الإطارات المفتاحية أيضًا إلى صورة مرجعية واحدة غير مثبّتة على الأقل أو فيديو مرجعي.",
  "errors.rules.serviceInputLimit":
    "حتى {limit} من مدخلات {kind}؛ حاليًا {current}.",
  "errors.rules.referenceLimit":
    "مراجع {kind} كثيرة جدًا لهذا النموذج (الحد: {limit}).",
  "errors.rules.referenceFileSize": "يتجاوز ملف مرجعي حد الحجم في النموذج.",
  "errors.rules.referenceBudget":
    "يتجاوز إجمالي حجم المراجع ميزانية طلب النموذج.",
  "errors.rules.referenceCount": "مراجع كثيرة جدًا لهذا النموذج.",
  "errors.rules.kindImage": "صورة",
  "errors.rules.kindVideo": "فيديو",
  "errors.rules.kindAudio": "صوت",
  "errors.rules.kindText": "نص",
  "errors.rules.kindSubject": "شخصية",
  "errors.storage.json": "تعذّر تحليل JSON اللوحة: {reason}",
  "errors.storage.document": "إصدار اللوحة أو معرّفها أو عنوانها غير صالح.",
  "errors.storage.arrays": "تنقص اللوحة مصفوفة العقد أو الحواف.",
  "errors.storage.viewport":
    "يجب أن يكون تكبير اللوحة بين {min} و{max}، وأن تكون الإحداثيات أرقامًا منتهية.",
  "errors.storage.settings": "إعدادات توليد اللوحة غير صالحة.",
  "errors.storage.hidden": "تنسيق المصدر المخفي غير صالح.",
  "errors.storage.node":
    "معرّف عقدة أو نوعها أو موضعها أو حجمها أو حقل تجميعها غير صالح.",
  "errors.storage.duplicateNode": "معرّف عقدة مكرر: {id}",
  "errors.storage.nodeDetail": "العقدة {id}: {reason}",
  "errors.storage.stackRoot": "يجب أن يبقى المكدّس عند جذر اللوحة.",
  "errors.storage.stackMembers":
    "يجب أن يكون أعضاء المكدّس عقدًا جذرية مستقلة قابلة للإشارة إليها وليست جزءًا من مكدّس آخر.",
  "errors.storage.parentMissing": "أصل العقدة {id} غير موجود أو ليس مجموعة.",
  "errors.storage.parentCycle": "تحتوي سلسلة مجموعات العقدة {id} على دورة.",
  "errors.storage.edge": "حافة ذات شكل غير صالح أو تشير إلى عقدة مفقودة.",
  "errors.storage.duplicateEdge": "معرّف حافة مكرر: {id}",
  "errors.storage.frameReference":
    "يجب أن يشير الإطاران الأول والأخير إلى عقد موصّلة.",
  "errors.storage.toolDraft": "تشير مسودة الأداة إلى عقدة مفقودة.",
  "errors.storage.projectFrames":
    "تشير إعدادات المشروع إلى إطار أول أو أخير مفقود.",
  "errors.storage.transientBlob":
    "ما تزال الوسائط «{title}» تستخدم رابط blob مؤقتًا. حوّله إلى رابط بيانات قبل الحفظ حتى لا يضيع عند التحديث.",
  "errors.storage.serialize":
    "تعذّر تسلسل اللوحة. قلّل وسائط المشروع أو قسّم المشروع: {reason}",
  "errors.storage.unknown": "خطأ غير معروف",
  "errors.backend.projectRequired": "افتح مشروعًا محليًا أولًا.",
  "errors.backend.selectionAborted": "تغيّر المشروع. أعد فتح أداة التحديد.",
  "errors.backend.openFailed":
    "تعذّر فتح المشروع: {error}. وتعذّر على المشروع السابق استعادة صلاحية التحرير: {restore}",
  "errors.backend.snapshotMismatch": "هوية لقطة المشروع غير متطابقة.",
  "errors.backend.subscribeFailed": "تعذّر الاشتراك في التغييرات.",
  "errors.backend.eventMismatch": "هوية حدث المشروع غير متطابقة.",
  "errors.backend.uploadFailed": "تعذّر رفع الوسائط. تحقق من تنسيقها وحجمها.",
  "errors.backend.assetIdentity": "لم يُعد تسجيل الوسائط هوية ثابتة.",
  "errors.backend.taskMissing": "المهمة غير موجودة.",
  "errors.backend.taskBasisChanged":
    "تغيّرت مدخلات المهمة. راجع المهمة مرة أخرى.",
  "errors.backend.noGenerationConfig": "ليس لهذه العقدة إعداد توليد.",
  "errors.backend.resultMissing":
    "ملف النتيجة مفقود أو تغيّر. تحقق من الملف المحلي.",
  "errors.backend.resultCurrent": "نتيجة التوليد المحددة حاليًا",
  "errors.backend.resultNode": "النتيجة المعروضة كعقدة منفصلة",
  "errors.backend.resultHistory": "نتيجة توليد سابقة",
  "errors.backend.resultCandidate": "النتيجة المحفوظة كمرشّحة",
  "errors.backend.mediaEmpty": "ليس في الوسائط محتوى قابل للقراءة.",
  "errors.backend.mediaReadFailed": "تعذّرت قراءة الوسائط.",
  "errors.backend.unsupportedGeneration": "هذه العقدة لا تدعم إعدادات التوليد.",
  "errors.backend.assemblyMissing":
    "لم تعد وسائط الشخصية أو مقطع الخط الزمني لحافة تجميع موجودة.",
  "errors.backend.toolSourceMissing":
    "لم يُحفظ مصدر الأداة أو تغيّر. أعد فتح المحرر.",
  "errors.backend.editorCommand": "يتطلب هذا المحرر أمرًا مخصصًا.",
  "errors.backend.openUnifiedProject": "افتح المشروع الموحّد أولًا.",
  "errors.backend.materialReference":
    "لا يمكن أن تقبل عقدة وسائط مرجع توليد مباشرة.",
  "errors.backend.fixedReferenceMissing":
    "إصدار المرجع المثبّت مفقود أو تغيّر محتواه.",
  "errors.backend.savingResult": "جارٍ حفظ النتيجة. حاول مرة أخرى بعد قليل.",
  "errors.backend.editSourceUnsaved": "لم يُحفظ مصدر التحرير.",
  "errors.backend.notDirectorStage": "هذه ليست منصّة إخراج قابلة للنشر.",
  "errors.backend.noRealMedia": "ليس في مصدر التحرير وسائط حقيقية.",
  "errors.backend.priorResultSaved":
    "حُفظت نتيجة سابقة؛ ولم يُرسل هذا الإخراج. راجعه وطبّقه مرة أخرى.",
  "errors.backend.blankReference": "لا يمكن استخدام نص فارغ كمرجع.",
  "errors.backend.sourceChanged": "تغيّر المصدر المحدد. اختره مرة أخرى.",
  "errors.backend.projectNotOpen":
    "المشروع ليس في قائمة المشاريع القابلة للفتح. تحقق من ملف المشروع وحاول مرة أخرى.",
  "errors.backend.untitled": "لوحة بدون عنوان",
  "errors.backend.untitledSuffix": "لوحة بدون عنوان ({suffix})",
  "errors.backend.generationTask": "مهمة توليد",
  "errors.backend.importCanvas": "لوحة مستوردة",
  "errors.backend.selectionFile": "edited-selection.png",
  "errors.backend.toolSelectionFile": "tool-selection.png",
  "errors.backend.paletteSourceTitle": "مصدر لوحة الألوان",
  "errors.backend.referenceFallback": "مرجع",
  "errors.videoCapabilities.durationFormat":
    "أدخل ثوانٍ كاملة أو نطاقات، مثل 4-10,15.",
  "errors.videoCapabilities.durationRange":
    "يجب أن تكون المدد 1–60 ثانية، ولا يمكن أن يبدأ نطاق بعد أن ينتهي.",
  "errors.videoCapabilities.outputCount": "أعدّ 1–20 ملف إخراج.",
  "errors.videoCapabilities.resolutionName":
    "اسم دقة غير صالح، مثل 480P أو 720P أو 4K.",
  "errors.videoCapabilities.pixelPair":
    "أدخل عرض البكسلات وارتفاعها معًا، أو اتركهما فارغين معًا.",
  "errors.videoCapabilities.pixelRequired":
    "يحتاج هذا المحول إلى عرض وارتفاع بكسلات صريحين (لا يمكن اشتقاق إلا H3 480P و768P من المستوى).",
  "errors.videoCapabilities.pixelUnsupported":
    "يطلب OpenRouter الفيديو بدرجة الدقة ونسبة العرض إلى الارتفاع بدلًا من عرض وارتفاع بكسلات صريحين.",
  "errors.videoCapabilities.pixelBounds":
    "يجب أن يكون عرض المنظر الأفقي وارتفاعه عددين صحيحين من 64 إلى 8192، والعرض على الأقل بقدر الارتفاع، وأن يطابقا خطوة محاذاة البكسلات.",
  "errors.videoCapabilities.duplicateResolution": "لا يمكن تكرار الدقات.",
  "errors.videoCapabilities.defaultOutput":
    "يجب أن تنتمي الدقة والمدة الافتراضيتان إلى ملف إخراج مُعلن.",
  "errors.tools.saveBeforeSubmit": "احفظ إعدادات الأداة قبل إرسال المهمة.",
  "errors.tools.taskCancelled": "أُلغيت المهمة.",
  "errors.tools.taskIncomplete": "لم تكتمل مهمة الأداة.",
  "errors.tools.resultRetry":
    "فشلت قراءة النتيجة مؤقتًا؛ جارٍ إعادة المحاولة تلقائيًا.",
  "errors.tools.resultMissing": "ملف النتيجة مفقود؛ وسجل المهمة محفوظ.",
  "errors.tools.resultReadFailed": "تعذّرت قراءة النتيجة: {error}",
  "errors.tools.addedToCanvas": "أُضيف إلى اللوحة",
  "errors.tools.sourceChanged":
    "تغيّر المصدر. النتيجة محفوظة في السجل ويمكن وضعها مرة أخرى.",
  "errors.tools.waitingForCanvas": "بانتظار الإضافة إلى اللوحة",
  "errors.tools.selectionAsset": "تحديد",
  "errors.tools.annotationAsset": "تعليق التحرير",
  "errors.tools.phase.prepare": "جارٍ تجهيز الوسائط",
  "errors.tools.phase.stopping": "جارٍ الإيقاف",
  "errors.tools.phase.outpaint": "جارٍ توسيع الإطار",
  "errors.tools.phase.describeEdit": "جارٍ التحرير من الوصف",
  "errors.tools.phase.detail": "جارٍ تحسين التفاصيل ({current}/{total})",
  "errors.tools.phase.upscaleEdge": "جارٍ التكبير إلى {edge}px",
  "errors.tools.phase.selection": "جارٍ تطبيق التحديد",
  "errors.tools.phase.cutout": "جارٍ كشف الشخصية وقصّها",
  "errors.tools.phase.boxObjects":
    "جارٍ كشف العناصر المؤطّرة ({current}/{total})",
  "errors.tools.phase.recognize": "جارٍ التعرف على «{label}»",
  "errors.tools.phase.background": "جارٍ ملء الخلفية",
  "errors.tools.phase.removeFill": "جارٍ الإزالة والملء",
  "errors.tools.phase.newView": "جارٍ توليد منظر جديد",
  "errors.tools.phase.relight": "جارٍ إعادة الإضاءة",
  "errors.tools.phase.generateTitle": "جارٍ توليد {title} ({current}/{total})",
  "errors.tools.phase.productScene": "جارٍ دمج المنتج والمشهد",
  "errors.tools.phase.poster": "جارٍ توليد الملصق المتحرك",
  "errors.tools.phase.redraw": "جارٍ إعادة الرسم",
  "errors.tools.phase.redrawCount": "جارٍ إعادة الرسم ({current}/{total})",
  "errors.tools.phase.compose": "جارٍ تركيب النتيجة",
  "errors.tools.phase.organizeVideo": "جارٍ تجهيز الفيديو",
  "errors.tools.phase.track": "جارٍ كشف «{labels}» وتتبّعها",
  "errors.tools.phase.matteVideo": "جارٍ تركيب فيديو العزل",
  "errors.tools.phase.depth": "جارٍ تقدير العمق لكل إطار",
  "errors.tools.phase.structureReference": "جارٍ تصيير مرجع البنية",
  "errors.tools.phase.trackPeople": "جارٍ تتبّع الأشخاص",
  "errors.tools.phase.camera": "جارٍ تقدير الكاميرا والمشهد",
  "errors.tools.phase.bodies": "جارٍ إعادة بناء الأجسام ثلاثية الأبعاد",
  "errors.tools.phase.blockout": "جارٍ تصيير تخطيط الحركة",
  "errors.tools.phase.separateAudio": "جارٍ فصل المسار الصوتي",
  "errors.tools.phase.upscaleVideo": "جارٍ تكبير الفيديو",
  "errors.tools.phase.interpolate": "جارٍ الاستيفاء إلى {fps} إطار/ثانية",
  "errors.tools.phase.save": "جارٍ حفظ النتيجة",
  "errors.tools.phase.generic": "جارٍ معالجة الوسائط…",
  "errors.tools.error.interrupted":
    "أُعيد تشغيل الخدمة وقُطعت المهمة. أرسلها مرة أخرى.",
  "errors.tools.error.cancelled": "أُلغي.",
  "errors.tools.error.structureReferenceDuration":
    "يحتاج مرجع البنية إلى مقطع لا يزيد على 30 ثانية. قصّ الفيديو أولًا.",
  "errors.tools.error.structureReferenceFrames":
    "يعالج مرجع البنية 2048 إطارًا كحد أقصى في المرة الواحدة. قصّ الفيديو أو اخفض معدل إطاراته أولًا.",
  "errors.tools.error.structureReferenceMisaligned":
    "أعاد التتبّع أو العمق عدد إطارات مختلفًا عن الفيديو، فلا يمكن محاذاة الإطارات. حاول مرة أخرى.",
  "errors.tools.error.blockoutDuration":
    "يحتاج تخطيط حركة الفيديو إلى مقطع لا يزيد على 30 ثانية. قصّ الفيديو أولًا.",
  "errors.tools.error.blockoutFrames":
    "يعالج تخطيط حركة الفيديو 2048 إطارًا كحد أقصى في المرة الواحدة. قصّ الفيديو أو اخفض معدل إطاراته أولًا.",
  "errors.tools.error.blockoutPeople":
    "يعالج تخطيط حركة الفيديو 8,192 إطار-شخص كحد أقصى (يُحسب كل شخص في كل إطار مرة واحدة) في المرة الواحدة. قصّ الفيديو أو استخدم لقطة بأشخاص أقل.",
  "errors.tools.error.blockoutMisaligned":
    "يختلف التتبّع والفيديو في عدد الإطارات أو حجم الصورة، فلا يمكن محاذاتهما إطارًا بإطار. أعد تصدير الفيديو كملف MP4 بترميز H.264 ومعدل إطارات ثابت وعالج ذلك.",
  "errors.tools.error.failed":
    "فشلت الأداة. تحقق من الوسائط والمعلمات وحاول مرة أخرى.",
  "errors.tools.error.resultProcessing":
    "فشلت معالجة النتيجة المولّدة. تحقق من بروتوكول الخدمة؛ ولن يُعاد إرسالها تلقائيًا.",
  "errors.tools.error.modelChanged":
    "تغيّر إعداد نموذج مهمة الأداة المقبولة. ابدأ محاولة جديدة.",
  "errors.tools.error.cancelUnconfirmed": "إلغاء المزوّد غير مؤكد.",
  "errors.tools.error.generic": "لم تكتمل مهمة الأداة. حاول مرة أخرى.",
  "errors.tools.error.conceptTranslation":
    "تعذّرت ترجمة «{label}» إلى اسم عنصر بالإنجليزية. أدخل وصفًا إنجليزيًا قصيرًا أو تحقق من نموذج المحادثة المستخدم للترجمة.",
  "errors.tools.error.depthUnreachable": "تعذّر الاتصال بنموذج العمق. لم يُرسَل أي طلب عمق. تحقق من الخدمة وإعادة توجيه المنفذ، ثم حاول مرة أخرى.",
  "errors.tools.error.noVideoMatch":
    "تعذّر العثور على «{label}» في الفيديو. جرّب وصفًا مختلفًا.",
  "errors.tools.error.localStopped": "توقفت المعالجة المحلية.",
  "errors.tools.error.serviceInterrupted":
    "قُطعت الخدمة. سجلات التنفيذ محفوظة؛ ولن تُعاد توليد المهمة تلقائيًا.",
  "errors.tools.error.serviceInterruptedRemote":
    "قُطعت الخدمة. سجلات التنفيذ محفوظة؛ تحقق من حالة المزوّد. ولن تُعاد توليد المهمة تلقائيًا.",
  "errors.tools.needCapabilities":
    "وصّل نموذجًا بهذه الإمكانيات: {capabilities}.",
  "errors.tools.needSelectionModel":
    "وصّل نموذج تجزئة صور لكشف التحديدات تلقائيًا؛ وما يزال بإمكانك رسم واحد يدويًا.",
  "errors.tools.taskMessage.stopping":
    "جارٍ الإيقاف؛ بانتظار انتهاء العملية الحالية بأمان.",
  "errors.tools.taskMessage.notApplicable": "لم يُرسل أي استدعاء نموذج.",
  "errors.tools.taskMessage.notRequired":
    "انتهى استدعاء النموذج؛ والنتائج والسجلات الحالية محفوظة.",
  "errors.tools.taskMessage.notRequested": "لم يُرسل أي طلب إلغاء إلى المزوّد.",
  "errors.tools.taskMessage.requested":
    "أُرسل طلب الإلغاء؛ بانتظار تأكيد المزوّد.",
  "errors.tools.taskMessage.confirmed": "أكّد المزوّد الإلغاء.",
  "errors.tools.taskMessage.unsupported":
    "المزوّد لا يدعم الإلغاء وقد يستمر في التشغيل.",
  "errors.tools.taskMessage.unknown":
    "نتيجة إلغاء المزوّد غير معروفة. تحقق من المهمة الأصلية؛ ولا تُعد إرسالها مباشرة.",
  "errors.tools.taskMessage.stopped": "توقفت المعالجة المحلية. {detail}",
  "errors.tools.taskMessage.cancelledHistory":
    "وُسم إدخال السجل بأنه ملغي دون تأكيد المزوّد.",
  "errors.tools.taskMessage.interruptedUnknown":
    "بعض نتائج استدعاءات النموذج غير معروفة. تحقق من المهمة الأصلية.",
  "errors.tools.taskMessage.interruptedRunning":
    "ما تزال مهمة المزوّد قيد التشغيل.",
  "errors.tools.taskMessage.interruptedEnded":
    "انتهت استدعاءات النموذج؛ وسجلات التنفيذ والنتائج المسجلة محفوظة.",
  "errors.tools.taskMessage.interrupted":
    "قُطع التنفيذ. {detail}ولن يُعاد توليده تلقائيًا.",
  "errors.backend.sourceMediaChanged": "تغيّرت وسائط المصدر. اخترها مرة أخرى.",
  "errors.backend.editSaving": "جارٍ حفظ التحرير. حاول مرة أخرى بعد قليل.",
  "errors.backend.saveConflict":
    "حُدّثت العقدة ويتعارض هذا التحرير مع الإصدار الجديد. صدّر النسخة غير المحفوظة، ثم حمّل إصدار الخادم لمراجعته.",
  "errors.backend.editChangedAfterSave":
    "حُفظ التحرير، لكن محتواه تغيّر بعد ذلك. المسودة محفوظة؛ أعد فتحها للتحقق من أحدث إصدار.",
  "errors.backend.priorEditSaved":
    "أُكّد حفظ التحرير السابق. لم تُرسل هذه المسودة؛ راجعها وطبّقها مرة أخرى.",
  "errors.backend.mediaFallback": "وسائط",
  "errors.backend.imageRead": "تعذّرت قراءة صورة المصدر. استوردها مرة أخرى.",
  "errors.backend.readTimeout": "انتهت مهلة القراءة. حاول مرة أخرى.",
  "errors.backend.timelineSourceMissing": "مصدر الخط الزمني غير موجود.",
  "errors.backend.priorToolUnconfirmed":
    "لم يُؤكّد إرسال الأداة السابق بعد. استعلم عن المهمة الأصلية أولًا.",
  "errors.results.projectChanged":
    "تغيّر المشروع، فلم تُكتب النتيجة إلى اللوحة.",
  "errors.results.sourceDeleted":
    "حُذفت عقدة المصدر، فلم تُكتب النتيجة إلى اللوحة.",
  "errors.results.sourceTypeChanged":
    "تغيّر نوع عقدة المصدر، فلم تُكتب النتيجة إلى اللوحة.",
  "errors.results.sourceMediaChanged":
    "تغيّرت وسائط المصدر أو غير متاحة. أعد فتح الأداة.",
  "errors.results.sourceLocked": "عقدة المصدر مقفلة. افتح قفلها أولًا.",
  "errors.results.sourceLockedHistory":
    "عقدة المصدر مقفلة؛ وما تزال النتيجة محفوظة في سجل التوليد.",
  "errors.results.kindMismatch": "نتيجة التوليد لا تطابق نوع وسائط العقدة.",
  "errors.results.mediaChangedHistory":
    "تغيّرت وسائط العقدة؛ وما تزال النتيجة محفوظة في سجل التوليد.",
  "errors.results.identityMismatch": "هوية نتيجة الأداة غير متطابقة.",
  "errors.results.noMedia": "لا تحتوي النتيجة على وسائط صالحة.",
  "errors.results.draftMismatch": "مسودة التحرير لا تطابق عقدة المصدر.",
  "errors.results.identityExists": "توجد عقدة نتيجة بهذه الهوية.",
  "errors.results.invalidResult": "هوية نتيجة الأداة أو وسائطها غير صالحة.",
  "errors.results.nodeModifiedHistory":
    "عُدّلت عقدة النتيجة أو قُفلت أو أُزيلت؛ والنتيجة محفوظة في السجل.",
  "errors.results.nodeModified":
    "عُدّلت عقدة النتيجة؛ والنتيجة محفوظة في السجل.",
  "errors.media.cancelled": "أُلغيت معالجة الوسائط.",
  "errors.media.readFailed": "تعذّرت قراءة ملف النتيجة.",
  "errors.media.seekFailed": "تعذّر التقديم في الفيديو.",
  "errors.media.seekTimeout": "انتهت مهلة التقديم في الفيديو.",
  "errors.media.noRecorder":
    "هذا المتصفح لا يستطيع إعادة ترميز الفيديو محليًا؛ يلزم captureStream وMediaRecorder.",
  "errors.media.cropRange": "نطاق قصّ الفيديو غير صالح.",
  "errors.media.noCaptureStream":
    "هذا المتصفح لا يدعم captureStream في Canvas اللازم لقصّ الفيديو.",
  "errors.media.noEncoder": "ليس في هذا المتصفح مرمّز WebM متاح.",
  "errors.media.noData": "لم ينتج ترميز الفيديو أي بيانات.",
  "errors.media.stopFailed": "تعذّر إيقاف ترميز الفيديو.",
  "errors.media.playbackInterrupted": "قُطع تشغيل الفيديو؛ ولم يُنتج أي قصّ.",
  "errors.media.paused": "توقف التشغيل مؤقتًا أثناء التسجيل، فتوقفت المعالجة.",
  "errors.media.drawFailed": "فشل رسم إطار الفيديو؛ ولم يُنتج أي قصّ.",
  "errors.media.timeout":
    "انتهت مهلة تشغيل الفيديو أو تسجيله. تحقق من الوسائط وحاول مرة أخرى.",
  "errors.media.stalled": "تعطّل تشغيل الفيديو؛ ولم يُنتج شيء. حاول مرة أخرى.",
  "errors.media.reencodeFailed": "فشلت إعادة ترميز الفيديو.",
  "errors.videoAction.options": "اختر خيارًا تدعمه هذه العملية.",
  "errors.videoAction.duration":
    "انتظر حتى تُعرف مدة الفيديو، ثم اختر نطاقًا صالحًا.",
  "errors.videoAction.prompt": "صِف التغيير الذي تريده.",
  "errors.videoAction.minDuration":
    "يحتاج تحرير الفيديو إلى وسائط مدتها 4–30 ثانية.",
  "errors.videoAction.maskSource": "اختر فيديو قناع من اللوحة.",
  "errors.videoAction.depthDuration":
    "يحتاج التقاط حركة العمق إلى وسائط لا تزيد على 30 ثانية.",
  "errors.videoAction.structureReferenceDuration":
    "يحتاج مرجع البنية إلى وسائط لا تزيد على 30 ثانية.",
  "errors.videoAction.blockoutDuration":
    "يحتاج تخطيط حركة الفيديو إلى وسائط لا تزيد على 30 ثانية.",
  "errors.videoAction.audioDescription": "صِف الصوت المراد فصله.",
  "errors.videoAction.confirmSubtitles": "أكّد إزالة الترجمات.",
  "errors.videoAction.frameNotReady":
    "لم يُفكّ ترميز إطار الفيديو الحالي بعد. انتظر والتقط مرة أخرى.",
  "errors.videoAction.canvas": "المتصفح لا يستطيع إنشاء لوحة لالتقاط الإطارات.",
  "errors.videoAction.videoRead": "تعذّرت قراءة ملف الفيديو.",
  "errors.videoAction.preciseDecode":
    "هذا المتصفح لا يستطيع فك ترميز الإطارين الأول والأخير لهذا الفيديو بدقة.",
  "errors.videoAction.frameDecode": "فشل فك ترميز إطار الفيديو.",
  "errors.videoAction.frameExport": "فشل تصدير إطار الفيديو.",
  "errors.videoAction.audioRead": "تعذّرت قراءة المسار الصوتي للفيديو.",
  "errors.videoAction.firstFrame": "الإطار الأول",
  "errors.videoAction.lastFrame": "الإطار الأخير",
  "errors.videoAction.audioTrack": "المسار الصوتي",
  "errors.videoAction.cropTitle": "قصّ الإطار",
  "errors.videoAction.trimTitle": "قصّ المدة",
  "errors.videoAction.mp4TrimFailed":
    "تعذّر ترميز المقطع المحدد كـMP4. تحقق من فيديو المصدر أو اختر WebM.",
  "errors.text.noAgent": "أعدّ نموذج وكيل واختره في الإعدادات أولًا.",
  "errors.text.promptRequired": "أدخل طلب توليد.",
  "errors.text.maxTokens": "يجب أن يكون أقصى طول للإخراج 1–32768.",
  "errors.text.unsupportedKind": "الوكيل الحالي لا يدعم نوع وسائط {title}.",
  "errors.text.referenceUnavailable": "الوسائط المرجعية غير متاحة: {title}",
  "errors.text.referenceLimit": "يتجاوز عدد المراجع حد نموذج الوكيل الحالي.",
  "errors.text.projectChanged":
    "تغيّر المشروع؛ ونتيجة النص محفوظة في سجل التوليد.",
  "errors.text.sourceChanged":
    "حُذف مصدر النص أو تغيّر؛ والنتيجة محفوظة في سجل التوليد.",
  "errors.text.locked": "عقدة النص مقفلة؛ والنتيجة محفوظة في سجل التوليد.",
  "errors.text.bodyChanged":
    "تغيّر متن العقدة؛ والنتيجة محفوظة في سجل التوليد.",
  "errors.text.nodeMissing": "لم تعد عقدة النص موجودة.",
  "errors.operations.pasteOffset": "يجب أن تكون إزاحة اللصق رقمًا منتهيًا.",
  "errors.operations.stackCopy":
    "يجب أن يتضمن المكدّس المنسوخ العقد التي يشير إليها.",
  "errors.operations.duplicateEdge": "معرّف حافة مكرر.",
  "errors.operations.copyEdge":
    "يجب أن ينتمي طرفا حافة منسوخة إلى العقد المنسوخة.",
  "errors.operations.stackSelection": "يتطلب إنشاء مكدّس تحديد 2–50 عقدة.",
  "errors.operations.stackMembers":
    "يجب أن يكون أعضاء المكدّس عقدًا قابلة للإشارة إليها، غير مقفلة وغير مجمّعة وليست جزءًا من مكدّس آخر.",
  "errors.operations.stackInvalid":
    "مرجع المكدّس غير صالح، أو عضو ينتمي بالفعل إلى مكدّس آخر.",
  "errors.operations.stackLocked": "لا يمكن إضافة عقد مقفلة إلى مكدّس.",
  "errors.operations.stackUnlock": "افتح قفل العقد التي تريد إزالتها أولًا.",
  "errors.mask.size": "حجم القناع لا يطابق صورة المصدر. حاول مرة أخرى.",
  "errors.mask.sizeShort": "حجم القناع لا يطابق صورة المصدر.",
  "errors.mask.recognized": {
    zero: "لم يُتعرف على أي عنصر. ارسم إطارًا حول الشخصية أو صِفها بدقة أكبر.",
    one: "تم التعرف على عنصر واحد. عدّله بالتحديد السريع أو الفرشاة أو الممحاة.",
    two: "تم التعرف على عنصرين. عدّلهما بالتحديد السريع أو الفرشاة أو الممحاة.",
    few: "تم التعرف على {count} عناصر. عدّلها بالتحديد السريع أو الفرشاة أو الممحاة.",
    many: "تم التعرف على {count} عنصرًا. عدّلها بالتحديد السريع أو الفرشاة أو الممحاة.",
    other: "تم التعرف على {count} عنصر. عدّلها بالتحديد السريع أو الفرشاة أو الممحاة.",
  },
  "errors.mask.none":
    "لم يُتعرف على أي عناصر. ارسم إطارًا حول الشخصية أو صِفها بدقة أكبر.",
  "errors.mask.failed":
    "فشل التعرف على الشخصية. حاول مرة أخرى أو ارسم القناع يدويًا.",
  "errors.mask.selectFirst":
    "شغّل التعرف التلقائي أو ارسم إطارًا حول الشخصية أولًا، ثم انقر عنصرًا لضبط التحديد.",
  "errors.mask.noObject":
    "لا يوجد عنصر متعرف عليه هنا. أضف واحدًا بإطار أو بالرسم.",
  "errors.mask.removed": "أُزيل هذا العنصر.",
  "errors.mask.added": "أُضيف هذا العنصر.",
  "errors.nodeAction.extendNeedsVideo": "يتطلب تمديد فيديو عقدة فيديو موجودة.",
  "errors.nodeAction.extendPrompt":
    "مدّد 5 ثوانٍ من نهاية الفيديو المرجعي، مع الحفاظ على استمرارية الأشخاص والمشهد والحركة.",
  "errors.nodeAction.extendTitle": "تمديد",
  "errors.nodeAction.gridRange":
    "يحتاج التقسيم الشبكي إلى 1–7 صفوف و1–7 أعمدة، منتجًا صورتين على الأقل.",
  "errors.nodeAction.gridPixels":
    "لا يمكن أن يتجاوز عددا الصفوف والأعمدة أبعاد بكسلات الصورة.",
  "errors.nodeAction.gridImage":
    "يتطلب التقسيم الشبكي عقدة صورة قابلة للقراءة.",
  "errors.nodeAction.gridCanvas": "المتصفح لا يستطيع إنشاء لوحة لتقسيم الصورة.",
  "errors.nodeAction.gridEncode": "فشل ترميز نتيجة تقسيم الصورة.",
  "errors.nodeAction.gridTitle": "تقسيم شبكي · الصف {row}، العمود {column}",
  "errors.export.range": "الوقت خارج نطاق تصدير FCPXML.",
  "errors.export.missingMedia":
    "ليس للوسائط «{title}» ملف، فلا يمكن تصدير حزمة الوسائط الكاملة.",
  "errors.export.emptyTimeline": "أضف مقاطع إلى الخط الزمني أولًا.",
  "errors.export.fpsRange": "معدل إطارات المشروع خارج النطاق النسبي لـFCPXML.",
  "errors.export.frameRange": "الخط الزمني خارج نطاق عدد إطارات FCPXML.",
  "errors.export.clipShort":
    "المقطع «{title}» أقصر من إطار مشروع واحد ولا يمكن تصديره.",
  "errors.export.zipEntries": "يتجاوز عدد الوسائط حد ZIP32.",
  "errors.export.zipName": "اسم ملف في حزمة الوسائط غير صالح أو مكرر.",
  "errors.export.zipSize":
    "تتجاوز حزمة الوسائط حد 4 GiB في ZIP32. قسّم الخط الزمني.",
  "errors.export.zipDirectory": "يتجاوز دليل حزمة الوسائط حد ZIP32.",
  "errors.export.missingFile": "ليس لـ«{title}» ملف وسائط.",
  "errors.export.notLocal":
    "«{title}» ليست وسائط محلية. استورد ملف الوسائط أولًا.",
  "errors.export.readFailed": "تعذّرت قراءة «{title}»: {status}",
  "errors.export.emptyFile": "«{title}» فارغ، فلم تُصدّر حزمة الوسائط.",
  "errors.export.readme":
    "OpenDirector FCPXML 1.10\nاستخرج المجلد كله، ثم استورد project.fcpxml وحافظ على مسارات الوسائط النسبية.\nيشمل الوسائط الأصلية ونقطتي بداية المقاطع ونهايتها وترتيبها وسرعتها ومستوى صوتها وكتمها ومسارات صوتية متعددة؛ ولا تُحوّل الوسائط.\nتستطيع برامج المونتاج التي تدعم FCPXML قراءته؛ ويحدد الإصدار الدقيق ودعم برنامج ترميز المصدر توافق الاستيراد. ولا يدّعي هذا الاستيراد المباشر إلى مشاريع Premiere أو CapCut الأصلية.\nيقرأ التطبيق المستقبِل معدل الإطارات والقنوات ومعدل العينات الحقيقية؛ وتتحاذى حدود المقاطع مع إطارات مشروع كاملة، بينما تستخدم نقط بداية المصدر ونقط تغيير السرعة دقة الميكروثانية.\nمعيار FCPXML: https://developer.apple.com/documentation/professional-video-applications/creating-fcpxml-documents\n",
  "errors.zip.path": "مسار غير صالح داخل الأرشيف: {path}",
  "errors.zip.exportSize":
    "يتجاوز التصدير حد حجم الأرشيف الواحد. قسّم المشروع وحاول مرة أخرى.",
  "errors.zip.unsupportedExtract":
    "هذا المتصفح لا يستطيع استخراج ملفات .canvas.",
  "errors.zip.damaged": "الأرشيف تالف ولا يمكن استخراجه.",
  "errors.zip.notCanvas": "الملف ليس أرشيف .canvas صالحًا.",
  "errors.zip.directoryRange": "دليل الأرشيف خارج حدود الملف.",
  "errors.zip.directoryDamaged": "دليل الأرشيف تالف ولا يمكن قراءته.",
  "errors.zip.encrypted": "محتوى الأرشيف مشفّر: {name}",
  "errors.zip.zip64": "أرشيفات ZIP64 غير مدعومة بعد.",
  "errors.zip.entryDamaged": "إدخال في الأرشيف تالف ولا يمكن قراءته.",
  "errors.zip.entryRange": "إدخال في الأرشيف خارج حدود الملف.",
  "errors.zip.unsupportedMethod":
    "يستخدم الأرشيف طريقة ضغط غير مدعومة: {method}",
  "errors.zip.checksum": "فشل المجموع الاختباري لإدخال الأرشيف: {name}",
  "errors.model.duplicateNode": "معرّف عقدة مكرر: {id}",
  "errors.model.nodeSize":
    "يجب أن يكون عرض العقدة وارتفاعها موجبين، وأن تكون الإحداثيات أرقامًا منتهية.",
  "errors.model.move": "يجب أن تكون إحداثيات النقل أرقامًا منتهية.",
  "errors.model.duplicateEdge": "معرّف حافة مكرر: {id}",
  "errors.model.edgeEnds": "يجب أن يكون طرفا حافة عقدتين في اللوحة الحالية.",
  "errors.model.untitled": "لوحة بدون عنوان",
  "errors.archive.readMedia":
    "تعذّرت قراءة وسائط اللوحة، فلم تُصدّر نسخة غير مكتملة.",
  "errors.archive.mediaFallback": "وسائط",
  "errors.archive.canvasFallback": "لوحة",
  "errors.archive.transientMedia":
    "ما تزال وسائط اللوحة تستخدم رابطًا مؤقتًا، فلم تُصدّر نسخة غير مكتملة.",
  "errors.archive.noManifest":
    "هذا ليس أرشيف لوحة OpenDirector: ملف manifest.json مفقود.",
  "errors.archive.manifestInvalid":
    "تعذّر تحليل manifest.json في أرشيف اللوحة.",
  "errors.archive.notCanvas":
    "هذا ليس أرشيف لوحة OpenDirector؛ ولم يُستورد شيء.",
  "errors.archive.versionInvalid": "إصدار تنسيق أرشيف اللوحة غير صالح.",
  "errors.archive.versionNewer":
    "صُدّرت هذه اللوحة بإصدار OpenDirector أحدث (التنسيق v{version}) ولا يستطيع هذا الإصدار قراءتها.",
  "errors.archive.missingDocument": "ينقص الأرشيف ملف لوحته: {path}",
  "errors.archive.documentInvalid": "تعذّر تحليل JSON اللوحة؛ ولم يُستورد شيء.",
  "errors.archive.transientReference":
    "تشير اللوحة إلى روابط وسائط مؤقتة؛ والأرشيف تالف ولم يُستورد شيء.",
  "errors.archive.missingMedia":
    "الوسائط التي تشير إليها اللوحة مفقودة: {entry}؛ ولم يُستورد شيء.",
  "errors.upload.kindImage": "صورة",
  "errors.upload.kindVideo": "فيديو",
  "errors.upload.kindAudio": "صوت",
  "errors.upload.kindText": "نص",
  "errors.upload.kindMismatch":
    "هذه العقدة تقبل وسائط {kind} فقط، ونوع الملف المرفوع غير مطابق.",
  "errors.upload.unsupported": "هذه العملية لا تدعم نوع الوسائط هذا.",
  "errors.upload.size": "يتجاوز الملف المرجعي حد الحجم ({kib} KiB).",
  "errors.read.assetNotReadable":
    "تعذّرت قراءة هذا الأصل. اختر DOCX أو XLSX أو CSV أو أصلًا نصيًا حتى 64 KB (65,536 بايت).",
  "errors.read.csvEncoding":
    "تعذّرت قراءة ترميز ملف CSV هذا. احفظه بترميز UTF-8 ثم حاول مرة أخرى.",
  "errors.read.csvInvalid":
    "ملف CSV غير صالح. تحقّق من علامات الاقتباس غير المغلقة أو صدّر الملف مرة أخرى كنص مفصول بفواصل.",
  "errors.read.csvEmpty":
    "لا يحتوي ملف CSV هذا على محتوى قابل للقراءة. أضف بيانات ثم حاول مرة أخرى.",
  "errors.read.csvLimit":
    "يتجاوز ملف CSV أو نتيجة قراءته حد 64 KiB. قسّمه إلى ملفات أصغر ثم حاول مرة أخرى.",
  "errors.read.csvPageInput":
    "تتطلب القراءة على صفحات أصل CSV في المشروع. اختر ملف CSV أو أزل خيار القراءة على صفحات.",
  "errors.read.csvCursor":
    "المؤشر غير صالح أو تغيّر إصدار الملف. ابدأ قراءة ملف CSV الحالي من الصفحة الأولى.",
  "errors.read.csvRecordLimit":
    "يتجاوز سجل CSV واحد حد الصفحة. قسّم السجل الطويل ثم حاول مرة أخرى.",
  "errors.read.xlsxInvalid":
    "تعذّرت قراءة مصنف العمل هذا. تحقّق من سلامته واحفظ نسخة غير مشفّرة ثم حاول مرة أخرى.",
  "errors.read.xlsxEmpty":
    "لا توجد خلايا قابلة للقراءة في الأوراق المرئية. تحقّق من المحتوى أو أظهر الورقة المطلوبة.",
  "errors.read.xlsxLimit":
    "يتجاوز مصنف العمل حد القراءة. قسّم الأوراق أو قلّص نطاق البيانات ثم حاول مرة أخرى.",
  "errors.upload.docxSize":
    "لا يمكن أن تتجاوز سيناريوهات DOCX حد 8 MiB، بما في ذلك حدود القراءة الداخلية. اضغط الصور أو قسّم المستند حسب المشهد ثم حاول مرة أخرى.",
  "errors.upload.docxInvalid":
    "تعذّر تحليل ملف DOCX هذا. افتحه في Word وتأكد من صيغته واحفظ نسخة DOCX غير مشفّرة ثم حاول مرة أخرى.",
  "errors.upload.docxEmpty":
    "لم يُعثر على فقرات نصية قابلة للقراءة في ملف DOCX. حوّل النص الموجود في الصور أو الجداول إلى فقرات نصية ثم حاول مرة أخرى.",
  "errors.upload.docxTextLimit":
    "يتجاوز نص DOCX حد القراءة البالغ 64 KiB. قسّم السيناريو حسب المشهد ثم حاول مرة أخرى.",
  "errors.pendingRef.unsupported":
    "لا يمكن استخدام هذا النوع كمرجع محادثة بعد.",
  "errors.pendingRef.mediaMissing": "الوسائط مفقودة. استعد الملف الأصلي أولًا.",
  "errors.pendingRef.noAsset":
    "لا يوجد أصل محفوظ بعد. ارفع أو احفظ نصًا أو انتظر انتهاء التوليد.",
  "errors.pendingRef.blankNode": "عقدة فارغة",
  "errors.pendingRef.limit":
    "يمكن إضافة {count} عناصر مرجعية كحد أقصى في المرة الواحدة؛ ولم يُدرج شيء.",
  "errors.pendingRef.textLimit": "المتن محدود بـ{max} حرف؛ ولم يُدرج شيء.",
  "errors.pendingRef.batchSuffix": "لم يُدرج شيء.",
  "errors.refs.cancelled": "أُلغي تحديد المصدر.",
  "errors.refs.cancelledWithSaved":
    "أُلغي تحديد المصدر. {count} عناصر مسجلة محفوظة في وسائط المشروع، ولم تُدرج أي مراجع.",
  "errors.refs.uploadFailed": "فشل الرفع",
  "errors.refs.uploadFailedWithSaved":
    "{error} سُجّل {count} عناصر ويمكن اختيارها من وسائط المشروع؛ ولم تُدرج أي مراجع.",
  "errors.refs.pickerAria": "اختر مصدر مرجع موجود",
  "errors.refs.pickerTitle": "اختر مصدر مرجع موجود",
  "errors.refs.pickerHint":
    "لدى عدة مصادر محتوى ملف متطابق. اختر المصدر المراد تتبّعه.",
  "errors.refs.existing": "مصدر موجود",
  "errors.refs.projectAsset": "وسائط المشروع",
  "errors.refs.cancel": "إلغاء",
  "errors.preview.aria": "معاينة {name}",
  "errors.preview.unavailable": "لا يمكن معاينة هذه الوسائط الآن",
  "errors.preview.empty": "لا توجد وسائط قابلة للمعاينة",
  "errors.preview.loading": "جارٍ تحميل المعاينة…",
  "errors.preview.emptyText": "(نص فارغ)",
  "errors.preview.longText": "النص طويل؛ افتح العقدة لقراءته.",
  "errors.preview.secondsUnit": "{value} ث",
  "errors.connections.reference": "حافة مرجع",
  "errors.connections.delete": "حذف هذه الحافة",
  "errors.download.invalidUrl":
    "رابط الوسائط المضمّنة غير صالح ولا يمكن تنزيله.",
  "errors.download.corrupt":
    "بيانات الوسائط المضمّنة تالفة؛ ولا يمكن إنشاء ملف التنزيل.",
  "errors.download.fallbackName": "وسائط",
  "errors.stage.motionIdle": "وقوف",
  "errors.stage.motionWalk": "مشي",
  "errors.stage.motionRun": "جري",
  "errors.stage.motionWave": "تلويح",
  "errors.stage.invalidMotion": "إعدادات حركة الشخصية غير صالحة.",
  "errors.stage.invalidMotionValue":
    "حركة الشخصية أو سرعتها أو سعتها غير صالحة.",
  "errors.history.invalidFormat": "تنسيق سجل التوليد غير صالح.",
  "errors.history.invalidField": "حقل في سجل التوليد غير صالح.",
  "errors.history.invalidResume": "معلومات استرداد مهمة السجل غير صالحة.",
  "errors.history.invalidOwner": "ملكية نتيجة سجل التوليد غير صالحة.",
  "errors.history.invalidRequest": "طلب السجل غير صالح.",
  "errors.history.noMedia": "ليس في نتيجة السجل وسائط يمكن حفظها.",
  "errors.history.waiting": "بانتظار انتهاء مهمة سابقة على الخدمة نفسها.",
  "errors.history.querying": "جارٍ التحقق من تقدم المهمة الأصلية.",
  "errors.history.cancelled": "أُلغيت المهمة.",
  "errors.history.interrupted": "قُطعت مهمة الخدمة.",
  "errors.generationFailure.input": "رفضت خدمة التوليد المدخلات أو المعلمات.",
  "errors.generationFailure.reference": "رفضت خدمة التوليد الوسائط المرجعية.",
  "errors.generationFailure.authentication":
    "فشلت مصادقة خدمة التوليد. تحقق من مفتاح API في الإعدادات.",
  "errors.generationFailure.permission":
    "رفضت خدمة التوليد الوصول. تحقق من صحة مفتاح API وصلاحيته، وراجع صلاحيات النموذج وسياسات أمان الخدمة.",
  "errors.generationFailure.quota": "رصيد حساب النموذج أو حصة خطته غير كافية.",
  "errors.generationFailure.rateLimit":
    "خدمة النموذج مشغولة أو تحدّ الطلبات. حاول مرة أخرى لاحقًا. وللدفعات، اخفض التزامن أو معدل الطلبات وانتظر أطول بين المحاولات.",
  "errors.generationFailure.temporary": "خدمة التوليد غير متاحة مؤقتًا.",
  "errors.generationFailure.provider":
    "تعذّر على خدمة التوليد إكمال هذه العملية.",
  "errors.generationFailure.submissionUnknown":
    "نتيجة الإرسال غير معروفة. تحقق من المزوّد قبل إعادة المحاولة.",
  "errors.generationFailure.local": "فشل تجهيز التوليد المحلي.",
  "errors.generationFailure.protocol":
    "أعادت خدمة التوليد نتيجة غير معروفة أو غير مكتملة.",
  "errors.generationFailure.audioSubtitleEncoding":
    "يجب أن يستخدم ملف الترجمات ترميز UTF-8.",
  "errors.generationFailure.audioSubtitleFormat":
    "يجب أن تكون الترجمات SRT صالحة: يحتاج كل مقطع ترجمة إلى سطر توقيت بداية --> نهاية.",
  "errors.generationFailure.audioSubtitleOrder":
    "يجب أن تتزايد أوقات بداية مقاطع الترجمة بترتيب الملف.",
  "errors.generationFailure.audioSubtitleRange":
    "يجب أن يقع الخط الزمني للترجمات ضمن مدة الفيديو المرجعي.",
  "errors.generationFailure.audioSubtitleScope":
    "يُستخدم ملف الترجمات فقط عند دبلجة فيديو مرجعي.",
  "errors.generationFailure.audioSubtitleTransport":
    "يحتاج ملف الترجمات إلى عنوان قابل للجلب. أعدّ تخزين الكائنات قبل الدبلجة بالترجمات.",
  "errors.generationFailure.audioStorageRequired":
    "تحتاج هذه المهمة إلى تخزين كائنات أولًا. لا تستطيع Ark جلب الوسائط إلا من عنوان تستطيع الوصول إليه. املأ مفتاح الوصول والمفتاح السري والحاوية والمنطقة في إعدادات الخدمة، ثم أعد المحاولة.",
  "errors.generationFailure.audioStorageUpload":
    "تعذّر رفع الوسائط إلى تخزين الكائنات. تحقق من الحاوية والمنطقة ومفاتيح الوصول، ثم أعد المحاولة.",
  "errors.generationFailure.audioDubbingSource":
    "تحتاج الدبلجة إلى فيديو مصدر لإعادة صوته.",
  "errors.generationFailure.audioVoiceScope":
    "ينطبق اختيار الصوت على توليد الكلام أو المرجع الصوتي فقط. تحتفظ الدبلجة بصوت المصدر وليس للفصل صوت.",
  "errors.generationFailure.audioOutputVideoScope":
    "يحتاج فيديو معاد صوته قابل للتشغيل إلى فيديو مرجعي مع توليد كلام أو مرجع صوتي.",
  "errors.generationFailure.audioSeparationVideo":
    "يقبل فصل المسارات مدخلًا صوتيًا واحدًا ولا فيديو.",
  "errors.generationFailure.audioVideoExclusive": "استخدم فيديو متصلًا أو رابط فيديو عامًا، لا كليهما.",
  "errors.generationFailure.audioVideoLinkUrl": "يجب أن يكون رابط الفيديو عنوان http(s) عامًا لا يشير إلى شبكة خاصة.",
  "errors.generationFailure.audioVideoLinkDuration": "يجب أن يشير رابط الفيديو إلى فيديو مدته من 4 ثوانٍ إلى 6 دقائق.",
  "errors.generationFailure.audioVideoLinkSize": "الفيديو المنزَّل أكبر من 50 MB. استخدم مقطعًا أقصر أو ارفع الفيديو.",
  "errors.generationFailure.audioVideoLinkUnsupported": "لا يمكن تحويل هذه الصفحة إلى ملف فيديو. استخدم رابط فيديو مباشرًا أو ارفع الفيديو.",
  "errors.generationFailure.audioVideoLinkDownload": "تعذّر تنزيل الفيديو. تحقق أن الصفحة عامة وقابلة للتشغيل ثم حاول مجددًا.",
  "errors.generationFailure.audioVideoLinkStorage": "تحويل رابط صفحة ويب يحتاج إلى تخزين كائنات. هيّئه، أو استخدم رابط فيديو مباشرًا أو فيديو مرفوعًا.",
  "errors.generationFailure.download": "تعذّر تنزيل النتيجة المولّدة.",
  "errors.generationFailure.downloadAddress":
    "رابط النتيجة غير صالح أو يُحلّ إلى عنوان غير عام، فتوقف التنزيل. تحقق من رابط نتيجة الخدمة أو إعدادات DNS لديك، ثم استأنف التنزيل الأصلي.",
  "errors.generationFailure.notFoundTask":
    "تعذّر على المزوّد العثور على هذه المهمة.",
  "errors.generationFailure.notFoundEndpoint":
    "نقطة اتصال التوليد أو النموذج غير موجودة.",
  "errors.generationFailure.cancelled": "أُلغيت مهمة المزوّد.",
  "errors.generationFailure.expired": "انتهت صلاحية مهمة المزوّد.",
  "errors.generationFailure.failed": "فشلت مهمة التوليد.",
  "errors.generationFailure.referenceAudio":
    "لا يمكن استخدام مرجع صوتي وحده. أضف صورة مرجعية.",
  "errors.generationFailure.referenceUnsupported":
    "رفض المزوّد نوع المرجع أو تركيبة المدخلات.",
  "errors.generationFailure.privacy":
    "رفض المزوّد الصورة المرجعية لأنها قد تحتوي على شخص حقيقي.",
  "errors.generationFailure.sensitiveInput":
    "وسم المزوّد المدخلات كمحتوى حساس ورفض التوليد. غيّر الموجّه أو الوسائط المرجعية قبل التوليد مرة أخرى.",
  "errors.generationFailure.sensitiveOutput":
    "وسم المزوّد المحتوى المولّد كحساس وحجبه. عدّل الموجّه أو الوسائط المرجعية قبل التوليد مرة أخرى.",
  "errors.history.failed": "فشل التوليد. تحقق من سجل الخدمة.",
  "errors.connection.endpointMissing": "لم تعد العقدة موجودة",
  "errors.connection.sourceEmpty":
    "ليس في هذه العقدة محتوى بعد. ارفع أو ولّد محتوى أولًا.",
  "errors.connection.targetMaterial":
    "لا يمكن أن تتلقى عقدة وسائط مراجع توليد. وصّل عقدة توليد.",
  "errors.connection.locked": "افتح قفل العقدة أو مجموعتها أولًا",
  "errors.connection.self": "لا يمكن أن تشير عقدة إلى نفسها",
  "errors.connection.duplicate": "موصّلة بالفعل",
  "errors.connection.sourceType": "عقدة الهدف لا تقبل هذا النوع من الوسائط",
  "errors.connection.targetType": "هذه العقدة لا تقبل المراجع",
  "errors.connection.capacity": "بُلغ حد المراجع",
  "errors.connection.frameCapacity":
    "يقبل وضع الإطار الأول/الأخير عقدتي صور كحد أقصى. افصل الحواف الزائدة أولًا.",
  "errors.connection.subjectMode":
    "يمكن أن تحتوي الشخصية على فيديو واحد، أو صورة رئيسية واحدة وثلاث صور إضافية كحد أقصى. أزل الوسائط المتعارضة أولًا.",
  "errors.connection.subjectCapacity":
    "يمكن أن تحتوي الشخصية على صورة رئيسية واحدة وثلاث صور إضافية",
  "errors.connection.subjectDuration":
    "لا يمكن أن يتجاوز فيديو الشخصية 15 ثانية",
  "errors.connection.sourceDuration":
    "اقرأ مدة الفيديو أو الصوت الفعلية قبل إضافته إلى عقدة الهدف",
  "errors.timeline.libraryKind":
    "تقبل مكتبة وسائط الخط الزمني الصور أو الفيديو أو الصوت فقط.",
  "errors.timeline.kind": "يقبل الخط الزمني الصور أو الفيديو أو الصوت فقط.",
  "errors.timeline.trackKind": "نوع الوسائط لا يطابق مسار الهدف.",
  "errors.timeline.duration":
    "اقرأ مدة الفيديو أو الصوت الفعلية قبل إضافته إلى الخط الزمني.",
  "errors.timeline.finite": "يجب أن يكون الموضع الزمني رقمًا منتهيًا.",
  "errors.timeline.dropFinite": "يجب أن يكون وقت الإفلات رقمًا منتهيًا.",
  "errors.timeline.dropTarget":
    "تعذّر العثور على المقطع المسحوب أو مسار الهدف.",
  "errors.timeline.sameKind": "أفلت المقطع على مسار من النوع نفسه.",
  "errors.timeline.playheadInside":
    "يجب أن يكون رأس التشغيل داخل المقطع المحدد.",
  "errors.timeline.importJson": "اختر ملف JSON لخط زمني صدّره المحرر المحلي.",
  "errors.render.timelineEmpty": "أضف وسائط إلى الخط الزمني أولًا.",
  "errors.render.canvas": "تعذّر إنشاء إطار الفيديو.",
  "errors.render.missingMedia": "ليس للوسائط «{title}» ملف.",
  "errors.render.readFailed": "تعذّرت قراءة «{title}»: {status}",
  "errors.render.imageDecode": "تعذّر فك ترميز الصورة «{title}».",
  "errors.render.videoDecode": "تعذّر فك ترميز الفيديو في «{title}».",
  "errors.render.audioDecode": "تعذّر فك ترميز الصوت في «{title}».",
  "errors.render.noAudio": "ليس في «{title}» مسار صوتي قابل للقراءة.",
  "errors.render.noFrame": "ليس في «{title}» إطار متاح عند {time} ثانية.",
  "errors.render.layerLocalOnly":
    "تُدعم الصور المحلية فقط. استورد الملف أولًا؛ ولا تُطلب أي صورة خارجية.",
  "errors.render.layerDecode":
    "تعذّر فك ترميز صورة الطبقة. تحقق من التنسيق أو استورد الوسائط مرة أخرى.",
  "errors.render.layerCanvas": "المتصفح لا يستطيع إنشاء لوحة طبقات Canvas 2D.",
  "errors.render.layerNotLoaded":
    "لم تنتهِ الطبقة «{name}» من التحميل ولا يمكن تركيبها.",
  "errors.render.layerNotPortable":
    "لم تنتهِ الصورة من التحميل، فلا يمكن حفظ ملف طبقة قابل للنقل.",
  "errors.render.mp4Invalid": "مدة التصدير أو معدل إطاراته غير صالح.",
  "errors.render.mp4Even":
    "يجب أن يكون عرض MP4 وارتفاعه زوجيين. عدّل حجم الخط الزمني.",
  "errors.render.mp4H264":
    "هذا المتصفح لا يستطيع ترميز H.264 بهذا الحجم. استخدم متصفحًا يدعم WebCodecs أو قلّل الحجم.",
  "errors.render.aac":
    "تعذّرت تهيئة ترميز صوت AAC. أعد فتح الصفحة وحاول مرة أخرى.",
  "errors.render.noFile": "لم يُعد ترميز الفيديو ملفًا.",
  "errors.render.audioCrop": "معلمات قصّ الصوت غير صالحة.",
  "errors.render.audioLength": "أطوال عينات الصوت غير متطابقة.",
  "errors.render.audioEmpty": "نطاق قصّ الصوت فارغ.",
  "errors.render.audioSize": "يتجاوز WAV المقصوص 256 MB. قصّر النطاق.",
  "errors.geometry.viewport": "يجب أن تكون أبعاد منفذ العرض موجبة.",
  "errors.geometry.padding": "يجب أن تكون حشوة منفذ العرض غير سالبة.",
  "errors.geometry.arrange": "معلمات الترتيب غير صالحة.",
  "errors.hierarchy.duplicate": "معرّف عقدة مكرر.",
  "errors.hierarchy.cycle": "يحتوي تسلسل مجموعات اللوحة على دورة.",
  "errors.hierarchy.parentMissing": "لم يُعثر على عقدة الأصل: {id}",
  "errors.example.create": "تعذّر إنشاء صورة المثال.",
  "errors.files.read": "تعذّرت قراءة {name}",
  "errors.files.clipboardRead": "تعذّرت قراءة الوسائط.",
  "errors.files.clipboardExpired":
    "انتهت صلاحية الوسائط المنسوخة. انسخها مرة أخرى.",
  "errors.media.sharedTable": "جدول الوسائط المشتركة في اللوحة غير صالح.",
  "errors.media.sharedMissing": "تشير اللوحة إلى وسائط مشتركة غير موجودة.",
  "errors.refEvidence.editSource": "مصدر النتيجة المحررة",
  "errors.refEvidence.assemblySource":
    "مصدر تجميع الوسائط (يحتفظ بإصدار الوسائط المضاف في ذلك الوقت)",
  "errors.refEvidence.referenceSource": "مصدر المرجع",
  "errors.refEvidence.targetNode": "عقدة الهدف",
  "errors.refEvidence.currentUsed": "تستخدم النتيجة الحالية هذا المرجع",
  "errors.refEvidence.unknownInput": "لا توجد مدخلات توليد مسجلة",
  "errors.refEvidence.missing": "المرجع مفقود",
  "errors.refEvidence.pinnedDiff":
    "يختلف المرجع التاريخي المثبّت عن محتوى المصدر الحالي أو النتيجة الحالية",
  "errors.refEvidence.pending": "مرجع توليد قيد الانتظار",
  "errors.refEvidence.pinnedNext":
    "؛ وما يزال التوليد التالي يستخدم الوسائط التاريخية المثبّتة",
  "errors.refEvidence.current": "المرجع الحالي",
  "errors.refEvidence.currentUses": "تستخدمه النتيجة الحالية: ",
  "errors.refEvidence.notUsed": "هذا المرجع غير مستخدم",
  "errors.refEvidence.currentMaterial": "وسائط عقدة المصدر الحالية",
  "errors.refEvidence.historyMaterial": "وسائط عقدة المصدر التاريخية",
  "errors.refEvidence.nextUses": "يستخدمه التوليد التالي: ",
  "errors.refEvidence.separator": ": ",
  "errors.refs.connected": "متصل",
  "errors.refs.canvasMaterial": "وسائط اللوحة",
  "errors.refs.projectMaterial": "وسائط المشروع",
  "errors.refs.tooLarge": "يتجاوز الملف حد حجم المرجع",
  "errors.refs.fallbackTitle": "مرجع",
  "errors.imageAction.ink": "تعذّر رسم علامة التحرير.",
  "errors.imageAction.canvas": "تعذّر إنشاء صورة مرجع التحرير.",
  "errors.imageAction.limit":
    "بلغت العلامات حد الحفظ. طبّق العلامات المحلية لتوليد صورة قبل المتابعة.",
  "errors.import.readFailed": "فشلت القراءة",
  "errors.generation.targetMissing": "لم تعد عقدة الهدف موجودة.",
  "errors.history.limit": "يجب أن يكون حد السجل عددًا صحيحًا موجبًا.",
  "errors.stats.image": "الصور",
  "errors.stats.video": "الفيديو",
  "errors.stats.text": "النص",
  "errors.stats.audio": "الصوت",
  "errors.stats.subject": "الشخصيات",
  "errors.stats.timeline": "الخطوط الزمنية",
  "errors.stats.group": "المجموعات",
  "errors.stats.all": "الكل",
  "errors.stats.tool": "الأدوات",
  "errors.stats.other": "أخرى",
  "errors.stats.upstream": "العقد السابقة",
  "errors.tool.unknown": "أداة غير معروفة.",
  "errors.tool.version": "إصدار معلمات المهمة غير مدعوم.",
  "errors.tool.duplicateSource": "لا يمكن تكرار عقد المصدر.",
  "errors.tool.sources": "اختر {range} عناصر وسائط مصدر.",
  "errors.tool.sourceMissing":
    "وسائط المصدر مفقودة، أو نوع وسائطها لا يطابق الأداة.",
  "errors.tool.fieldRequired": "عيّن {label}.",
  "errors.tool.fieldNumber": "يجب أن يكون {label} {type} صالحًا.",
  "errors.tool.integer": "عددًا صحيحًا",
  "errors.tool.number": "رقمًا",
  "errors.tool.fieldBoolean": "يجب أن يكون {label} قيمة منطقية.",
  "errors.tool.fieldSelect": "{label} ليس أحد الخيارات المتاحة لهذه الإمكانية.",
  "errors.tool.fieldFormat": "تنسيق {label} غير صالح.",
  "errors.tool.fieldColor":
    "يجب أن يكون {label} لونًا سداسيًا عشريًا بأحرف صغيرة.",
  "errors.tool.multiPreset":
    "يجب أن يطابق حجم إخراج نسبة عرض الإعداد الجاهز الحجم المقاس.",
  "errors.tool.multiCustom":
    "تحتاج الأحجام المخصصة إلى عرض وارتفاع عددين صحيحين موجبين؛ والنطاق المدعوم ما يزال غير مؤكد.",
  "errors.tool.videoDurationUnknown":
    "لا يمكن تأكيد مدة الفيديو. اقرأ مدة وسائط المصدر الفعلية أولًا.",
  "errors.tool.videoDurationRange": "يدعم تحرير الفيديو وسائط 4–30 ثانية فقط.",
  "errors.tool.videoPrompt": "أدخل موجّه تحرير الفيديو.",
  "errors.tool.splitPrompt": "يحتاج التقسيم القائم على الوصف إلى وصف تقسيم.",
  "errors.tool.outpaintDirection": "وسّع اتجاهًا واحدًا على الأقل.",
  "errors.tool.outpaintFixed":
    "ينتج توسيع الصورة دائمًا صورة 2K واحدة، ويجب أن تطابق الحافة الطويلة حجم الإخراج.",
  "errors.tool.lightBrightness":
    "يجب أن يكون سطوع الإضاءة عددًا صحيحًا من قائمة الإمكانيات.",
  "errors.tool.layerFormat":
    "يدعم فصل الطبقات تنسيقات إدخال معروفة فقط: PNG / JPEG.",
  "errors.tool.layerPixels":
    "يحتاج فصل الطبقات إلى صورة بها 262,144 بكسل على الأقل.",
  "errors.tool.maskRequired": "حرّر وقدّم قناع تحديد صالحًا أولًا.",
  "errors.tool.maskOwner":
    "التحديد لا ينتمي إلى عقدة المصدر الحالية. حرّر التحديد مرة أخرى.",
  "errors.tool.selectionSize":
    "يجب أن يكون عرض التحديد وارتفاعه عددين صحيحين موجبين.",
  "errors.tool.maskSize": "يجب أن يطابق حجم القناع حجم صورة المصدر.",
  "errors.tool.productRegion": "حدّد منطقة المنتج في المشهد الأصلي.",
  "errors.tool.boxesRequired":
    "يحتاج التقسيم بالإطارات إلى تحديدات مستطيلة في صورة المصدر.",
  "errors.tool.regionOut": "منطقة المنتج خارج صورة المصدر أو حجمها غير صالح.",
  "errors.tool.splitRegionOut":
    "منطقة التقسيم خارج صورة المصدر أو حجمها غير صالح.",
  "errors.tool.entryOnly":
    "بروتوكول معلمات هذه الأداة غير موصّل بعد؛ ولا يمكن إرسال المهمة.",
  "errors.tool.draftFormat": "تنسيق مسودة مهمة الأداة غير صالح.",
  "errors.tool.draftVersion": "إصدار مسودة مهمة الأداة أو الأداة غير مدعوم.",
  "errors.tool.draftSource": "مصدر مهمة الأداة غير صالح.",
  "errors.tool.draftParameters": "معلمات مهمة الأداة غير صالحة.",
  "errors.tool.paramLimit": "يتجاوز عدد معلمات الأداة الحد.",
  "errors.tool.paramValue": "تحتوي معلمة أداة على قيمة غير صالحة.",
  "errors.tool.selectionFormat": "تنسيق التحديد غير صالح.",
  "errors.tool.selectionSource": "مصدر التحديد أو حجمه غير صالح.",
  "errors.tool.maskInvalid": "قناع التحديد غير صالح.",
  "errors.tool.boxInvalid": "بيانات مستطيل التحديد غير صالحة.",
  "errors.tool.boxSize": "حجم مستطيل التحديد غير صالح.",
  "errors.catalog.noteSmartEdit":
    "نموذج تحرير ذكي؛ وإمكانيات التحرير الذكي المحلية مثل الفرش غير موصّلة.",
  "errors.catalog.noteVip":
    "يعرض الموقع الأصلي VIP؛ واختياره محليًا لا يمنح خدمة النموذج.",
  "errors.catalog.noteFirstLast":
    "وضع الإطار الأول/الأخير فقط؛ ويعمل تحويل النص إلى فيديو دون مراجع. ولم يُتحقق حتى الآن إلا من معلمة 5 ثوانٍ.",
  "errors.catalog.sampleName": "عينة Seedance 2.5",
  "errors.catalog.sampleNote":
    "لوحظ إدخال عينة 480P؛ ونطاق مدة التوليد العادي غير متحقق منه.",
  "errors.catalog.noteVipParams":
    "يعرض الموقع الأصلي VIP؛ ومعلمات التوليد العادي غير متحقق منها.",
  "errors.catalog.noteEntryParams":
    "لوحظ إدخال النموذج؛ ومعلمات التوليد العادي غير متحقق منها.",
  "errors.catalog.context2K": "2K · صورة واحدة",
  "errors.catalog.contextOmni": "مرجع Omni · 4 ث · 720P · مقطع واحد",
  "errors.catalog.contextFirstLast":
    "الإطار الأول/الأخير · 5 ث · 720P · مقطع واحد",
  "errors.catalog.contextMusic": "توليد موسيقى · 30 ث · قيس في هذا التشغيل",
  "errors.catalog.contextVoice":
    "قراءة بصوت SpongeBob · قيس بهذا الإدخال، ولا يُسعّر لكل حرف",
  "errors.capability.paused": "الخدمة متوقفة مؤقتًا. استأنفها وحاول مرة أخرى.",
  "errors.capability.required": "أضف المدخلات المطلوبة.",
  "errors.capability.imageBytes": "الصورة كبيرة جدًا. اضغطها وحاول مرة أخرى.",
  "errors.capability.totalBytes":
    "تتجاوز الصور حد الحجم الإجمالي. أزل صورًا أو اضغطها.",
  "errors.capability.annotationSelection":
    "أضف تحديدًا لاستخدام مرجع التعليق التوضيحي.",
  "errors.capability.selectionInputs":
    "أبعاد الصورة أو عددها لا يدعم إدخال التحديد.",
  "errors.capability.selectionDimensions":
    "يجب أن تتطابق أبعاد التحديد والصورة.",
  "errors.capability.selectionRequired": "حدّد المنطقة المراد تحريرها.",
  "errors.capability.selectionUnreadable":
    "لا يمكن قراءة الصورة أو التحديد. حدّده مرة أخرى.",
  "errors.capability.sourceType": "يجب أن تكون أصول المصدر صورًا.",
  "errors.capability.imageCount": "حتى {limit} صور؛ أُضيف {current}.",
  "errors.capability.sourceCount": "تتطلب هذه الأداة {count} صور مصدر.",
  "errors.capability.inputCount":
    "حتى {limit} من مدخلات {input}؛ أُضيف {current}.",
  "errors.capability.minimumInputCount":
    "مدخلات غير كافية ({input}): يلزم {limit} على الأقل؛ ويقدّم هذا الطلب {current}.",
  "errors.capability.inputUnsupported": "هذا النموذج لا يقبل {label}.",
  "errors.capability.unsupported": "هذا النموذج لا يدعم {label}.",
  "errors.capability.disabled": "لم تفعّل الخدمة {label}.",
  "errors.capability.add": "أضف {label}.",
  "errors.capability.parameter": "{label} لا يفي بمتطلبات الخدمة.",
  "errors.capability.provide": "قدّم {inputs}.",
  "errors.capability.or": " أو ",
  "errors.capability.label.textReplies": "ردودًا نصية",
  "errors.capability.label.imageReplies": "ردودًا بصور",
  "errors.capability.label.imageGeneration": "توليد الصور",
  "errors.capability.label.imageEditing": "تحرير الصور",
  "errors.capability.label.textVideo": "توليد نص إلى فيديو",
  "errors.capability.label.imageVideo": "توليد صورة إلى فيديو",
  "errors.capability.label.videoEditing": "تحرير الفيديو",
  "errors.capability.label.videoContinuation": "استكمال الفيديو",
  "errors.capability.label.speech": "توليد الكلام",
  "errors.capability.label.music": "توليد الموسيقى",
  "errors.capability.label.operation": "هذه العملية",
  "errors.capability.label.image": "صورًا",
  "errors.capability.label.audio": "صوتًا",
  "errors.capability.label.video": "فيديو",
  "errors.capability.label.text": "نصًا",
  "errors.capability.label.voice": "صوتًا",
  "errors.capability.label.referenceAudio": "صوتًا مرجعيًا",
  "errors.capability.label.style": "وصف أسلوب",
  "errors.capability.label.transcript": "نصًا مرجعيًا مفرّغًا",
  "errors.capability.label.selection": "تحديدًا",
  "errors.capability.label.annotation": "مرجع تعليق توضيحي",
  "errors.capability.label.inputs": "مدخلات",
  "errors.capability.label.width": "عرض الصورة",
  "errors.capability.label.height": "ارتفاع الصورة",
  "errors.capability.label.size": "أبعاد الصورة",
  "errors.capability.dimensions": "أبعاد الصورة لا تفي بمتطلبات الخدمة.",
  "errors.capability.label.duration": "المدة",
  "errors.capability.label.speed": "سرعة الكلام",
  "errors.capability.label.language": "اللغة",
  "errors.capability.label.fps": "معدل الإطارات",
  "errors.capability.label.frames": "عدد الإطارات",
  "errors.capability.label.generateAudio": "إعداد توليد الصوت",
  "errors.capability.label.parameter": "المعلمة المحددة",
  "errors.capability.label.referenceImage": "صورًا مرجعية",
  "errors.capability.label.firstFrame": "صورة إطار أول",
  "errors.capability.label.lastFrame": "صورة إطار أخير",
  "errors.capability.label.referenceVideo": "فيديو مرجعيًا",
  "errors.capability.label.sourceVideo": "فيديو مصدر للتحرير",
  "errors.capability.label.videoMask": "قناع تحرير فيديو",
  "errors.capability.label.audioMask": "قناع تحرير صوت",
  "errors.capability.label.videoTask": "وضع مهمة الفيديو",
  "errors.capability.label.aspectRatio": "نسبة العرض إلى الارتفاع",
  "errors.rules.happywanSource":
    "يتطلب تحرير الفيديو وتمديده فيديو مصدر واحدًا.",
  "errors.rules.videoAspectRatio":
    "اختر «تلقائي» أو نسبة أبعاد تدعمها الدقة وإطارات الإدخال.",
  "errors.tools.error.serviceUnavailable": "خدمة النموذج غير متاحة مؤقتًا. تحقق من حالة النموذج والمهام القائمة. لن تعيد هذه المهمة المحاولة تلقائيًا.",
  "errors.rules.museEditAudio": "أزل المراجع الصوتية قبل تحرير فيديو بـ Muse.",
} as const;
