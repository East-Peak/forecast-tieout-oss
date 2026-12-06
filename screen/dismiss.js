// Putting the drawer away by clicking off it.

/** Things a click does something with: a click on one of these is that thing's, not a dismissal. */
export const INTERACTIVE = 'a[href], button, input, select, textarea, label, summary, [role^="menuitem"], [role="button"], [role="tab"], [data-action], [data-key], [tabindex]';

/** A click closes the drawer when it lands outside it, on nothing interactive, and does not end a text selection made inside it. */
export const closesDrawer = ({ inDrawer, interactive, selecting }) => !inDrawer && !interactive && !selecting;
