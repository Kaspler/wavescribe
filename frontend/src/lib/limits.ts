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
/** A receiver's serial (POST /api/v1/receivers `serial`). */
export const SERIAL_MAX = 40;

// A field a person pastes into (an address, a key, a model's name) takes no maxLength: a paste
// longer than it would be kept cut, so wrong, without a word, and fail later. Save measures it
// instead and says so, with nothing sent.

export const PUBLIC_URL_LONG = `The public URL is longer than ${PUBLIC_URL_MAX} characters, so nothing was saved. Give only the address other machines use for this one.`;
export const JOB_ADDRESS_LONG = `The address is longer than ${JOB_ADDRESS_MAX} characters, so nothing was saved. Paste only the address it answers at.`;
export const JOB_MODEL_LONG = `The model's name is longer than ${JOB_MODEL_MAX} characters, so nothing was saved. Give its name as the program or service lists it.`;
export const JOB_KEY_LONG = `The key is longer than ${JOB_KEY_MAX} characters, so nothing was saved. Paste the key again, by itself.`;

/** Whether `text` is longer than `most` characters, counted as the server counts them (a
 * character outside the basic plane, such as an emoji, is one). */
function longer(text: string, most: number): boolean {
  return Array.from(text).length > most;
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
