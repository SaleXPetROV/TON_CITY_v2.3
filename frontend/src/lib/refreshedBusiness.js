/** The open business after a refresh of the list. The quotes loaded for the upgrade and repair windows are not in the
 *  list: without them an open window lost its numbers («? → ?», 0 $CITY) at the next refresh, once a minute. */
export const refreshed = (list, prev) => {
  const b = prev && list.find((x) => x.id === prev.id);
  if (!b) return prev;
  return { ...b, repair_cost_data: prev.repair_cost_data,
    upgrade_cost_data: b.level === prev.level ? prev.upgrade_cost_data : undefined };
};
