let latest=0;
/** Device-local ordering only; the server supplies the authoritative committed order. */
export function nextActionOrder(){latest=Math.max(latest+1,Date.now()*1000);return latest}
