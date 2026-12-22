// Putting the drawer away by clicking off it.

/** Things a click does something with: a click on one of these is that thing's, not a dismissal. */
export const INTERACTIVE = 'a[href], button, input, select, textarea, label, summary, [role^="menuitem"], [role="button"], [role="tab"], [data-action], [data-key], [data-deal-row], [tabindex]:not([data-reach], main)';

/** A click closes the drawer when it lands outside it, on nothing interactive, and does not end a text selection made inside it. */
export const closesDrawer = ({ inDrawer, interactive, selecting }) => !inDrawer && !interactive && !selecting;

/** A click on a deal's row opens the deal, unless it landed on a control with its own job or ended a text selection in the row. */
export const opensDealRow = ({ selecting, onControl }) => !selecting && !onControl;

/**
 * The button focus returns to when Escape closes the open menu: the menu's own, read from its id. The page filter's chip menus
 * fall back to Add filter where the chip is gone. Never a button remembered from an earlier menu: that one may be at the top of the page.
 */
export const menuFocusKey = (menu) => ({ key: `fbtn:${menu}`, fallback: menu.startsWith("fv:") ? "fbtn:addfilter" : null });

/**
 * The history entries of opening a deal. Every open is a new entry, a deal over a deal too, so Back returns to the deal left.
 * The entry left keeps what it was opened from (none when it is a page); the new entry's link back names the drawer it was opened over.
 */
export const dealEntries = ({ switching, title, from }) => ({ replace: false, leaving: { from: switching ? from : null }, from: title ? { title } : null });

const DRAWERS = ["deal", "item", "ov", "drill", "cell"];
const openIn = (s) => DRAWERS.filter((k) => s?.[k]);
/** Where focus goes after the address moved (Back, Forward, a link, a reload): into the drawer it opened, to the opener of the one it closed, or nowhere. */
export function focusAfter(left, now) {
  if (left && DRAWERS.every((k) => JSON.stringify(left[k] ?? null) === JSON.stringify(now[k] ?? null))) return null;
  const [was, open] = [openIn(left), openIn(now)];
  if (left?.deal && !now.deal) return "opener";
  return open.length ? "drawer" : was.length ? "opener" : null;
}
