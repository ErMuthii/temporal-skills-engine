/** Source excerpts shared by the Skills page panels. */

export type Evidence = {
  posting_key: string;
  title: string;
  company: string;
  source_url: string;
  posted_at: string;
  country: string | null;
  excerpt: string;
  surface: string;
  start_char?: number;
  end_char?: number;
  excerpt_start_char?: number;
  excerpt_has_more_before?: boolean;
  excerpt_has_more_after?: boolean;
};

/** The excerpt with the matched skill highlighted and ellipses where text continues. */
export function ExcerptText({ item }: { item: Evidence }) {
  const { excerpt, start_char, end_char, excerpt_start_char } = item;
  const from =
    start_char !== undefined && excerpt_start_char !== undefined
      ? start_char - excerpt_start_char
      : -1;
  const to =
    end_char !== undefined && excerpt_start_char !== undefined
      ? end_char - excerpt_start_char
      : -1;
  const before = item.excerpt_has_more_before ? "…" : "";
  const after = item.excerpt_has_more_after ? "…" : "";
  if (from < 0 || to <= from || to > excerpt.length)
    return (
      <>
        {before}
        {excerpt}
        {after}
      </>
    );
  return (
    <>
      {before}
      {excerpt.slice(0, from)}
      <mark>{excerpt.slice(from, to)}</mark>
      {excerpt.slice(to)}
      {after}
    </>
  );
}

export function safeExternalUrl(value: string): string | null {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:"
      ? parsed.href
      : null;
  } catch {
    return null;
  }
}
