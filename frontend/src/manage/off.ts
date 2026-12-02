// What is off for this run, as the server says it: nothing kept (`store_off`), recording
// (`store.retention.audio_off`) or alerts (the rules' `alerts_off`), each with how to have it on,
// worded for how Wavescribe was started. A plain function, so it can be tested without a page.

/** The server's sentence, or null where it says nothing (an older server, or nothing is off), so
 * the page's own line stays. */
export const offSaid = (v: unknown): string | null =>
  typeof v === "string" && v.trim() ? v : null;
