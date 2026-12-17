export const settings = {
  "settings.title": "الإعدادات",
  "settings.categories": "فئات الإعدادات",
  "settings.close": "إغلاق الإعدادات",
  "settings.general": "عام",
  "settings.models": "اتصالات النماذج",
  "settings.watermark": "إزالة العلامة المائية",
  "settings.watermarkHint":
    "إخفاء العلامات المائية الظاهرة في المحتوى الذي تولّده النماذج. ينطبق هذا على عمليات التوليد القادمة فقط؛ الأصول الحالية تحتفظ بمظهرها.",
  "settings.watermarkSaving": "جارٍ الحفظ…",
  "settings.watermarkUnknown": "الحالة غير متاحة",
  "settings.watermarkOn": "الحالي: بدون علامة مائية",
  "settings.watermarkOff": "الحالي: العلامة المائية موجودة",
  "settings.generatedVideoLimit": "حد حفظ الفيديو المولّد",
  "settings.generatedVideoLimitHint":
    "ينطبق على نتائج MP4 الأصلية من vLLM-Omni وFastH3-Omni. اترك مساحة قرص حرة تعادل ثلاثة أمثال حجم النتيجة تقريبًا.",
  "settings.generatedVideoLimitSize": "{limit} MiB",
  "settings.generatedVideoLimitReceived":
    "استُلمت {bytes} بايت على الأقل، فوق حد الحفظ {limit} MiB. الحجم الكلي غير معروف. ارفع الحد في الإعدادات العامة، ثم استأنف المهمة الأصلية دون توليد جديد.",
  "settings.generatedVideoLimitLegacy":
    "الفيديو المولّد فوق حد الحفظ {limit} MiB. ارفع الحد في الإعدادات العامة، ثم استأنف المهمة الأصلية دون توليد جديد.",
  "settings.generatedVideoLimitFailure":
    "النتيجة نحو {size} MiB ({bytes} بايت)، فوق حد الحفظ {limit} MiB. ارفع الحد في الإعدادات العامة، ثم استأنف هذه المهمة دون توليد جديد.",
  "settings.generatedVideoLimitOpen": "تغيير حد الحفظ",
  "settings.generatedVideoLimitResume": "استئناف المهمة الأصلية",
  "settings.saveFailed": "تعذّر تأكيد تغيير الإعدادات: {reason}",
  "settings.readFailed": "تعذّرت قراءة الإعدادات العامة.",
  "settings.reload": "إعادة تحميل",
  "settings.closeThemeError": "إخفاء رسالة المظهر",
  "settings.watermarkSaveFailed":
    "لم يتم تأكيد إعداد العلامة المائية: {reason} تحقق من الحالة الحالية وحاول مرة أخرى.",
  "settings.themeSaveFailed":
    "تم تطبيق المظهر، لكن تعذّر حفظ التفضيل. قد لا يبقى بعد التحديث.",
} satisfies Record<string, string | { one: string; other: string; zero?: string; two?: string; few?: string; many?: string }>;
