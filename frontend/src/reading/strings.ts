// Everything the reading view says, in one place, so the reader's language can be added
// as a translation of this table rather than a change to every component.
/** "A", "A and B", "A, B and C". */
const and = (xs: string[]) =>
  xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : (xs[0] ?? "");
/** ", about 1.5 GB", ", a few megabytes", or nothing while the size isn't known. */
const about = (gb: number | null) =>
  gb == null ? "" : gb >= 0.1 ? `, about ${gb.toFixed(1)} GB` : ", a few megabytes";
/** What the model's work ahead of a summary is, by its kind (pipeline.work_kind). */
const WORK: Record<string, string> = {
  translation: "live translation",
  alert: "alerts",
  check: "checks of alert matches",
  rules: "alert rules",
  question: "questions",
  digest: "another summary",
  model: "a model loading",
  other: "other work",
};
/** "40 s", "2 min": about how long, for a wait that is only a guess. */
const roughly = (s: number) =>
  s < 60 ? `${Math.max(1, Math.round(s))} s` : `${Math.round(s / 60)} min`;
/** A command as it is typed in this install (/api/state's `invocation`): "uv run wavescribe" in a
 * Wavescribe folder, "wavescribe" where it is installed as a package; a server that doesn't say
 * runs from a folder. */
const typed = (invocation: string | null | undefined, rest: string) =>
  `${(typeof invocation === "string" && invocation.trim()) || "uv run wavescribe"} ${rest}`;
/** Why a line has no translation, by the reason its flag gives (T.noTranslationWhy). */
const NO_TRANSLATION: Record<string, string> = {
  declined: "No translation: the model couldn't translate this line.",
  remark: "No translation: the model couldn't translate this line.",
  too_long: "No translation: the model's reply was far longer than the line, so it was left out.",
  empty: "No translation: the model's reply was empty.",
  failed: "No translation: translating this line failed.",
  no_model: "No translation: no translation model was ready when this was said.",
  busy: "No translation: the Mac was too busy to translate this line in time.",
};

