// What each screen's first-visit note says (help/FirstVisit.tsx shows it; lib/firstVisit.ts
// decides when): a title of two to four words and three lines. Line 1 is the idea, with no label
// in it; lines 2 and 3 are the two things a newcomer won't guess, with the page's own labels in
// **bold**. Every bold label is a string the page shows (tests/firstVisit.test.mjs checks it), so a
// renamed button can't leave a note pointing at nothing. Data only, no runtime imports.

/** `guide`: the part of the guides it opens (Read the guide); for a screen in the router's
 * DESCRIBED or SETTINGS_DESCRIBED, the same one. `after`: a note that waits for another to have
 * shown in an earlier visit. */
export interface FirstNote {
  title: string;
  lines: [string, string, string];
  guide: string;
  after?: string;
}

export const NOTES: Record<string, FirstNote> = {
  // Read
  live: {
    title: "Read along",
    lines: [
      "What each station says becomes text you can read, translated into your language, as it is said.",
      "Choose a station in the list to read it alone, or **All live** for up to four side by side.",
      "**Hear it** plays a station; what plays stays at the foot of every page, under **Now playing**.",
    ],
    guide: "GETTING_STARTED.md#5-read-along-listen-translate",
  },
  cols: {
    title: "Stations side by side",
    lines: [
      "Read several stations at once, each in its own column, with the newest line at the bottom.",
      "Words in grey are as heard; their translation fills in a moment later. Click a line's time to hear it again, while its sound is kept.",
      "**Edit list** chooses which stations this device shows; **Aa** sets the language you read in and the text size.",
    ],
    guide: "GETTING_STARTED.md#5-read-along-listen-translate",
  },
  earlier: {
    title: "Go back in time",
    lines: [
      "Everything a station said stays readable: go back to any moment.",
      "Choose **Today**, **Yesterday** or another day, then a part of it or a time. The day's alerts are marked along it.",
      "The latest summaries and alerts sit beside the columns, and the line at the top says how long text and sound are kept.",
    ],
    guide: "GETTING_STARTED.md#earlier",
  },
  find: {
    title: "Search everything heard",
    lines: [
      "Find any word said on any station, in the original or in a translation.",
      "Type in **Search or ask** at the top. A word is found at the start of words, so *flood* finds *flooding*.",
      "Click a result to read around it, or to hear it while its sound is kept.",
    ],
    guide: "GETTING_STARTED.md#6-search-and-ask",
  },
  ask: {
    title: "Ask about it",
    lines: [
      "Ask a question in plain words, and a model answers from what the stations said.",
      "Type it in **Search or ask**. The answer comes in your language, and its small numbers open the moments it rests on.",
      "If the stations didn't cover it, it says so. Check the moments before acting on an answer.",
    ],
    guide: "GETTING_STARTED.md#6-search-and-ask",
  },
  summary: {
    title: "A few points",
    lines: [
      "A model sums up what the stations said in a few points, so you can catch up quickly.",
      "**Summary**, at the top of Read: the last 15 minutes, the last hour, last night, or since a time.",
      "Each point names its station and its moments. A point can mix stories, so press its time to read the line.",
    ],
    guide: "GETTING_STARTED.md#6-search-and-ask",
  },
  alert: {
    title: "An alert",
    lines: [
      "An alert tells you that something you asked to hear about was said.",
      "It quotes the station's own words, never the translation; **Play** and **Show in the transcript** let you check them.",
      "**Mute this rule…** quiets a rule for a while. An alert can be missed, late or wrong: check before you act.",
    ],
    guide: "GETTING_STARTED.md#7-get-alerts",
  },
  // Stations
  internet: {
    title: "Stations from everywhere",
    lines: [
      "Thousands of stations from around the world, to hear now or to turn into text.",
      "**Hear it** only plays a station; **Add as a station…** writes it down, translates it and checks it for alerts.",
      "**Download the directory** once, and searching works with no connection. **Paste a link** takes a station's address.",
    ],
    guide: "GETTING_STARTED.md#4-choose-your-stations",
  },
  // Radio, one note per view
  radio: {
    title: "The radio around you",
    lines: [
      'With a small USB receiver (sold as "RTL-SDR") and its antenna, Wavescribe hears the radio near you, with no internet at all.',
      "**Look around for me** finds what is on the air, with every receiver that is free.",
      "Click anything to hear it. **Add as a station…** writes it down whenever a receiver covers it.",
    ],
    guide: "RADIO.md#the-radio-page",
  },
  tuning: {
    title: "Tuning by hand",
    lines: [
      "The radio is one long scale of frequencies, its bands side by side, and a receiver hears one slice of it at a time.",
      "Each receiver's handle on the scale marks its slice: drag the handle, or the receiver's lane, to move it.",
      "Click any point inside a slice and **Hear it** plays it; **Go to** shows a frequency you type.",
    ],
    guide: "RADIO.md#listening-by-hand",
    after: "radio",
  },
  antenna: {
    title: "Choosing an antenna",
    lines: [
      "What a receiver hears depends most on its antenna and where it stands. One receiver with a simple antenna already hears local FM.",
      "**Choose its antenna** and say **Where is it?**: each band then lights up as likely, possible or unlikely.",
      "More receivers hear more at once, and other antennas reach other bands. The light is an estimate; a look around shows what is really there.",
    ],
    guide: "RADIO.md#choosing-an-antenna",
    after: "setup",
  },
  setup: {
    title: "My setup",
    lines: [
      "Your receivers, the antennas you have, and where you are, in one place.",
      "**Add a receiver** puts a newly plugged-in one to work; **Check it** goes from its USB cable to its antenna.",
      "**Where you are** names the bands as they're used there.",
    ],
    guide: "RADIO.md#my-setup",
  },
  look: {
    title: "Look around",
    lines: [
      "Find out what is on the air near you without knowing a single frequency.",
      "**Look around for me** asks where to look the first time. Ticking more asks nothing: a sweep only finds where signals are.",
      "Finds appear on the scale as they come. Some bands stay quiet for hours; radio stations never do, so a look at them checks the antenna.",
    ],
    guide: "RADIO.md#looking-around",
  },
  plan: {
    title: "Stations you can add",
    lines: [
      "After a look around, Wavescribe proposes which stations your receivers can write down, and how.",
      "Whatever doesn't fit says why, and what would change it, such as one more receiver.",
      "Tick what you want, and **Start with these** adds them while the receivers move into place.",
    ],
    guide: "RADIO.md#stations-you-can-add-from-here",
  },
  caught: {
    title: "Caught on the air",
    lines: [
      "Some radio talks only now and then. A watch listens to a whole band and catches each time someone speaks.",
      "What it catches is listed here, newest first, with the words wherever that kind of radio keeps them.",
      "**Read this moment** opens the words in Read; **Add as a station…** makes a frequency one of your stations.",
    ],
    guide: "RADIO.md#catching-radio-that-only-talks-now-and-then",
  },
  events: {
    title: "What happened",
    lines: [
      "A map of what happened on the radio over the last hour, day or week.",
      "Each band has a row: a dot is a catch, and a red diamond is an alert from one of your stations.",
      "Choose a dot to see its catches in **Caught**.",
    ],
    guide: "RADIO.md#catching-radio-that-only-talks-now-and-then",
  },
  // Help
  help: {
    title: "Help, with no internet",
    lines: [
      "Guides to every screen, read from this Mac, with no internet.",
      "**What each screen is for** opens the right part of the guides for each screen.",
      "**Troubleshooting** lists each problem with what to do.",
    ],
    guide: "GETTING_STARTED.md#help-and-about",
  },
  // Settings
  alerts: {
    title: "Alerts on words",
    lines: [
      "Be told when something you care about is said, whatever language the station speaks.",
      "**Words to listen for**: type the words, and **Suggest in each language** proposes them in each station's language.",
      "Or **Describe it in your words**, in one sentence, and a model reads what each station said.",
    ],
    guide: "GETTING_STARTED.md#7-get-alerts",
  },
  languages: {
    title: "Languages and models",
    lines: [
      "Speech is written down and translated on this Mac, by models you download once; the assistant can also run in a place you choose.",
      "**Translate into**: the languages you read. Each language more is one more translation of every line.",
      "**Download what's missing** fetches what your stations need and no more; each model says whether it fits this Mac.",
    ],
    guide: "GETTING_STARTED.md#3-download-the-models",
  },
  display: {
    title: "How it looks",
    lines: [
      "Make the page comfortable to read, on each device separately.",
      "**Theme** follows the Mac (**Auto**) or stays **Light** or **Dark**; **Look** changes the colours.",
      "The text size and the language you read in are under **Aa**, in Read.",
    ],
    guide: "GETTING_STARTED.md#display",
  },
  storage: {
    title: "What is kept",
    lines: [
      "What Wavescribe keeps, it keeps on this Mac, for as long as you choose.",
      "**How long it's kept**: by default, text for a year and the sound of speech for a week.",
      "**What's kept of each kind of radio**: radio that isn't broadcast starts cautious. Keeping its words longer, or its sound, asks you once, and you can take it back.",
    ],
    guide: "GETTING_STARTED.md#storage-and-privacy",
  },
  connections: {
    title: "Send it on",
    lines: [
      "Send alerts, or every line, to a phone, a chat or another program. Only text is sent: the sound stays here.",
      "**Notify a phone (ntfy)** or **Webhook**: **Save connection**, then **Test** sends one sample.",
      "**For other programs**: a live text feed, with access codes for who may read it.",
    ],
    guide: "GETTING_STARTED.md#connections",
  },
  health: {
    title: "How it's running",
    lines: [
      "See whether everything works, and what to do when something doesn't.",
      "**Stations** shows how far behind each one is; **This machine** shows memory, processor, battery and disk.",
      "Mac struggling? Translate fewer stations: translation is the heaviest part.",
    ],
    guide: "GETTING_STARTED.md#health",
  },
  about: {
    title: "About Wavescribe",
    lines: [
      "The terms you accepted, the first-run steps, and the licences.",
      "**Read them** opens the terms; **Go through it again** reopens the first-run steps.",
      "**Licences**: the page's own parts, each under its licence.",
    ],
    guide: "GETTING_STARTED.md#help-and-about",
  },
};

/** A line in pieces: plain text, the page's labels (`**…**`, shown bold) and example words
 * (`*…*`, shown in italics). */
export interface LinePart {
  text: string;
  label?: true;
  example?: true;
}
export function lineParts(line: string): LinePart[] {
  return line
    .split("**")
    .flatMap((part, i): LinePart[] =>
      i % 2 === 1
        ? [{ text: part, label: true }]
        : part
            .split("*")
            .map((text, j): LinePart => (j % 2 === 1 ? { text, example: true } : { text })),
    )
    .filter((p) => p.text);
}

/** Every label a note names, for the guard test. */
export const labelsOf = (n: FirstNote): string[] =>
  n.lines.flatMap((l) =>
    lineParts(l)
      .filter((p) => p.label)
      .map((p) => p.text),
  );
