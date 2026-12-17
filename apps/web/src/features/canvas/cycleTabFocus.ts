export const EDITOR_FOCUS_SELECTOR =
  'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex="0"]';

interface TabFocusEvent {
  key: string;
  shiftKey: boolean;
  preventDefault: () => void;
}

/** Keep Tab at the existing root/first/last boundaries. Other keys and focus
 * lifecycle belong to each host; callers may retain a different selector. */
export function cycleTabFocus(
  event: TabFocusEvent,
  root: HTMLElement | null,
  selector = EDITOR_FOCUS_SELECTOR,
): void {
  if (event.key !== "Tab") return;
  const elements = [...(root?.querySelectorAll<HTMLElement>(selector) ?? [])];
  const first = elements[0],
    last = elements.at(-1);
  if (!first || !last) {
    event.preventDefault();
    return;
  }
  if (
    event.shiftKey &&
    (document.activeElement === first || document.activeElement === root)
  ) {
    event.preventDefault();
    last.focus();
  }
  if (
    !event.shiftKey &&
    (document.activeElement === last || document.activeElement === root)
  ) {
    event.preventDefault();
    first.focus();
  }
}