export const T = {
  search: "Search or ask",
  searchHint: "Search everything heard, or ask a question about it",
  searchFor: (q: string) => `Search for “${q}”`,
  askAbout: (q: string) => `Ask: “${q}”`,
  allLive: "All live",
  stripAll: "All",
  allLiveHint: "One column per live station that fits",
  showingOf: (n: number, of: number) => `${n} of ${of} stations fit side by side`,
  showingAll: (n: number) => `All ${n} stations, side by side`,
  showAll: "Show all",
  fitScreen: "Fit the screen",
  readBeside: (name: string) => `Read ${name} beside the others`,
  closeColumn: (name: string) => `Close ${name}'s column`,
  // The rail's fold for the stations not running: stopped, switched off or out of reach.
  off: "Off",
  offCount: (n: number) => `${n} off`,
  stations: "Stations",
  alerts: "Alerts",
  alertsRecent: "Important",
  alertsCount: (n: number) => `Alerts, ${n} in the last 12 hours`,
  alertsAll: "All",
  alertsNone: "Nothing serious in the last 12 hours.",
  alertsOnlyLow: (n: number) =>
    `Nothing serious in the last 12 hours; ${n} low ${n === 1 ? "alert is" : "alerts are"} under All.`,
  alertsNoneAtAll: "No alerts yet.",
  // None of the stations being written down is in a language the topic rules have a word list
  // for (rulesNote.ts). `lists`: the languages that have one, if any.
  alertsNoWordList: (langs: string[], lists: string[]) =>
    `The rules that listen for topics can't match on the stations running now: they need a word list in the station's language, and there is none for ${T.oneOf(langs)}` +
    `${lists.length ? ` (only for ${and(lists)})` : ""}.`,
  alertsAnyLanguage:
    "Two kinds of rule work in any language: one with your own words, and one that describes in plain language what to listen for.",
  alertsAddUnder: "Add one under",
  notTranslated: (lang: string) => `${lang}, not translated`,
  wordsStayThere: "The words stay on the Wavescribe machine.",
  mentions: (n: number) => `${n} mentions`,
  lately: { reminder: "still being mentioned", ended: "ended" },
  matched: "Matched",
  play: "Play",
  showInTranscript: "Show in the transcript",
  alertGone: "That alert isn't kept any more.",
  closeAlert: "Close this alert",
  lineGone: "That line is no longer kept: the transcript shows what is.",
  original: "Original",
  notDelivered: "not delivered",
  // An alert whose rule asks the LLM to check a match, raised without its answer: why is in the
  // alert's reason, in the server's words; this is said when it gives none.
  notChecked: "not checked",
  notCheckedWhy:
    "The model that checks this rule's matches didn't answer in time, so it was raised without that check.",
  partlyDelivered: "partly delivered",
  // A rule in words whose model named no words that are in the line as written: nothing is marked.
  noExactWords: "The model gave no exact words.",
  // An alert kept while its rule was muted (lib/mutes.ts): listed, quieter, never announced.
  muted: "Muted",
  mutedWhy: "Its rule was muted, so this alert was written down here and not announced or sent.",
  muteThisRule: "Mute this rule…",
  ruleMutedSays: "Its alerts are listed as muted; nothing is announced or sent.",
  // The one verb for sound, wherever a station or an address can be heard (Read, Radio, Internet).
  listen: "Hear it",
  stopListening: "Stop",
  pause: "Pause listening",
  resumeListening: "Resume listening",
  onResume: "On resume",
  onResumeHint: "Starts when you resume listening",
  pausedHead: "Paused",
  pausedWord: "Paused",
  pauseHint: "Stop every station and receiver until you resume; the models stay loaded",
  resumeHint: "Start again what was running",
  paused: (since: string | null) =>
    `Listening is paused${since ? ` since ${since}` : ""}: no station or receiver runs, and nothing new is written down until it resumes. What was said stays here to read.`,
  pausedShort: "Listening is paused.",
  pausedPhone: (since: string | null) =>
    `Listening is paused${since ? ` since ${since}` : ""}. What was said stays here.`,
  playingNow: "Playing now",
  loadEarlier: "Load earlier",
  nothingEarlier: "Nothing earlier",
  earlierFailed: "Couldn't load earlier text: try again",
  live: "Live",
  backToLive: "Back to live",
  waiting: "Waiting for speech…",
  // The foot of a column while no new line is coming (colNote.ts): what is happening, since when.
  colMusic: (since: string) =>
    `Music is playing, and music is skipped. No speech since ${since}; the text goes on when speech does.`,
  colQuiet: (since: string) =>
    `No speech since ${since}: silence, or music without a voice. The text goes on when speech does.`,
  // The same with no line in the column yet (a station just added that starts with music).
  colMusicYet: "Music is playing, and music is skipped. The text starts when someone speaks.",
  colQuietYet:
    "No speech yet: silence, or music without a voice. The text starts when someone speaks.",
  colUnwritten: (since: string) =>
    `Nothing written down since ${since}. Singing, jingles and sound that isn't clear speech are left out; the text goes on when speech does.`,
  colConnecting: "Connecting to the station…",
  colDown: {
    stream: "This station's stream can't be reached.",
    receiver: "This station's receiver isn't answering.",
    remote: "The Wavescribe this station comes from can't be reached.",
  },
  colKeepsTrying: "Wavescribe keeps trying.",
  colNothingSince: (since: string) => `Nothing has been heard from it since ${since}.`,
  details: "Details",
  // A station kept for its sound only: one phrase everywhere ("sound only").
  listenOnly: "Sound only: nothing this station says is written down.",
  writeItDown: "Write it down…",
  writeItDownHint: "Choose what Wavescribe does with this station, on its card",
  noText: "no text yet",
  noTextYet:
    "No text yet: this station plays now, and is written down once its speech model is downloaded.",
  getModels: "Get the models",
  firstRunTitle: "No text yet: Wavescribe needs its speech models",
  firstRunBody: (gb: number | null) =>
    `They are downloaded once${about(gb)}; ` +
    "after that everything runs on this Mac without the internet. Meanwhile every station can be " +
    "heard: Hear it.",
  // Only some stations wait: they are named (counted past three), with the model they wait for.
  firstRunSome: (names: string[]) =>
    `No text yet for ${names.length > 3 ? `${names.length} stations` : and(names)}`,
  // While the models download, and when a download failed (lib/models.ts awaitedDownload).
  downloadingTitle: "No text yet: the models are downloading",
  downloadingBody: (models: string, amount: string, pace: string) =>
    `Downloading ${models}: ${amount}, ${pace}. Text starts once it is done; meanwhile the stations can be heard.`,
  downloadFailed: (id: string) => `the download of ${id} failed`, // when it doesn't say why
  seeDownload: "See the download",
  retry: "Retry",
  speechModelFor: (langs: string[], id: string) => `the speech model for ${and(langs)} (${id})`,
  firstRunSomeBody: (waiting: number, models: string[], gb: number | null, ready: number) =>
    `${waiting === 1 ? "It waits" : "They wait"} for ${models.length ? and(models) : waiting === 1 ? "its speech model" : "their speech models"}` +
    `, downloaded once${about(gb)}; meanwhile ${waiting === 1 ? "it" : "they"} can be heard. ` +
    `The other ${ready === 1 ? "station is" : `${ready} stations are`} ready.`,
  stationOff: "This station is stopped.",
  start: "Start",
  /** Said when a station's Start or Listen is pressed before the server is ready. */
  stillStarting: "Wavescribe is still starting: try again in a moment.",
  startStation: (name: string) => `Start ${name}`,
  switchOn: "Switch it on",
  startAndListenHint: "Hear it without writing it down; Start writes it down",
  playingOnly: "sound only; Start to write it down",
  startWriting: (name: string) => `Start writing down ${name}`,
  notRunning: "Stations not running",
  unavailable: "unavailable",
  showOnly: "Show only this station",
  stationSettings: "Station settings",
  stopStationWhat: (name: string) =>
    `Stops transcribing ${name} for everyone reading this Wavescribe.`,
  peekHint: "Click to read it; the + beside it adds a column",
  newAlert: (sev: string, what: string, where: string) => `${sev} alert · ${what} · ${where}`,
  stopStation: "Stop the station",
  stopStationConfirm: "Stop it for everyone",
  translating: "translating",
  inaudible: "inaudible",
  // A line the speech model wrote in another language than the station's. The page can't tell
  // a guest speaking that language from the model slipping into it, so the words are true of both.
  heardAs: (lang: string) => `heard as ${lang}`,
  heardAsWhy: (lang: string, station: string | null) =>
    `Speech recognition wrote this in ${lang}, not ${station ?? "the station's language"}. Either ${lang} was spoken here (a guest, a clip, a song), or it misheard, and these words may be wrong.`,
  // A line whose translation into the reader's language was left out (lib/lang's leftOut): the
  // model said it can't translate it or wrote about it instead, or its reply was far too long or
  // empty, or translating failed. The line keeps its words as heard.
  noTranslation: "no translation",
  noTranslationWhy: (why: string, lang: string) =>
    `${NO_TRANSLATION[why] ?? "No translation."} These are the words as heard, in ${lang}.`,
  // A line heard through hiss on a weak FM station (the flag `weak`, lib/weak.ts): quiet, never
  // the alert or trouble colour; the chip's hint says what it means.
  weakSignal: "weak signal",
  weakSignalWhy:
    "Heard through hiss: the FM signal was weak here, so speech recognition may have guessed some of these words. A line like this never raises an alert above low, and summaries leave it out.",
  /** What Ask (and a summary) left out of what it read: "12 weak-signal lines left out". */
  weakLeftOut: (n: number) =>
    `${n.toLocaleString("en")} weak-signal line${n === 1 ? "" : "s"} left out`,
  thinking: "Thinking… usually under a minute",
  thinkingHere: "Thinking… usually under a minute on this Mac",
  lastText: (ago: string) => `last text ${ago} ago`,
  close: "Close",
  readIn: "Read in",
  originalLanguage: "Original language",
  textSize: "Text size",
  showOriginal: "Show the original under translations",
  theme: "Theme",
  look: "Look",
  waterfall: "Waterfall",
  editList: "Edit list",
  editListHint: "Choose which stations this device shows",
  showHere: "Shown on this device",
  shown: "shown",
  hidden: "hidden",
  done: "Done",
  hiddenNote: "Hidden stations keep running; they just aren't shown here.",
  addStation: "Add a station",
  problem: "Problem",
  problemMore: "Health has the details.",
  byMachine:
    "Transcripts and translations are made by machine and can be wrong. Wavescribe is not a safety system and comes without warranty.",
  alertRulesHint: "Alerts come from the rules under",
  alertRules: "Settings → Alerts",
  connecting: "Connecting…",
  connected: "Live",
  behindBy: (min: number | null) => (min ? `Behind by ${min} min` : "Behind"),
  behindShort: (min: number | null) => (min ? `${min} min behind` : "Behind"),
  behindWhat: (min: number | null) =>
    min
      ? `Text is reaching the page about ${min} min after it was said.`
      : "Text is reaching the page late.",
  behindDo: "Too many stations for this Mac: stop one, or turn off translation for one.",
  behindDoShort: "Stop a station, or turn off translation for one.",
  colBehind: (min: number) => `${min} min behind`,
  detected: "Language detected",
  detectedOf: (names: string) => `Detected: ${names}`,
  oneOf: (names: string[]) =>
    names.length > 1
      ? `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`
      : names[0] || "",
  watching: (what: string) => `watching ${what}`,
  // Caught on the air (lib/caught.ts): one feed of what was caught of open radio without being
  // kept as a station.
  caught: "Caught on the air",
  caughtSub: "Open radio",
  /** The rail's link to Radio · Caught, on the Wavescribe machine. */
  caughtLink: (today: number) =>
    today ? `Caught on the air: ${today} today, in Radio` : "Caught on the air, in Radio",
  caughtAgo: (ago: string) => `${ago} ago`,
  caughtWhat: "Open radio, not one of your stations",
  caughtNone:
    "Nothing caught yet. What a watch or a scan writes down without being added as a station comes here: open radio only, never private or digital radio.",
  /** Caught's empty line from the server's kind_rules: `now`, the kinds whose catches come here, in
   * words; `after`, those a confirmation opens, each with its label and the act. */
  caughtNoneFor: (now: string[], after: { label: string; act: "listen" | "keep_more" }[]) => {
    const and = (l: string[]) =>
      l.length < 2 ? l.join("") : `${l.slice(0, -1).join(", ")} and ${l[l.length - 1]}`;
    const opens = after
      .map(
        (a) =>
          `${a.label} too, once you confirm you may ${a.act === "listen" ? "listen to it" : "keep its words"}.`,
      )
      .join(" ");
    return `Nothing caught yet. What a watch or a scan writes down without being added as a station comes here${now.length ? `: ${and(now)}.` : "."}${opens ? ` ${opens}` : ""}`;
  },
  outOfReach: "receiver tuned elsewhere",
  colTranslationBehind: (min: number) => `translation ${min} min behind`,
  checksSkipped:
    "Some alert checks were skipped in the last 10 minutes to keep up, so an alert from that time may be missing.",
  reconnecting: "Reconnecting…",
  connectionLost:
    "Connection to Wavescribe lost. Reconnecting; the lamps show the last known state.",
  cantConnect: "Can't connect",
  tokenTitle: "This Wavescribe asks for an access code",
  // Around the command, which is shown as code. Behind a proxy the page's settings are refused even
  // on the Wavescribe machine, so the command comes first.
  tokenBody: {
    ask: "Ask its owner for an access code (a read token). They make one on the Wavescribe machine with",
    command: (invocation?: string | null) => typed(invocation, "token make"),
    or: "(or under Settings → Connections when it isn't behind a proxy). This browser keeps the code, so it is asked for once.",
  },
  tokenLabel: "Access code",
  tokenGo: "Read",
  tokenWrong: "That code isn't accepted. Check it, or ask the owner for a new one.",
  tokenGone: "That code isn't accepted any more. Ask the owner for a new one.",
  askOffHere: "Asking is switched off for other devices on this Wavescribe.",
  tooManyTabs:
    "This tab can't connect: too many Wavescribe tabs are open in this browser. Close one.",
  read: "Read",
  radio: "Radio",
  internet: "Internet",
  internetHint:
    "Stations from around the world: hear any of them, and add the ones you want written down",
  places: "Places",
  // The lamp's menu: how listening goes, Pause listening, Health.
  lampHint: "Listening: pause, health",
  lampRunning: (n: number) =>
    n === 0
      ? "No station is running."
      : n === 1
        ? "Listening to one station."
        : `Listening to ${n} stations.`,
  pauseWhat: "Stops every station and receiver until you resume. Nothing written down is lost.",
  health: "Health",
  // Add a station, from the rail: which place adds it.
  addHint: "Add a station from the internet or from the radio",
  addFrom: "From the internet or from the radio?",
  addInternet: "From the internet",
  addInternetWhat: "Stations from around the world, or a link you have",
  addRadio: "From the radio",
  addRadioWhat: "What your receivers hear around you",
  radioHint:
    "Your receivers on a map of the radio where you are: what each one hears, and what you add",
  settings: "Settings",
  settingsHint: "Settings: alerts, languages, display, storage and privacy, connections, health",
  help: "Help",
  helpHint:
    "Help: guides to getting started, receivers and antennas, the radio, and troubleshooting; no internet needed",
  aboutScreen: "About this screen",
  helpEvery: "Every guide, on this Mac",
  noStationsYet: "No station yet.",
  // Read's first screen (firstChoices.ts): on the Wavescribe machine while it has no station.
  firstHear: "What do you want to hear?",
  firstHearWhat:
    "Choose where your first station comes from. You can add more at any time with Add a station.",
  firstInternet: "Stations from around the world",
  firstInternetWhat:
    "On the internet: news, talk and music in many languages. Hear one now, and add the ones you want written down and translated.",
  firstInternetGo: "Internet",
  firstRadio: "The radio around you",
  firstRadioWhat:
    "With a small USB radio receiver (sold as “RTL-SDR”) and its antenna: FM stations and other radio near you, with no internet at all.",
  firstRadioGo: "Radio",
  firstRadioSet: (ids: string[]) =>
    ids.length === 1 ? `Receiver ${ids[0]} is set up` : `Receivers ${and(ids)} are set up`,
  firstRadioNone: "No receiver set up yet: setting up takes you through it, step by step",
  firstRadioPlugged: (n: number) =>
    n === 1
      ? "A USB receiver is plugged in, not in use yet"
      : `${n} USB receivers are plugged in, not in use yet`,
  firstRadioSetUp: "Set up my radio",
  allHidden: "Every station is hidden on this device: Edit list shows them again.",
  noneRunning: "No station is running: start one of those stopped.",
  noStationsReader: "No station is running right now.",
  chooseStation: "Choose a station in the list to read it.",
  shortcuts: "Keyboard shortcuts",
  // Summaries: the server's "digest". Its own sentences (the notice, why there are no points,
  // why it failed) are shown as it gives them.
  summary: "Summary",
  summaryHint: "Summary: a few points from what was said while you weren't reading",
  summaryOf: (name: string) => `Summary of ${name}`,
  summaryWhat:
    "A few points from what was said, each with the lines it rests on. Up to a minute on the translation model; live translation goes first.",
  // Of every running station in the reader's list: by name while they are few, else counted.
  summaryFor: (names: string[], of: number) => {
    const few = and(names);
    if (names.length === of) return of > 4 ? `Of all ${of} running stations` : `Of ${few}`;
    return names.length > 4
      ? `Of ${names.length} of the ${of} running stations`
      : `Of ${few} (${names.length} of the ${of} running)`;
  },
  summaryNone: "No station is chosen: choose at least one.",
  summaryNoStation: "No station is running, so there is nothing to summarise.",
  chooseStations: "Choose stations",
  summaryStations: "Stations to summarise",
  summaryStationsWhat:
    "Every running station in your list is covered, whether or not its column is on screen. A station left out here stays out until this page is loaded again.",
  summaryCovers: (names: string[]) => `Covers ${and(names)}`,
  summaryCoversCount: (n: number) => `Covers ${n} stations`,
  summaryOutOf: (n: number, of: number) => `${n} of the ${of} running`,
  summaryWindow: "What to summarise",
  lastMinutes: (n: number) => (n === 60 ? "The last hour" : `The last ${n} minutes`),
  sinceLooked: "Since you last looked",
  sinceLookedAt: (t: string) => `Since you last looked, ${t}`,
  sinceLookedWhat: "When this browser last showed Wavescribe",
  sinceTime: "Since",
  sinceLabel: (t: string) => `Since ${t}`,
  untilTime: "until",
  untilHint: "Leave “until” empty for up to now.",
  betweenLabel: (from: string, to: string) => `From ${from} to ${to}`,
  lastNight: "Last night",
  lastNightLabel: (from: string, to: string) => `Last night, ${from}–${to}`,
  summarise: "Summarise",
  windowSoon: "That is less than a minute ago.",
  windowLater: "That end is still to come: leave “until” empty for up to now.",
  windowFar: (hours: number, here: boolean) =>
    `A summary goes back ${hours} hours at most${here ? "" : " from another device"}.`,
  oneAtATime: "One summary at a time: cancel this one to ask for another.",
  lastSummary: (what: string, at: string) => `${what}, asked at ${at}`,
  writing: "Writing the summary…",
  writingCost: "Live translation goes first, so it can take a few minutes.",
  // Where a summary being made stands (digest.ts, waitOf), in place of "Writing the summary…".
  summaryInLine: (behind: number) =>
    behind > 0
      ? `Waiting for its turn, behind ${behind} other ${behind === 1 ? "summary" : "summaries"}`
      : "Waiting for its turn",
  summaryBehind: (what: string[], turnIn: number | null) =>
    `${what.length ? `Waiting behind ${and(what.map((k) => WORK[k] || k.replace(/_/g, " ")))}` : "Waiting for the model"}` +
    `${turnIn ? `; its turn within about ${roughly(turnIn)}` : ""}`,
  summaryPart: (call: number, calls: number) => `Writing: part ${call} of ${calls}`,
  cancel: "Cancel",
  show: "Show",
  cancelling: "Cancelling…",
  cancelled: {
    stopped:
      "Cancelled. Wavescribe stopped making it, and the model's time goes back to live translation.",
    unreached: "Stopped waiting: Wavescribe couldn't be reached to cancel it.",
  },
  cancelledLate: "It was already written when the cancel reached Wavescribe, so here it is.",
  closeSummary: "Close the summary",
  summaryAskLang: "Which language should it be written in?",
  summaryWrite: "Write it",
  summaryLangWhere:
    "No language is set on the Wavescribe machine, so a summary asks. This page keeps your choice for its next ones.",
  summaryLangWhereHere:
    "No language is set for summaries, so one asks. This page keeps your choice for its next ones; to set one for good, choose it under Settings →",
  summaryOff: (why: string) => `Summaries aren't available: ${why}.`,
  summaryNoModel: "Summaries aren't available yet: the model that writes them isn't running.",
  askNoModel: "Asking needs the translation model, and none is running",
  summaryOffWhat: {
    no_llm_here: "Download it under Settings → Languages; summaries can be made once it's here.",
    no_llm: "Whoever runs this Wavescribe can download the translation model it needs.",
    no_store_here:
      "Summaries are made from what Wavescribe keeps, and it was started this time to keep nothing: start it again the usual way.",
    no_store: "Whoever runs this Wavescribe can start it so that it keeps what it hears.",
    remote_off: "Whoever runs this Wavescribe can allow it.",
  },
  languagesAndModels: "Languages",
  notRead: (list: string) => `Not read: ${list}.`,
  from: "From",
  lineAt: (who: string, t: string) => `${who}, ${t}: show in the transcript`,
  linesItRests: (n: number) => `The ${n} line${n === 1 ? "" : "s"} it rests on`,
  alertsInWindow: "Alerts announced in this time",
  took: (s: number) => `Took ${s} s`,
  tryAgain: "Try again",
  tryAgainAt: (t: string) => `Try again at ${t}`,
  cantReach: "Couldn't reach Wavescribe: is it still running?",
  answerUnreadable: "The answer couldn't be read.",
  summaryReady: (n: number) => `Summary ready: ${n} point${n === 1 ? "" : "s"}.`,
  readAloudWhenReady: "Read it aloud on this Mac when it's ready",
  readAloud: "Read it aloud",
  readAloudAgain: "Read it aloud again",
  readAloudTitle: "Read it aloud on this Mac",
  stopReading: "Stop",
  stopReadingTitle: "Stop reading it aloud",
  aloudStarting: "Asking this Mac to read it aloud…",
  readingAloud: (s: number) =>
    `Being read aloud on this Mac, about ${s} s. An alert's voice goes first and cuts it short.`,
  readAloudAt: (t: string) => `Reading it aloud began on this Mac at ${t}.`,
  readAloudCut: (t: string) => `Cut short: an alert was read aloud, ending at ${t}.`,
  aloudStopping: "Stopping…",
  aloudStopped: (t: string) => `Stopped reading it aloud at ${t}.`,
  aloudOtherStopped: "The other summary stopped, so this one can be read now.",
  aloudEnded: "Reading it aloud had already ended.",
  aloudGone: "No longer available to read aloud: ask for the summary again.",
  aloudSpeaking: "Another summary is being read aloud on this Mac.",
  aloudNoVoice: (lang: string) =>
    `No voice reads ${lang} on this Mac yet: give it one under Voices for spoken alerts, in`,
  notReadAloud: (why: string) => `Not read aloud. ${why}`,
  summaryOfThis: "Summary of this station…",
  nowAsk: "What are they talking about now?",
  nowWorking: "Reading the last few minutes…",
  nowClose: "Put this away",
};

/** While only translation gave way: the load's own reason, as a sentence. */
export function pausedLines(reason?: string | null): string[] {
  const r = reason?.trim();
  return r ? [/[.!?]$/.test(r) ? r : `${r}.`] : [];
}

/** Why the text is late, as sentences: how late, the server's reason (sent without a full stop)
 * and what to do, without "Too many stations" twice when the reason already says it. */
export function behindLines(minutes: number | null, reason?: string | null): string[] {
  const r = reason?.trim();
  const said = r ? (/[.!?]$/.test(r) ? r : `${r}.`) : null;
  const todo = r && /^too many stations/i.test(r) ? T.behindDoShort : T.behindDo;
  return [T.behindWhat(minutes), said, todo].filter((x): x is string => !!x);
}
