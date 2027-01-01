import { createWorkspaceProject, listWorkspaceProjects } from "../../backend/workspace";
import type { Translate } from "../../i18n/I18nProvider";
import { tNow } from "../../i18n/messages";
import { projectDisplayName } from "../canvas/projectDisplayName";

function defaultName(suffix: number) {
  return suffix === 1 ? tNow("errors.backend.untitled") : tNow("errors.backend.untitledSuffix", { suffix });
}

export async function ensureNewProject(id: string, t: Translate) {
  const { projects, unreadable } = await listWorkspaceProjects({ fresh: true });
  const entries = [...projects, ...unreadable];
  if (!entries.some(p => p.id === id)) {
    const names = new Set(entries.map(p => p.name.toLowerCase()));
    const indices = new Set(projects.map(p => p.defaultNameIndex));
    let index = 1;
    while (
      indices.has(index) ||
      names.has(defaultName(index).toLowerCase()) ||
      names.has(projectDisplayName(t, "", index).toLowerCase())
    ) index++;
    await createWorkspaceProject(defaultName(index), id, index);
  }
}
