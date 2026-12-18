export interface AssetListOwner {
  itemId: string;
  title: string;
  visible: boolean;
}

export function selectAssetOwner<T extends AssetListOwner>(
  owners: readonly T[],
  query: string,
): T | undefined {
  if (!owners.length) return undefined;
  const needle = query.toLowerCase();
  const matches = (owner: T) => owner.title.toLowerCase().includes(needle);
  return (
    owners.find((owner) => owner.visible && matches(owner)) ??
    owners.find((owner) => owner.visible) ??
    owners.find(matches) ??
    owners[0]
  );
}
