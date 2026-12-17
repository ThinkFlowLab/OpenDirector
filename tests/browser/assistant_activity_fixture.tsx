import { createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { ChatMessage } from "../../apps/web/src/backend/chat";
import { CanvasIcon } from "../../apps/web/src/features/canvas/CanvasIcon";
import { QuestionAnswerPanel } from "../../apps/web/src/features/assistant/QuestionAnswerPanel";
import type { QuestionGroupDraft } from "../../apps/web/src/features/assistant/questionAnswerDrafts";
import { AssistantReply } from "../../apps/web/src/features/assistant/AssistantReply";
import { setActiveLocale, translate } from "../../apps/web/src/i18n/messages";
import type { Translate } from "../../apps/web/src/i18n/I18nProvider";
import type { Locale } from "../../apps/web/src/i18n/types";
import "../../apps/web/src/features/assistant/assistant-experience.css";
import "../../apps/web/src/features/assistant/assistant-panel.css";

export function mountReply(element: HTMLElement) {
  setActiveLocale("en-US");
  const root = createRoot(element);
  return {
    render(message: ChatMessage, thinking = false, locale: Locale = "en-US", interactive = false) {
      setActiveLocale(locale);
      const t = ((key, params) => translate(locale, key, params)) as Translate;
      root.render(createElement(AssistantReply, { message, thinking, t, onSuggestion: interactive ? () => {} : undefined }));
    },
    unmount() { root.unmount(); },
  };
}

function QuestionFixture() {
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState<QuestionGroupDraft>({});
  const [submitted, setSubmitted] = useState(false);
  if (submitted) return <output data-question-submitted />;
  return (
    <QuestionAnswerPanel
      decision={{
        requestId: "request", taskId: "task", conversationId: "chat", turnId: "turn",
        messageId: "message", stage: "planning", planRevision: 1, status: "waiting_input",
        questions: ["pace", "duration", "shots", "color"].map((id) => ({
          id, question: id, multiSelect: id === "shots",
          options: [1, 2, 3].map((n) => ({ id: id + n, label: String(n), impact: id })),
        })),
      }}
      activeIndex={index}
      onChangeIndex={setIndex}
      draft={draft}
      onUpdateDraft={(id, update) => {
        const next = { ...draft, [id]: update(draft[id]) };
        setDraft(next);
        return next;
      }}
      onSubmit={() => setSubmitted(true)}
      onDefer={() => {}}
    />
  );
}

export function mountQuestions(element: HTMLElement) {
  createRoot(element).render(
    <>
      <QuestionFixture />
      <div hidden>
        <CanvasIcon name="check" data-reference-icon="check" />
        <CanvasIcon name="arrowRight" data-reference-icon="arrowRight" />
      </div>
    </>,
  );
}
