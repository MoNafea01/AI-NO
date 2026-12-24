/** The address of a page as the visit counter may see it: which kind of page, not whose project. */
export function withoutIds(url: string): string {
  return url.replace(/[?#].*$/, "").replace(/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/gi, "id");
}
