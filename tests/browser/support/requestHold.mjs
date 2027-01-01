export async function installRequestHold(context, pattern) {
  let next;
  await context.route(pattern, async route => {
    const pending = next;
    if (!pending || !pending.matches(route.request())) return route.fallback();
    next = undefined;
    pending.started.resolve();
    await pending.release.promise;
    await route.continue();
  });
  return matches => {
    if (next) throw new Error("A request hold is already pending");
    const started = Promise.withResolvers();
    const release = Promise.withResolvers();
    next = { matches, started, release };
    return { started: started.promise, release: release.resolve };
  };
}
