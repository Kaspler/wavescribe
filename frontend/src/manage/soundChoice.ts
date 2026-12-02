// The Alert sound setting (alerts/sound.py): Wavescribe's own Valve or Wood sounds, the
// notification's own system sound, or none. High and critical alerts sound; medium and below
// don't. Plain functions, so they can be tested without a page.

export type SoundChoice = "valve" | "wood" | "system" | "none";

export const SOUND_CHOICES: { value: SoundChoice; label: string }[] = [
  { value: "valve", label: "Valve" },
  { value: "wood", label: "Wood" },
  { value: "system", label: "System default" },
  { value: "none", label: "None" },
];

const KNOWN = new Set<string>(SOUND_CHOICES.map((c) => c.value));

/** The setting as the server says it (``delivery.sound``); Valve when it says nothing. */
export function soundChoice(v: unknown): SoundChoice {
  return typeof v === "string" && KNOWN.has(v) ? (v as SoundChoice) : "valve";
}

/** The sounds a choice has to listen to, by name and label: a family's high and critical sound;
 * none for the system's sound or none. */
export function soundsOf(choice: SoundChoice): [string, string][] {
  if (choice !== "valve" && choice !== "wood") return [];
  return [
    [`${choice}-high`, "High"],
    [`${choice}-critical`, "Critical"],
  ];
}

/** Where the page gets a sound's WAV: on this machine only, as the setting is. */
export const soundUrl = (name: string) => `/api/sounds/${encodeURIComponent(name)}.wav`;

/** What a choice does, said under it. */
export function soundHint(choice: SoundChoice): string {
  const quiet = "Medium and low alerts and digests stay silent.";
  switch (choice) {
    case "valve":
    case "wood":
      return `Wavescribe's own sound with the notification, one for high alerts, one for critical. ${quiet}`;
    case "system":
      return `The notification's usual sound, for high and critical alerts. ${quiet}`;
    case "none":
      return "Notifications come without a sound. Spoken alerts are set in the table above.";
  }
}
