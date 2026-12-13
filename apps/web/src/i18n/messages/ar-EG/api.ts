export const api = {
  "api.requestFailed":
    "فشل طلب الخدمة المحلية ({status}). تحقق من الطرفية التي شُغّلت منها.",
  "api.networkError":
    "تعذّر الوصول إلى الخدمة المحلية. شغّل OpenDirector باستخدام scripts/opendirector.py.",
  "api.unknownError": "لم تكتمل العملية. حاول مرة أخرى.",
} satisfies Record<string, string | { one: string; other: string; zero?: string; two?: string; few?: string; many?: string }>;
