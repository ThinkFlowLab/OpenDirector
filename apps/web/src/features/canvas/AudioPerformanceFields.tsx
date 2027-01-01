import type { AudioPerformance } from "../../contracts/generated.ts";
import type { CanvasNode, GenerationSettings } from "../providers/model.ts";
import { useT } from "../../i18n/I18nProvider.tsx";

export function AudioPerformanceFields({ settings, incoming, supported, disabled, updateSettings }: {
  settings: GenerationSettings; incoming: readonly CanvasNode[]; supported: boolean; disabled: boolean;
  updateSettings: (patch: Partial<GenerationSettings>) => void;
}) {
  const t = useT();
  const value = settings.audioPerformance;
  const change = (patch: Partial<AudioPerformance>) => updateSettings({ audioPerformance: {
    sourceAssetId: null, dialogueAssetId: null, speaker: "", listeners: "", directions: "", ...value, ...patch,
  } });
  return <fieldset className="cw-speech-delivery cw-audio-performance nodrag" disabled={disabled}>
    <legend>{t("audioPerformance.title")}</legend>
    <div className="cw-audio-performance-body">
    <label><input type="checkbox" checked={Boolean(value)} onChange={event => {
      if (event.target.checked) {
        updateSettings({ videoMode: "reference", audioEnabled: true, videoAutoDuration: false,
          aspectRatio: "16:9", resolution: "480P", audioPerformance: { sourceAssetId: null, dialogueAssetId: null,
            speaker: "", listeners: "", directions: "" } });
      } else updateSettings({ audioPerformance: undefined });
    }} />{t("audioPerformance.enable")}</label>
    {value && <>
      {(["video", "audio"] as const).map(kind => {
        const key = kind === "video" ? "sourceAssetId" : "dialogueAssetId";
        const options = incoming.filter(node => node.type === kind && node.data.backendAssetId);
        return <label key={key}>{t(kind === "video" ? "audioPerformance.video" : "audioPerformance.audio")}
          <select value={value[key] ?? ""} onChange={event => change({ [key]: event.target.value || null })}>
            <option value="">{t("audioPerformance.choose")}</option>
            {value[key] && !options.some(node => node.data.backendAssetId === value[key]) &&
              <option value={value[key]!} disabled>{t("audioPerformance.sourceChanged")}</option>}
            {options.map(node => <option key={node.id} value={node.data.backendAssetId}>{node.data.title}</option>)}
          </select>
        </label>;
      })}
      {(["speaker", "listeners", "directions"] as const).map(key => <label key={key}>
        {t(`audioPerformance.${key}`)}
        <textarea value={value[key]} maxLength={key === "speaker" ? 500 : key === "listeners" ? 2000 : 4000}
          rows={key === "directions" ? 3 : 2} onChange={event => change({ [key]: event.target.value })} />
      </label>)}
      <p role="status">{t(supported ? "audioPerformance.help" : "audioPerformance.unavailable")}</p>
    </>}
    </div>
  </fieldset>;
}
