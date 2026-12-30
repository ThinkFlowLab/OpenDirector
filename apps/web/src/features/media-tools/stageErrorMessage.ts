import {
  CreationEditSupersededError, CreationPriorOperationResolvedError,
} from "../../backend/creationClient.ts";

export function stageErrorMessage(
  reason: unknown,
  fallback: () => string,
): string {
  return reason instanceof Error ? reason.message : fallback();
}

export function createStageDeliveryGuard(onConflict: () => void, conflictError: () => Error) {
  let blocked = false;
  const block = () => {
    blocked = true;
    onConflict();
  };
  return {
    retainDraft(): never {
      block();
      throw conflictError();
    },
    async deliver<T>(perform: () => T | Promise<T>): Promise<T> {
      if (blocked) throw conflictError();
      try {
        return await perform();
      } catch (error) {
        if (error instanceof CreationEditSupersededError || error instanceof CreationPriorOperationResolvedError)
          block();
        throw error;
      }
    },
  };
}
