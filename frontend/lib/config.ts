/** Presentation mode (NEXT_PUBLIC_PRESENT=1): the lead panel is hidden and the layout is two columns.
 * Read here once so every component agrees; Next inlines the value at build time. */
export const PRESENT = process.env.NEXT_PUBLIC_PRESENT === "1";
