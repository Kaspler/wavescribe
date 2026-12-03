// The most a field takes where /api/v1 refuses more (docs/openapi.json's maxLength), so a form
// keeps what is typed inside it, or says on Save that it is too long: the API never refuses the
// page for a length, and the person never meets a schema's sentence. Where the place it is kept
// takes less than the API, the lesser.

/** This machine's name (POST /api/v1/node `name`). */
export const NODE_NAME_MAX = 60;
/** The address other machines use for this one (POST /api/v1/node `public_url`). */
export const PUBLIC_URL_MAX = 300;
/** A token's label (POST /api/v1/tokens `label`). */
export const TOKEN_LABEL_MAX = 60;
/** A sentence tried against the word rules (POST /api/v1/rules/try `text`). */
export const TRY_TEXT_MAX = 4000;
/** Where the assistant's program or service answers (POST /api/v1/jobs/{job} `address`). */
export const JOB_ADDRESS_MAX = 300;
/** The model it asks for there (POST /api/v1/jobs/{job} `model`). */
export const JOB_MODEL_MAX = 200;
/** The key sent to it (POST /api/v1/jobs/{job}/key `key`). */
export const JOB_KEY_MAX = 512;
/** An antenna's own name: the API takes 80 (POST /api/v1/radio/antennas `name`), the antenna list
 * 60. */
export const ANTENNA_NAME_MAX = 60;
/** A receiver's id (POST /api/v1/receivers `id`). */
export const RECEIVER_ID_MAX = 80;
/** The most a request's body may have, in bytes (/api/v1's, as the page routes' was): a pasted
 * playlist is measured against it (POST /api/v1/playlist `text`). */
export const BODY_BYTES = 16384;
/** A receiver's serial (POST /api/v1/receivers `serial`). */
export const SERIAL_MAX = 40;
/** A station's name (POST /api/v1/stations and /stations/{id} `name`). */
export const STATION_NAME_MAX = 80;
/** A search of the station directory (GET /api/v1/catalog/stations `q`). */
export const DIRECTORY_SEARCH_MAX = 200;
/** A search of the model hub (GET /api/v1/catalog/models `q`). */
export const MODEL_SEARCH_MAX = 200;
/** The name a station heard before adding it is given (POST /api/v1/hear `name`). */
export const TRIAL_NAME_MAX = 120;
/** A link Wavescribe checks, plays or reads a playlist from (POST /api/v1/probe, /playlist and
 * /hear `url`). */
export const ADDRESS_MAX = 2000;
/** Another Wavescribe's address, to follow its stations (POST /api/v1/remote/probe `url`). */
export const REMOTE_URL_MAX = 2000;

// A field a person pastes into (an address, a key, a model's name) takes no maxLength: a paste
// longer than it would be kept cut, so wrong, without a word, and fail later. Save measures it
// instead and says so, with nothing sent.

export const PUBLIC_URL_LONG = `The public URL is longer than ${PUBLIC_URL_MAX} characters, so nothing was saved. Give only the address other machines use for this one.`;
export const JOB_ADDRESS_LONG = `The address is longer than ${JOB_ADDRESS_MAX} characters, so nothing was saved. Paste only the address it answers at.`;
export const JOB_MODEL_LONG = `The model's name is longer than ${JOB_MODEL_MAX} characters, so nothing was saved. Give its name as the program or service lists it.`;
export const JOB_KEY_LONG = `The key is longer than ${JOB_KEY_MAX} characters, so nothing was saved. Paste the key again, by itself.`;
export const DIRECTORY_SEARCH_LONG = `The search is longer than ${DIRECTORY_SEARCH_MAX} characters, so nothing was searched. Give a station's name, a city or a tag.`;
export const MODEL_SEARCH_LONG = `The search is longer than ${MODEL_SEARCH_MAX} characters, so nothing was searched. Give a model's name, or a few words of it.`;
export const REMOTE_URL_LONG = `The address is longer than ${REMOTE_URL_MAX.toLocaleString("en-US")} characters, so nothing was sent. Give only the address the other Wavescribe answers at.`;
export const PLAYLIST_LONG = `The playlist is longer than Wavescribe reads at once (${BODY_BYTES / 1024} KB), so nothing was sent. Paste part of it, or the playlist's address instead.`;
export const ADDRESS_LONG = `This link is longer than ${ADDRESS_MAX.toLocaleString("en-US")} characters, more than Wavescribe checks or plays. Use the station's own stream link.`;
/** Add's words for it: a station's own link has no bound (POST /api/v1/stations `stream`), so a
 * station added with it plays; only the check before is skipped. */
export const ADDRESS_LONG_ADD = `This link is longer than ${ADDRESS_MAX.toLocaleString("en-US")} characters, more than Wavescribe checks. Use the station's own stream link, or add it anyway.`;

/** Whether `text` is longer than `most` characters, counted as the server counts them (a
 * character outside the basic plane, such as an emoji, is one). */
function longer(text: string, most: number): boolean {
  return Array.from(text).length > most;
}

/** What the Internet tab says of a link too long to check, hear or read a playlist from, with
 * nothing sent; null when it fits. */
export function addressLong(url: string): string | null {
  return longer(url.trim(), ADDRESS_MAX) ? ADDRESS_LONG : null;
}

/** What the station directory's search says of words too long to send; null when they fit. */
export function directorySearchLong(q: string): string | null {
  return longer(q, DIRECTORY_SEARCH_MAX) ? DIRECTORY_SEARCH_LONG : null;
}

/** What Models' Search says of words too long to send; null when they fit. */
export function modelSearchLong(q: string): string | null {
  return longer(q, MODEL_SEARCH_MAX) ? MODEL_SEARCH_LONG : null;
}

/** What Look says of another Wavescribe's address too long to send; null when it fits. */
export function remoteUrlLong(url: string): string | null {
  return longer(url.trim(), REMOTE_URL_MAX) ? REMOTE_URL_LONG : null;
}

/** What the Internet tab says of a pasted playlist too long to send whole; null when it fits.
 * Measured as it is sent: the JSON body, in UTF-8 bytes. */
export function playlistLong(text: string): string | null {
  return new TextEncoder().encode(JSON.stringify({ text })).length > BODY_BYTES
    ? PLAYLIST_LONG
    : null;
}

/** What This node's Save says of a public URL too long to send; null when it fits. */
export function publicUrlLong(url: string): string | null {
  return longer(url, PUBLIC_URL_MAX) ? PUBLIC_URL_LONG : null;
}

/** What the assistant's Save says of what it would send that is too long: its address, its model,
 * then its key (`key` null where none is sent); null when all of it fits. */
export function jobLong(address: string, model: string, key: string | null): string | null {
  if (longer(address, JOB_ADDRESS_MAX)) return JOB_ADDRESS_LONG;
  if (longer(model, JOB_MODEL_MAX)) return JOB_MODEL_LONG;
  return key !== null && longer(key, JOB_KEY_MAX) ? JOB_KEY_LONG : null;
}
