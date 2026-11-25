import { getResearchRequest } from "../api";

/** Fetches the research request text and puts it on the clipboard.
 * Returns the text when the clipboard is unavailable, so the caller can show it to be copied by hand. */
export async function copyResearchRequest(symbolId: number, accountId: number): Promise<{ copied: boolean; text: string }> {
  const { text } = await getResearchRequest(symbolId, accountId);
  try {
    await navigator.clipboard.writeText(text);
    return { copied: true, text };
  } catch {
    return { copied: false, text };
  }
}
