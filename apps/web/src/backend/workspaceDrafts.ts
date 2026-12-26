import { clientPartitionId } from "./api.ts";
import { rebaseCanvasDocument } from "./canvasRebase.ts";
import { sameCanvasContent, sameCanvasEdge, sameCanvasNode } from "../features/canvas/history.ts";
import type { CanvasDocument, CanvasEdge, CanvasNode } from "../features/providers/model.ts";

type Change<T> = { before?: T; after?: T };
type CanvasDraft = {
  projectId: string;
  clientId: string;
  nodes: Change<CanvasNode>[];
  hidden: Change<CanvasNode>[];
  edges: Change<CanvasEdge>[];
};

const canvasDraftKey = (projectId: string) => `opendirector.canvasDraft.v2:${clientPartitionId}:${projectId}`;

function incidentEdges(nodes: Change<CanvasNode>[]) {
  const ids = new Set(nodes.map(change => (change.before ?? change.after)!.id));
  return (edge: CanvasEdge) => ids.has(edge.source) || ids.has(edge.target);
}

function changes<T extends { id: string }>(
  base: T[], edited: T[], equal: (a: T, b: T) => boolean, include?: (item: T) => boolean,
) {
  if (base === edited && !include) return [];
  const previous = new Map(base.map(item => [item.id, item]));
  const result: Change<T>[] = [];
  for (const after of edited) {
    const before = previous.get(after.id);
    if (!before || include?.(before) || !equal(before, after)) result.push({ before, after });
    previous.delete(after.id);
  }
  for (const before of previous.values()) result.push({ before });
  return result;
}

function apply<T extends { id: string }>(current: T[], edits: Change<T>[], side: "before" | "after") {
  if (!edits.length) return current;
  const result = new Map(current.map(item => [item.id, item]));
  for (const change of edits) {
    const value = change[side];
    if (value) result.set(value.id, value);
    else result.delete((change.before ?? change.after)!.id);
  }
  return [...result.values()];
}

export function writeCanvasDraft(projectId: string, document: CanvasDocument, baseline?: CanvasDocument): boolean {
  if (!baseline || document.id !== projectId || baseline.id !== projectId) return false;
  try {
    const nodes = changes(baseline.nodes, document.nodes, sameCanvasNode);
    const draft: CanvasDraft = {
      projectId,
      clientId: clientPartitionId,
      nodes,
      hidden: changes(baseline.hiddenNodes ?? [], document.hiddenNodes ?? [], sameCanvasNode),
      edges: changes(baseline.edges, document.edges, sameCanvasEdge, nodes.length ? incidentEdges(nodes) : undefined),
    };
    if (!draft.nodes.length && !draft.hidden.length && !draft.edges.length) {
      sessionStorage.removeItem(canvasDraftKey(projectId));
      return true;
    }
    sessionStorage.setItem(canvasDraftKey(projectId), JSON.stringify(draft));
    return true;
  } catch {
    clearCanvasDraft(projectId);
    return false;
  }
}

export function readCanvasDraft(server: CanvasDocument) {
  try {
    const raw = sessionStorage.getItem(canvasDraftKey(server.id));
    if (!raw) return;
    const draft = JSON.parse(raw) as CanvasDraft;
    if (draft.projectId !== server.id || draft.clientId !== clientPartitionId ||
        !Array.isArray(draft.nodes) || !Array.isArray(draft.hidden) || !Array.isArray(draft.edges)) return;
    const incident = incidentEdges(draft.nodes);
    const unaffectedEdges = server.edges.filter(edge => !incident(edge));
    const reconstruct = (side: "before" | "after") => ({
      ...server,
      nodes: apply(server.nodes, draft.nodes, side),
      hiddenNodes: apply(server.hiddenNodes ?? [], draft.hidden, side),
      edges: apply(unaffectedEdges, draft.edges, side),
    });
    const local = reconstruct("after");
    const hidden = new Map(server.hiddenNodes?.map(node => [node.id, node]));
    for (const { before, after } of draft.hidden) {
      if (!before && after && !hidden.has(after.id)) hidden.set(after.id, after);
    }
    const remote = hidden.size ? { ...server, hiddenNodes: [...hidden.values()] } : server;
    const result = rebaseCanvasDocument(reconstruct("before"), local, remote);
    result.remote = server;
    if (!result.conflicts.length && sameCanvasContent(result.merged, server)) {
      clearCanvasDraft(server.id);
      return;
    }
    return result;
  } catch {
    return;
  }
}

export function clearCanvasDraft(projectId: string) {
  try {
    sessionStorage.removeItem(canvasDraftKey(projectId));
  } catch {
  }
}
