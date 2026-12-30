import { useEffect, useState } from "react";
import { useT } from "../../i18n/I18nProvider.tsx";
import type { GenerationSettings, SubjectData } from "../providers/model.ts";

export function SpeechDeliveryFields({ settings, updateSettings, subject, subjectLocked, disabled,
  supported, onSaveDefault }: {
  settings: GenerationSettings;
  updateSettings: (patch: Partial<GenerationSettings>) => void;
  subject?: SubjectData;
  subjectLocked: boolean;
  disabled: boolean;
  supported: boolean;
  onSaveDefault?: (value: string) => void;
}) {
  const t = useT();
  const [draft, setDraft] = useState<string | null>(null);
  const mode = settings.deliveryMode ?? "inherit";
  const inherited = subject?.defaultSpeechInstructions ?? "";
  useEffect(() => {
    if (draft === inherited) setDraft(null);
  }, [draft, inherited]);
  const effective = mode === "none" ? "" : mode === "inherit"
    ? settings.deliveryInstructions ?? inherited : settings.deliveryInstructions ?? "";
  return <fieldset className="cw-speech-delivery nodrag" disabled={disabled}>
    <legend>{t("speechDelivery.title")}</legend>
    {subject && onSaveDefault && <div className="cw-speech-delivery-default">
      <label>{t("speechDelivery.default")}
        <textarea aria-label={t("speechDelivery.default")} maxLength={2000}
          disabled={subjectLocked} value={draft ?? inherited}
          onChange={(event) => setDraft(event.target.value)} />
      </label>
      <button type="button" disabled={subjectLocked || draft === null}
        onClick={() => {
          if (draft !== null) {
            onSaveDefault(draft);
          }
        }}>
        {t("speechDelivery.save")}
      </button>
    </div>}
    <label>{t("speechDelivery.line")}
      <select aria-label={t("speechDelivery.line")} value={mode}
        onChange={(event) => {
          const next = event.target.value as "inherit" | "override" | "none";
          updateSettings({ deliveryMode: next, deliveryInstructions:
            next === "none" ? "" : next === "inherit" ? inherited : effective });
        }}>
        <option value="inherit">{t("speechDelivery.inherit")}</option>
        <option value="override">{t("speechDelivery.override")}</option>
        <option value="none">{t("speechDelivery.none")}</option>
      </select>
    </label>
    {mode !== "none" && <textarea aria-label={t("speechDelivery.directions")}
      maxLength={2000} value={effective} readOnly={mode === "inherit"}
      onChange={(event) => updateSettings({ deliveryInstructions: event.target.value })} />}
    <small>{t("speechDelivery.help")}</small>
    {!supported && <p role="status">{t("speechDelivery.unsupported")}</p>}
  </fieldset>;
}
