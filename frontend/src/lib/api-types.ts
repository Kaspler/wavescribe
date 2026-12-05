// Made by scripts/openapi_types.py from docs/openapi.json: don't edit it, run the script after the
// API's description changes. For each /api/v1 operation, what its path holds (`params`), the query
// it takes, the body it is sent and the answer it gives; lib/http.ts's v1() checks a request
// against them. The commit checks hold this file to docs/openapi.json.

export type Refusal = {
  /** why, in a sentence for the person */
  error: string;
  /** why, for a program (docs/API.md) */
  code: string;
};

/** GET /api/v1/ (read token): The API's version, and the token this request came with */
export interface ApiIndex {
  answer: {
    api: "v1";
    version: string;
    token: {
      /** the token's id, as the token list shows it (`token list` on the command line) */
      id: string;
      label: string;
      scopes: Array<"read" | "push" | "control" | "admin">;
      /** when it was made, in seconds since 1970 */
      created?: number;
      /** on this machine it reads everything kept, radio that stays here included */
      all_kept?: boolean;
      /** a control or admin token that may also be used from other machines */
      remote?: boolean;
    };
    /** the request came from this machine, not through a proxy */
    here: boolean;
    /** what the token's scopes let it do */
    grants?: Array<"read" | "push" | "control" | "admin">;
    /** where the API description is */
    openapi?: string;
  };
}

/** GET /api/v1/status (read token): How listening stands: running or not, how many stations, a problem if any */
export interface GetStatus {
  answer: {
    version: string;
    /** when this run started (ISO 8601) */
    started?: string;
    /** as the page's header says it */
    state: "listening" | "paused" | "loading" | "problem";
    /** what is wrong, when state is problem */
    problem?: string | null;
    paused: boolean;
    /** the models are loaded */
    ready: boolean;
    /** how many stations there are */
    stations: number;
    /** how many of them run now */
    listening: number;
  };
}

/** GET /api/v1/hello (no token): Where this Wavescribe is and how it stands, for a program that started it or watches it; no token needed */
export interface GetHello {
  answer: {
    app: "wavescribe";
    version: string;
    /** its process; only to this machine */
    pid?: number;
    host: string;
    port: number;
    /** its page, at this machine's loopback address */
    url: string;
    /** its home folder; only to this machine */
    home?: string;
    /** when this run started (ISO 8601) */
    started: string;
    paused?: boolean;
    /** how many stations there are: 0 in a new home */
    stations: number;
    /** how many of them run now */
    listening: number;
    /** the models are loaded */
    ready?: boolean;
    state: "listening" | "paused" | "loading" | "problem";
    problem?: string | null;
    /** the model downloads now */
    downloads?: Record<string, unknown>;
    /** the Mac app started it */
    mac_app?: boolean;
    /** who shows notifications: app, server, or none while the program says they are turned off; only to this machine */
    notifier?: string;
    /** something waits on the Mac's question about the microphone (a test of the sound, a station on an input starting), which the Mac app then asks; only to this machine */
    microphone_question?: boolean;
  };
}

/** POST /api/v1/notify/test (no token): Send a test notification, sounding as a high alert does, the way a real one would be shown. Refusal codes: notify_here_only, no_notifier */
export interface TestNotification {
  answer: {
    shown_by: "app" | "server" | "nobody";
    /** this machine can't show notifications: it was only written to the log */
    logged_only?: boolean;
    /** why it isn't on screen, with logged_only, or while they are turned off */
    why?: string;
  };
}

/** POST /api/v1/notify/{id}/{answer} (no token): What became of a notification a program on this machine took over: shown, or failed with why (then Wavescribe posts it itself). Refusal codes: notify_here_only, not_found, late, no_notifier */
export interface AnswerNotification {
  params: {
    id: string;
    answer: "shown" | "failed";
  };
  body?: {
    /** why it couldn't be shown */
    why?: string;
  };
  answer: {
    shown_by: "app" | "server";
  };
}

/** GET /api/v1/health (control token): The machine's health, as the page's Health shows it: memory, power, the store, outputs and models */
export interface GetHealth {
  answer: Record<string, unknown>;
}

/** GET /api/v1/stations (read token): The stations, each as the page lists it, and what a new one is made from */
export interface ListStations {
  answer: {
    stations: Array<{
      id: string;
      name: string;
      language?: string;
      translate_to?: string[];
      kind: "stream" | "sdr" | "remote" | "input";
      running: boolean;
      disabled?: boolean;
      available?: boolean;
      /** why it can't run, or runs less */
      reason?: string | null;
      /** its kind of radio (broadcast, amateur, utility, private, digital) */
      privacy?: string | null;
      transcribe?: boolean;
      translate?: boolean;
      asr_model?: string | null;
      mt_model?: string | null;
      /** why a radio station kept on doesn't run now */
      waiting_why?: string | null;
      /** a radio station's band of the region's plan, by id */
      band?: string | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** a radio station's receiver, by id, or any (whichever hears it) */
      device?: string;
      /** a broadcast FM station's frequency in MHz */
      fm_mhz?: number[];
      /** a radio station's frequency in MHz (NFM or AM) */
      mhz?: number[];
      /** a band watch: a band's id, or [lo_mhz, hi_mhz] */
      watch?: string | number[] | null;
      /** plays without text until its models are downloaded (reason says which) */
      listen_only?: boolean;
      /** why its receiver doesn't hear it */
      out_of_reach?: string | null;
      /** the receiver it was given, by id, or any */
      receiver?: string | null;
      /** the receiver it stays on (or any), where it is pinned */
      pinned?: string | null;
      /** switched on: written whenever a receiver hears it */
      kept?: boolean;
      /** the receiver writing it now, by id */
      written_by?: string | null;
      /** why a station kept on doesn't run now */
      waiting?: "off" | "confirm" | "no_receiver" | "unplugged" | "held" | "turn" | null;
      /** the one receiver it waits for, by id: the one waiting_why names */
      waiting_on?: string | null;
      input?: {
        /** the input's name, as this machine lists it; null but to the page and admin tokens used on this machine, since it says what is plugged in here */
        device: string | null;
        /** whether it is the microphone or a cable from a radio */
        via: "cable" | "microphone";
        /** how loud what comes in is: silent, low, good or loud; null while it doesn't run */
        level: "silent" | "low" | "good" | "loud" | null;
        /** its loudness in dBFS (0 is the loudest) */
        level_db: number | null;
        /** whether its sound may be kept and played: never for a microphone */
        keeps_sound: boolean;
        /** a microphone: whether what it writes down may leave this machine (off until the person turns it on, POST /stations/{id}/microphone); null for a cable, which follows its kind of radio */
        leaves: boolean | null;
        /** why it hears nothing: unplugged, microphone_ask (the system asks the person whether it may record), microphone_unanswered (asked for a while unanswered: it can't be shown where this runs) or microphone_refused (they said no); null while it hears */
        state: "unplugged" | "microphone_ask" | "microphone_unanswered" | "microphone_refused" | null;
      };
    }>;
    defaults: {
      /** the language a new station is in, BCP-47; null where none is given */
      language: string | null;
      /** the home's translation languages, BCP-47 */
      translate_to: string[];
      /** the home's languages: never chosen, the original words only, or chosen */
      translate_state: "unset" | "none" | "set";
    };
  };
}

/** POST /api/v1/stations (control token): Add a station: an internet stream, radio on a receiver, or a sound input. Refusal codes: acknowledge, input_taken, microphone_guessed, language, retune, not_reached, out_of_band, scope, not_given, stopping, inputs_here_only, terms */
export interface AddStation {
  body?: {
    /** made from the name when not given */
    id?: string;
    /** what to call it; needed to add one, but on a sound input, which is called by what it is until named (Microphone, Radio by cable) */
    name?: string;
    /** BCP-47, or auto */
    language?: string;
    /** BCP-47 tags; null follows the home's */
    translate_to?: string[] | null;
    alert_languages?: string[];
    /** an internet stream's URL */
    stream?: string;
    /** an internet stream's HLS address (.m3u8); with stream too, stream is heard */
    stream_hls?: string;
    /** another Wavescribe's address, to follow one of its stations through its feed */
    remote?: string;
    /** with remote: that station's id over there */
    remote_station?: string;
    /** with remote: a feed token that Wavescribe gave, where it asks for one */
    remote_token?: string;
    /** a remote station's kind of radio, as that Wavescribe says it; a sound input's, the kind of radio it hears (broadcast unless given), which a change corrects: what was kept keeps the kind it was kept as, and what leaves goes by the stricter. A kind that asks a confirmation to listen to is refused until it is given (acknowledge) */
    privacy?: "broadcast" | "amateur" | "utility" | "private" | "digital";
    /** a sound input it hears: its name, or {device, via, key}; a change may give via alone, the input staying the one it is; one input is one station */
    input?: string | {
      /** the input's name, as GET /inputs lists it */
      device?: string;
      /** microphone or cable; left out, guessed from the input (a guess: change it when it is wrong) */
      via?: "cable" | "microphone";
      /** what the system knows it by, as GET /inputs lists it */
      key?: string;
    };
    /** write down what is said (false: listen only) */
    transcribe?: boolean;
    translate?: boolean;
    asr_model?: string | null;
    mt_model?: string | null;
    /** switched off: not started, kept in the list */
    disabled?: boolean;
    priority?: number;
    /** a radio station's receiver, by id, or any (whichever hears it) */
    device?: string;
    /** a radio station's frequency in MHz (NFM or AM) */
    mhz?: number[];
    /** a broadcast FM station's frequency in MHz */
    fm_mhz?: number[];
    /** nfm or am, for mhz */
    mode?: string;
    /** a narrowband channel's width in kHz */
    channel_khz?: number;
    /** a narrowband channel's squelch level in dBFS; left out, it is automatic */
    squelch_db?: number;
    /** broadcast FM's de-emphasis: 50 (most of the world) or 75 (the Americas) */
    deemphasis_us?: number;
    /** a medium-wave frequency in kHz, kept with the station as a note; to hear it there, add a station at that frequency (mhz, am) on a receiver that reaches medium wave */
    mw_khz?: number;
    /** with language auto: the languages it may be; empty: any */
    languages?: string[];
    /** stay on its receiver: a move that would leave it unwritten is refused */
    pin?: boolean;
    /** a stricter kind of radio kept for it after a change of region */
    privacy_floor?: "broadcast" | "amateur" | "utility" | "private" | "digital";
    /** a band watch: a band's id, or [lo_mhz, hi_mhz] */
    watch?: string | number[];
    /** a band watch: how far over its noise a channel counts as busy, in dB */
    threshold_db?: number;
    /** an internet stream: open it even when its HTTPS certificate can't be checked (expired, another name, self-signed), so anyone on the way could change what it sends; true needs an admin token, false (taking it back) a control token */
    accept_invalid_certificate?: boolean;
    /** start it now */
    start?: boolean;
    /** yes to moving its receiver, when the answer asked (code retune) */
    retune?: boolean;
  };
  answer: {
    id: string;
    name: string;
    language?: string;
    translate_to?: string[];
    kind: "stream" | "sdr" | "remote" | "input";
    running: boolean;
    disabled?: boolean;
    available?: boolean;
    /** why it can't run, or runs less */
    reason?: string | null;
    /** its kind of radio (broadcast, amateur, utility, private, digital) */
    privacy?: string | null;
    transcribe?: boolean;
    translate?: boolean;
    asr_model?: string | null;
    mt_model?: string | null;
    /** why a radio station kept on doesn't run now */
    waiting_why?: string | null;
    /** a radio station's band of the region's plan, by id */
    band?: string | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
    /** a radio station's receiver, by id, or any (whichever hears it) */
    device?: string;
    /** a broadcast FM station's frequency in MHz */
    fm_mhz?: number[];
    /** a radio station's frequency in MHz (NFM or AM) */
    mhz?: number[];
    /** a band watch: a band's id, or [lo_mhz, hi_mhz] */
    watch?: string | number[] | null;
    /** plays without text until its models are downloaded (reason says which) */
    listen_only?: boolean;
    /** why its receiver doesn't hear it */
    out_of_reach?: string | null;
    /** the receiver writing it now; null while it waits */
    receiver?: {
      id: string;
      /** left out where the kind of radio there may not be given to this token */
      center_mhz?: number;
      /** it changed place for this */
      moved: boolean;
      /** only when it took a gain given by hand for the station: that gain */
      gain_db?: number;
      /** with gain_db: what it says, naming the other stations that run at that gain too */
      gain_words?: string;
    } | null;
    /** the receiver it stays on (or any), where it is pinned */
    pinned?: string | null;
    /** switched on: written whenever a receiver hears it */
    kept?: boolean;
    /** the receiver writing it now, by id */
    written_by?: string | null;
    /** why a station kept on doesn't run now */
    waiting?: "off" | "confirm" | "no_receiver" | "unplugged" | "held" | "turn" | null;
    /** the one receiver it waits for, by id: the one waiting_why names */
    waiting_on?: string | null;
    input?: {
      /** the input's name, as this machine lists it; null but to the page and admin tokens used on this machine, since it says what is plugged in here */
      device: string | null;
      /** whether it is the microphone or a cable from a radio */
      via: "cable" | "microphone";
      /** how loud what comes in is: silent, low, good or loud; null while it doesn't run */
      level: "silent" | "low" | "good" | "loud" | null;
      /** its loudness in dBFS (0 is the loudest) */
      level_db: number | null;
      /** whether its sound may be kept and played: never for a microphone */
      keeps_sound: boolean;
      /** a microphone: whether what it writes down may leave this machine (off until the person turns it on, POST /stations/{id}/microphone); null for a cable, which follows its kind of radio */
      leaves: boolean | null;
      /** why it hears nothing: unplugged, microphone_ask (the system asks the person whether it may record), microphone_unanswered (asked for a while unanswered: it can't be shown where this runs) or microphone_refused (they said no); null while it hears */
      state: "unplugged" | "microphone_ask" | "microphone_unanswered" | "microphone_refused" | null;
    };
    /** a receiver lent elsewhere kept as its place */
    loan_kept?: {
      receiver: string;
      /** the move's own answer, with undo */
      moved: Record<string, unknown>;
      stopped: string[];
      words: string;
    } | null;
    /** a station on a sound input whose via was left out and taken as a microphone for being unsure: the sentence that says so, and how to say it is a cable */
    guess?: string | null;
  };
}

/** GET /api/v1/stations/{id} (read token): One station, as the page lists it. Refusal codes: not_found */
export interface GetStation {
  params: {
    id: string;
  };
  answer: {
    id: string;
    name: string;
    language?: string;
    translate_to?: string[];
    kind: "stream" | "sdr" | "remote" | "input";
    running: boolean;
    disabled?: boolean;
    available?: boolean;
    /** why it can't run, or runs less */
    reason?: string | null;
    /** its kind of radio (broadcast, amateur, utility, private, digital) */
    privacy?: string | null;
    transcribe?: boolean;
    translate?: boolean;
    asr_model?: string | null;
    mt_model?: string | null;
    /** why a radio station kept on doesn't run now */
    waiting_why?: string | null;
    /** a radio station's band of the region's plan, by id */
    band?: string | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
    /** a radio station's receiver, by id, or any (whichever hears it) */
    device?: string;
    /** a broadcast FM station's frequency in MHz */
    fm_mhz?: number[];
    /** a radio station's frequency in MHz (NFM or AM) */
    mhz?: number[];
    /** a band watch: a band's id, or [lo_mhz, hi_mhz] */
    watch?: string | number[] | null;
    /** plays without text until its models are downloaded (reason says which) */
    listen_only?: boolean;
    /** why its receiver doesn't hear it */
    out_of_reach?: string | null;
    /** the receiver it was given, by id, or any */
    receiver?: string | null;
    /** the receiver it stays on (or any), where it is pinned */
    pinned?: string | null;
    /** switched on: written whenever a receiver hears it */
    kept?: boolean;
    /** the receiver writing it now, by id */
    written_by?: string | null;
    /** why a station kept on doesn't run now */
    waiting?: "off" | "confirm" | "no_receiver" | "unplugged" | "held" | "turn" | null;
    /** the one receiver it waits for, by id: the one waiting_why names */
    waiting_on?: string | null;
    input?: {
      /** the input's name, as this machine lists it; null but to the page and admin tokens used on this machine, since it says what is plugged in here */
      device: string | null;
      /** whether it is the microphone or a cable from a radio */
      via: "cable" | "microphone";
      /** how loud what comes in is: silent, low, good or loud; null while it doesn't run */
      level: "silent" | "low" | "good" | "loud" | null;
      /** its loudness in dBFS (0 is the loudest) */
      level_db: number | null;
      /** whether its sound may be kept and played: never for a microphone */
      keeps_sound: boolean;
      /** a microphone: whether what it writes down may leave this machine (off until the person turns it on, POST /stations/{id}/microphone); null for a cable, which follows its kind of radio */
      leaves: boolean | null;
      /** why it hears nothing: unplugged, microphone_ask (the system asks the person whether it may record), microphone_unanswered (asked for a while unanswered: it can't be shown where this runs) or microphone_refused (they said no); null while it hears */
      state: "unplugged" | "microphone_ask" | "microphone_unanswered" | "microphone_refused" | null;
    };
  };
}

/** POST /api/v1/stations/{id} (control token): Change a station: what is given changes. Refusal codes: not_found, acknowledge, input_taken, microphone_guessed, not_input, input_device, scope, not_given, stopping, inputs_here_only */
export interface UpdateStation {
  params: {
    id: string;
  };
  body?: {
    /** what to call it; needed to add one, but on a sound input, which is called by what it is until named (Microphone, Radio by cable) */
    name?: string | null;
    /** BCP-47, or auto */
    language?: string | null;
    /** BCP-47 tags; null follows the home's */
    translate_to?: string[] | null;
    alert_languages?: string[] | null;
    /** an internet stream's URL */
    stream?: string | null;
    /** an internet stream's HLS address (.m3u8); with stream too, stream is heard */
    stream_hls?: string | null;
    /** another Wavescribe's address, to follow one of its stations through its feed */
    remote?: string | null;
    /** with remote: that station's id over there */
    remote_station?: string | null;
    /** with remote: a feed token that Wavescribe gave, where it asks for one */
    remote_token?: string | null;
    /** a remote station's kind of radio, as that Wavescribe says it; a sound input's, the kind of radio it hears (broadcast unless given), which a change corrects: what was kept keeps the kind it was kept as, and what leaves goes by the stricter. A kind that asks a confirmation to listen to is refused until it is given (acknowledge) */
    privacy?: "broadcast" | "amateur" | "utility" | "private" | "digital" | null;
    /** a sound input it hears: its name, or {device, via, key}; a change may give via alone, the input staying the one it is; one input is one station */
    input?: string | {
      /** the input's name, as GET /inputs lists it */
      device?: string;
      /** microphone or cable; left out, guessed from the input (a guess: change it when it is wrong) */
      via?: "cable" | "microphone";
      /** what the system knows it by, as GET /inputs lists it */
      key?: string;
    } | null;
    /** write down what is said (false: listen only) */
    transcribe?: boolean | null;
    translate?: boolean | null;
    asr_model?: string | null;
    mt_model?: string | null;
    /** switched off: not started, kept in the list */
    disabled?: boolean | null;
    priority?: number | null;
    /** a radio station's receiver, by id, or any (whichever hears it) */
    device?: string | null;
    /** a radio station's frequency in MHz (NFM or AM) */
    mhz?: number[] | null;
    /** a broadcast FM station's frequency in MHz */
    fm_mhz?: number[] | null;
    /** nfm or am, for mhz */
    mode?: string | null;
    /** a narrowband channel's width in kHz */
    channel_khz?: number | null;
    /** a narrowband channel's squelch level in dBFS; left out, it is automatic */
    squelch_db?: number | null;
    /** broadcast FM's de-emphasis: 50 (most of the world) or 75 (the Americas) */
    deemphasis_us?: number | null;
    /** a medium-wave frequency in kHz, kept with the station as a note; to hear it there, add a station at that frequency (mhz, am) on a receiver that reaches medium wave */
    mw_khz?: number | null;
    /** with language auto: the languages it may be; empty: any */
    languages?: string[] | null;
    /** stay on its receiver: a move that would leave it unwritten is refused */
    pin?: boolean | null;
    /** a stricter kind of radio kept for it after a change of region */
    privacy_floor?: "broadcast" | "amateur" | "utility" | "private" | "digital" | null;
    /** an internet stream: open it even when its HTTPS certificate can't be checked (expired, another name, self-signed), so anyone on the way could change what it sends; true needs an admin token, false (taking it back) a control token */
    accept_invalid_certificate?: boolean | null;
  };
  answer: {
    id: string;
    name: string;
    language?: string;
    translate_to?: string[];
    kind: "stream" | "sdr" | "remote" | "input";
    running: boolean;
    disabled?: boolean;
    available?: boolean;
    /** why it can't run, or runs less */
    reason?: string | null;
    /** its kind of radio (broadcast, amateur, utility, private, digital) */
    privacy?: string | null;
    transcribe?: boolean;
    translate?: boolean;
    asr_model?: string | null;
    mt_model?: string | null;
    /** why a radio station kept on doesn't run now */
    waiting_why?: string | null;
    /** a radio station's band of the region's plan, by id */
    band?: string | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
    /** a radio station's receiver, by id, or any (whichever hears it) */
    device?: string;
    /** a broadcast FM station's frequency in MHz */
    fm_mhz?: number[];
    /** a radio station's frequency in MHz (NFM or AM) */
    mhz?: number[];
    /** a band watch: a band's id, or [lo_mhz, hi_mhz] */
    watch?: string | number[] | null;
    /** plays without text until its models are downloaded (reason says which) */
    listen_only?: boolean;
    /** why its receiver doesn't hear it */
    out_of_reach?: string | null;
    /** the receiver it was given, by id, or any */
    receiver?: string | null;
    /** the receiver it stays on (or any), where it is pinned */
    pinned?: string | null;
    /** switched on: written whenever a receiver hears it */
    kept?: boolean;
    /** the receiver writing it now, by id */
    written_by?: string | null;
    /** why a station kept on doesn't run now */
    waiting?: "off" | "confirm" | "no_receiver" | "unplugged" | "held" | "turn" | null;
    /** the one receiver it waits for, by id: the one waiting_why names */
    waiting_on?: string | null;
    input?: {
      /** the input's name, as this machine lists it; null but to the page and admin tokens used on this machine, since it says what is plugged in here */
      device: string | null;
      /** whether it is the microphone or a cable from a radio */
      via: "cable" | "microphone";
      /** how loud what comes in is: silent, low, good or loud; null while it doesn't run */
      level: "silent" | "low" | "good" | "loud" | null;
      /** its loudness in dBFS (0 is the loudest) */
      level_db: number | null;
      /** whether its sound may be kept and played: never for a microphone */
      keeps_sound: boolean;
      /** a microphone: whether what it writes down may leave this machine (off until the person turns it on, POST /stations/{id}/microphone); null for a cable, which follows its kind of radio */
      leaves: boolean | null;
      /** why it hears nothing: unplugged, microphone_ask (the system asks the person whether it may record), microphone_unanswered (asked for a while unanswered: it can't be shown where this runs) or microphone_refused (they said no); null while it hears */
      state: "unplugged" | "microphone_ask" | "microphone_unanswered" | "microphone_refused" | null;
    };
  };
}

/** DELETE /api/v1/stations/{id} (control token): Delete a station; what it wrote stays, until How long it's kept removes it. Refusal codes: not_found, from_file, stopping */
export interface DeleteStation {
  params: {
    id: string;
  };
  answer: {
    ok: boolean;
  };
}

/** POST /api/v1/stations/{id}/confirm (admin token): Confirm that the person may listen to this station's kind of radio where they are (for the kind, as /radio/confirmations does). Refusal codes: not_found, region_changed, stopping, terms */
export interface ConfirmStation {
  params: {
    id: string;
  };
  body?: {
    /** also switch it on, when it was off until confirmed */
    switch_on?: boolean;
    /** a station kept as a stricter kind after a change of region: the kind this region counts it as (its privacy_region), as the person was shown it; that kind is confirmed instead and the stricter one dropped */
    follow_region?: "broadcast" | "amateur" | "utility" | "private" | "digital";
  };
  answer: {
    id: string;
    name: string;
    language?: string;
    translate_to?: string[];
    kind: "stream" | "sdr" | "remote" | "input";
    running: boolean;
    disabled?: boolean;
    available?: boolean;
    /** why it can't run, or runs less */
    reason?: string | null;
    /** its kind of radio (broadcast, amateur, utility, private, digital) */
    privacy?: string | null;
    transcribe?: boolean;
    translate?: boolean;
    asr_model?: string | null;
    mt_model?: string | null;
    /** why a radio station kept on doesn't run now */
    waiting_why?: string | null;
    /** a radio station's band of the region's plan, by id */
    band?: string | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
    /** a radio station's receiver, by id, or any (whichever hears it) */
    device?: string;
    /** a broadcast FM station's frequency in MHz */
    fm_mhz?: number[];
    /** a radio station's frequency in MHz (NFM or AM) */
    mhz?: number[];
    /** a band watch: a band's id, or [lo_mhz, hi_mhz] */
    watch?: string | number[] | null;
    /** plays without text until its models are downloaded (reason says which) */
    listen_only?: boolean;
    /** why its receiver doesn't hear it */
    out_of_reach?: string | null;
    /** the receiver it was given, by id, or any */
    receiver?: string | null;
    /** the receiver it stays on (or any), where it is pinned */
    pinned?: string | null;
    /** switched on: written whenever a receiver hears it */
    kept?: boolean;
    /** the receiver writing it now, by id */
    written_by?: string | null;
    /** why a station kept on doesn't run now */
    waiting?: "off" | "confirm" | "no_receiver" | "unplugged" | "held" | "turn" | null;
    /** the one receiver it waits for, by id: the one waiting_why names */
    waiting_on?: string | null;
    input?: {
      /** the input's name, as this machine lists it; null but to the page and admin tokens used on this machine, since it says what is plugged in here */
      device: string | null;
      /** whether it is the microphone or a cable from a radio */
      via: "cable" | "microphone";
      /** how loud what comes in is: silent, low, good or loud; null while it doesn't run */
      level: "silent" | "low" | "good" | "loud" | null;
      /** its loudness in dBFS (0 is the loudest) */
      level_db: number | null;
      /** whether its sound may be kept and played: never for a microphone */
      keeps_sound: boolean;
      /** a microphone: whether what it writes down may leave this machine (off until the person turns it on, POST /stations/{id}/microphone); null for a cable, which follows its kind of radio */
      leaves: boolean | null;
      /** why it hears nothing: unplugged, microphone_ask (the system asks the person whether it may record), microphone_unanswered (asked for a while unanswered: it can't be shown where this runs) or microphone_refused (they said no); null while it hears */
      state: "unplugged" | "microphone_ask" | "microphone_unanswered" | "microphone_refused" | null;
    };
  };
}

/** POST /api/v1/stations/{id}/start (control token): Start a station. Refusal codes: not_found, unconfirmed, switched_off, retune, out_of_reach, held, set_aside, stopping, terms */
export interface StartStation {
  params: {
    id: string;
  };
  body?: {
    /** for this run only: play it, write nothing down */
    listen_only?: boolean;
    /** yes to moving its receiver, when the answer asked (code retune) */
    retune?: boolean;
  };
  answer: {
    ok: boolean;
    /** false: started, kept, and waiting (waiting_why says why) */
    running?: boolean;
    /** while it waits, why: no_receiver, unplugged, held; else, after its receiver moved, the ids of the stations that move left waiting */
    waiting?: string | string[];
    /** why it waits, in words */
    waiting_why?: string;
    /** a receiver lent elsewhere kept as its place */
    loan_kept?: {
      receiver: string;
      /** the move's own answer, with undo */
      moved: Record<string, unknown>;
      stopped: string[];
      words: string;
    } | null;
    /** the receiver writing it now; null while it waits */
    receiver?: {
      id: string;
      /** left out where the kind of radio there may not be given to this token */
      center_mhz?: number;
      /** it changed place for this */
      moved: boolean;
      /** only when it took a gain given by hand for the station: that gain */
      gain_db?: number;
      /** with gain_db: what it says, naming the other stations that run at that gain too */
      gain_words?: string;
    } | null;
    /** after its receiver moved: the stations that move left out */
    unfit?: Array<{
      id: string;
      name: string;
      running: boolean;
    }>;
    /** after its receiver moved: the hand tuner had it and let it go */
    live_closed?: boolean;
    /** moved to it, but it couldn't start: why, in words */
    start_error?: string | null;
  };
}

/** POST /api/v1/stations/{id}/stop (control token): Stop a station. Refusal codes: not_found */
export interface StopStation {
  params: {
    id: string;
  };
  answer: {
    ok: boolean;
  };
}

/** POST /api/v1/stop (admin token): Stop this Wavescribe: it answers first, then stops as Ctrl-C stops it */
export interface StopServing {
  answer: {
    /** true: it stops once this answer is sent */
    stopping: boolean;
  };
}

/** POST /api/v1/pause (control token): Pause listening: every station stops until resume; nothing is forgotten */
export interface Pause {
  answer: {
    paused: boolean;
    /** when it was paused (seconds since 1970) */
    since: number | null;
    /** the stations resume starts again */
    resumes: string[];
  };
}

/** POST /api/v1/resume (control token): Resume listening after a pause. Refusal codes: terms */
export interface Resume {
  answer: {
    paused: boolean;
    /** when it was paused (seconds since 1970) */
    since: number | null;
    /** the stations resume starts again */
    resumes: string[];
  };
}

/** GET /api/v1/utterances (read token): What was said: the lines of the last hour, or of a span, or after a line. Refusal codes: bad_station, terms */
export interface ListUtterances {
  query?: {
    /** from this time on, in seconds since 1970 */
    since?: number;
    /** up to this time */
    until?: number;
    /** after this line (its id, or an event's cursor) */
    since_id?: string;
    /** one station's lines just before this line */
    before_id?: number;
    /** one station's lines about this line */
    around_id?: number;
    /** one station's lines about the line said at this moment, in seconds since 1970 */
    at?: number;
    /** only these stations (ids, comma-separated); caught.air: what was caught on the air and isn't added as a station */
    stations?: string[];
    /** at most this many (default 500; with before_id, around_id or at, or of caught.air, default 300, 50 about a line, and at most 300) */
    limit?: number;
    /** only these translations (BCP-47 tags, comma-separated) */
    langs?: string[];
  };
  answer: {
    utterances: Array<{
      type: "utterance";
      version?: number;
      /** the line's id (since_id resumes) */
      id: number | null;
      node?: Record<string, unknown>;
      station: {
        id: string;
        name: string;
        language?: string | null;
        privacy?: string | null;
      };
      /** when it began (ISO 8601) */
      time: string;
      /** when it began, in seconds since 1970 */
      t_start?: number;
      duration?: number | null;
      language?: string | null;
      /** what was said, in its own language */
      text: string;
      /** BCP-47 tag → text */
      translations?: Record<string, string>;
      flags?: string[];
      rules?: string[];
      /** each rule it matched, where and with which alert; always given */
      hits?: Array<{
        /** the alert rule it matched, as saved (GET /rules) */
        rule: string;
        /** how serious the rule says it is, on this line */
        severity: string;
        /** the alert it raised or joined (GET /alerts/{id}); left out where none is kept for it yet (a line just heard) and where this token isn't given that alert */
        alert?: number;
        /** where the rule's words are in text: the first character and the one after the last */
        spans: number[][];
      }>;
      /** whether its sound is kept here; always given, whether or not this machine has a URL to give it at (audio_url) */
      audio?: boolean;
      /** where its sound is, where it is kept and this machine has a URL */
      audio_url?: string;
      via?: string[];
      /** where it was heard, in Hz; null where there is none (a stream), and so where this token may not be told it */
      freq_hz?: number | null;
      /** what the band plan calls where it was heard ("PMR446, channel 3"); null where nothing names it (a stream, a frequency no band lists), and so where this token may not be told it */
      label?: string | null;
      /** that band's id; null as label is */
      band?: string | null;
      /** the channel's number in that band; null where the band numbers none, and as label is */
      channel?: number | null;
      /** true: caught on the air, not said on a station here; always given */
      caught?: boolean;
      untrusted?: boolean;
    }>;
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
  };
}

/** GET /api/v1/utterances/days (read token): The days a station has text on, oldest first, in a time zone. Refusal codes: bad_station, bad_tz, terms */
export interface ListDays {
  query: {
    /** the station (its id) */
    station: string;
    /** the time zone the days are in, by its name (Europe/Paris, UTC); this machine's when left out */
    tz?: string;
  };
  answer: {
    station: string;
    tz: string | null;
    days: Array<{
      /** the day, YYYY-MM-DD */
      date: string;
      /** its first line, in seconds since 1970 */
      first: number;
      /** its last line */
      last: number;
    }>;
  };
}

/** GET /api/v1/search (read token): Search what was said, in its own words and in translation; newest first. Refusal codes: no_store, terms */
export interface Search {
  query: {
    /** every word must be there; "a phrase" in quotes in order; *word anywhere in a word */
    q: string;
    /** only this station */
    station?: string;
    /** at most this many (default 60) */
    limit?: number;
  };
  answer: {
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
    results: Array<{
      utterance: {
        type: "utterance";
        version?: number;
        /** the line's id (since_id resumes) */
        id: number | null;
        node?: Record<string, unknown>;
        station: {
          id: string;
          name: string;
          language?: string | null;
          privacy?: string | null;
        };
        /** when it began (ISO 8601) */
        time: string;
        /** when it began, in seconds since 1970 */
        t_start?: number;
        duration?: number | null;
        language?: string | null;
        /** what was said, in its own language */
        text: string;
        /** BCP-47 tag → text */
        translations?: Record<string, string>;
        flags?: string[];
        rules?: string[];
        /** each rule it matched, where and with which alert; always given */
        hits?: Array<{
          /** the alert rule it matched, as saved (GET /rules) */
          rule: string;
          /** how serious the rule says it is, on this line */
          severity: string;
          /** the alert it raised or joined (GET /alerts/{id}); left out where none is kept for it yet (a line just heard) and where this token isn't given that alert */
          alert?: number;
          /** where the rule's words are in text: the first character and the one after the last */
          spans: number[][];
        }>;
        /** whether its sound is kept here; always given, whether or not this machine has a URL to give it at (audio_url) */
        audio?: boolean;
        /** where its sound is, where it is kept and this machine has a URL */
        audio_url?: string;
        via?: string[];
        /** where it was heard, in Hz; null where there is none (a stream), and so where this token may not be told it */
        freq_hz?: number | null;
        /** what the band plan calls where it was heard ("PMR446, channel 3"); null where nothing names it (a stream, a frequency no band lists), and so where this token may not be told it */
        label?: string | null;
        /** that band's id; null as label is */
        band?: string | null;
        /** the channel's number in that band; null where the band numbers none, and as label is */
        channel?: number | null;
        /** true: caught on the air, not said on a station here; always given */
        caught?: boolean;
        untrusted?: boolean;
      };
      /** the matching text, matches between  and  */
      snippet: string;
      field?: "source" | "translation";
      field_lang?: string | null;
    }>;
  };
}

/** GET /api/v1/alerts (read token): The recent alerts, newest first, each with the lines just before it. Refusal codes: terms */
export interface ListAlerts {
  query?: {
    /** from this time on, in seconds since 1970 */
    since?: number;
    /** only these translations (BCP-47 tags, comma-separated) */
    langs?: string[];
  };
  answer: {
    alerts: Array<{
      type: "alert";
      version?: number;
      id: number | null;
      node?: Record<string, unknown>;
      rule: string | null;
      kind?: string;
      severity: string | null;
      status?: string | null;
      time?: string;
      first_at?: number | null;
      last_at?: number | null;
      mentions?: number;
      terms?: string[];
      reason?: string | null;
      /** for a rule whose matches the LLM confirms (verify): true, it confirmed the match; false, raised without its answer; null, nothing was to be checked, or its answer hasn't come */
      checked?: boolean | null;
      station?: {
        id: string;
        name: string;
        language?: string | null;
        privacy?: string | null;
      } | null;
      stations?: Array<{
        id: string;
        name: string;
        language?: string | null;
        privacy?: string | null;
      }>;
      language?: string | null;
      /** what was said; empty when its words may not leave this machine */
      text: string;
      translations?: Record<string, string>;
      context?: Array<Record<string, unknown>>;
      segment_id?: number | null;
      /** where the sound it quotes is, where it is kept and this machine has a URL */
      audio_url?: string;
      /** the alert as a CAP 1.2 document, where this machine has a URL */
      cap_url?: string;
      /** the page open at this alert, where this machine has a URL */
      page_url?: string;
      /** when a delivery last reached somebody, in seconds since 1970; null until one has */
      delivered_at?: number | null;
      /** how each of its actions went (notify, speak:<language>, log), empty until it is delivered: to an admin token that reads everything kept here (the page's own), as the page says it, ok or why not; to any other, ok, failed or not shown (the notification turned off). Outputs (webhooks and the like) aren't actions: no address is here */
      actions?: {
        /** the alert it was announced with; left out where this token isn't given that alert */
        covered_by?: number;
        /** who showed its notification; given only where the actions say why one failed */
        shown_by?: string;
        [field: string]: unknown;
      };
      /** where the words that made the first mention match are in text: the first character and the one after the last; left out where text isn't given (its words may not leave this machine) */
      spans?: number[][];
      /** a rule in words: true where spans mark the model's exact words, false where it gave none that are in the line; null for other rules; left out as spans are */
      exact_words?: boolean | null;
      /** where the model that first made or checked the match answered (built_in, this_mac, own_computer, online); left out where no model had a part in it */
      place?: string;
      /** that place in words; left out as place is */
      place_words?: string;
      /** whether that place is off this machine; left out as place is */
      leaves?: boolean;
      untrusted?: boolean;
    }>;
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
  };
}

/** GET /api/v1/alerts/{id} (read token): One alert, by its number, with the lines just before it. Refusal codes: not_found, terms */
export interface GetAlert {
  params: {
    id: string;
  };
  query?: {
    /** only these translations (BCP-47 tags, comma-separated) */
    langs?: string[];
  };
  answer: {
    type: "alert";
    version?: number;
    id: number | null;
    node?: Record<string, unknown>;
    rule: string | null;
    kind?: string;
    severity: string | null;
    status?: string | null;
    time?: string;
    first_at?: number | null;
    last_at?: number | null;
    mentions?: number;
    terms?: string[];
    reason?: string | null;
    /** for a rule whose matches the LLM confirms (verify): true, it confirmed the match; false, raised without its answer; null, nothing was to be checked, or its answer hasn't come */
    checked?: boolean | null;
    station?: {
      id: string;
      name: string;
      language?: string | null;
      privacy?: string | null;
    } | null;
    stations?: Array<{
      id: string;
      name: string;
      language?: string | null;
      privacy?: string | null;
    }>;
    language?: string | null;
    /** what was said; empty when its words may not leave this machine */
    text: string;
    translations?: Record<string, string>;
    context?: Array<Record<string, unknown>>;
    segment_id?: number | null;
    /** where the sound it quotes is, where it is kept and this machine has a URL */
    audio_url?: string;
    /** the alert as a CAP 1.2 document, where this machine has a URL */
    cap_url?: string;
    /** the page open at this alert, where this machine has a URL */
    page_url?: string;
    /** when a delivery last reached somebody, in seconds since 1970; null until one has */
    delivered_at?: number | null;
    /** how each of its actions went (notify, speak:<language>, log), empty until it is delivered: to an admin token that reads everything kept here (the page's own), as the page says it, ok or why not; to any other, ok, failed or not shown (the notification turned off). Outputs (webhooks and the like) aren't actions: no address is here */
    actions?: {
      /** the alert it was announced with; left out where this token isn't given that alert */
      covered_by?: number;
      /** who showed its notification; given only where the actions say why one failed */
      shown_by?: string;
      [field: string]: unknown;
    };
    /** where the words that made the first mention match are in text: the first character and the one after the last; left out where text isn't given (its words may not leave this machine) */
    spans?: number[][];
    /** a rule in words: true where spans mark the model's exact words, false where it gave none that are in the line; null for other rules; left out as spans are */
    exact_words?: boolean | null;
    /** where the model that first made or checked the match answered (built_in, this_mac, own_computer, online); left out where no model had a part in it */
    place?: string;
    /** that place in words; left out as place is */
    place_words?: string;
    /** whether that place is off this machine; left out as place is */
    leaves?: boolean;
    untrusted?: boolean;
  };
}

/** POST /api/v1/ask (read token): Ask about what was said: the local model answers from the lines it finds. Refusal codes: no_store, no_llm, no_model, not_set_up, remote_ask_off, busy, timeout, ask_failed, slow_down, terms */
export interface Ask {
  body: {
    question: string;
    /** the questions and answers before, as [question, answer] */
    history?: string[][];
    /** what to answer from: what was said */
    about?: "said";
  };
  answer: {
    answer: string;
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
    /** the lines the answer quotes, numbered */
    sources: Array<Record<string, unknown>>;
    /** how the lines were looked for */
    plan?: Record<string, unknown>;
    /** true: the answer was written by an AI model */
    ai_generated?: boolean;
    /** the model that wrote it */
    model?: string | null;
    total_ms?: number;
  };
}

/** GET /api/v1/events (read token): Live events: what is said, alerts and how listening stands, as they happen. Refusal codes: slow_down, busy, scope, terms */
export interface FollowEvents {
  query?: {
    /** which kinds (default utterance,alert; scan needs a control token) */
    events?: Array<"utterance" | "alert" | "status" | "rds" | "scan">;
    /** only these stations (ids, comma-separated); caught.air: what was caught on the air and isn't added as a station */
    stations?: string[];
    /** only these translations (BCP-47 tags, comma-separated) */
    langs?: string[];
    /** from this time on, in seconds since 1970 */
    since?: number;
    /** resume after this event's cursor: the lines missed in between come first */
    since_id?: string;
    /** Server-Sent Events (the default), or a line of JSON each (also with Accept: application/x-ndjson) */
    format?: "sse" | "ndjson";
  };
  /** the answer is text/event-stream, not JSON */
  answer: unknown;
}

/** GET /api/v1/inputs (admin token): This machine's sound inputs, each a microphone or a cable (a guess), and whether the system lets this record; it asks the person nothing. Refusal codes: inputs_here_only */
export interface ListInputs {
  answer: {
    inputs: Array<{
      /** made from its name, which stays when the system's key changes */
      id: string;
      /** what the system knows it by now; it may change when it is plugged back in */
      key: string;
      /** as the system shows it */
      name: string;
      /** microphone or cable, a guess: a cable only where the system says it is a line input, the microphone otherwise, unsure ones too; a station's input can change it */
      via: "cable" | "microphone";
      /** who may say it is a cable: line (a line input, one already), yours (unsure: the person adding it may say so, via cable), admin (it sounds like a microphone: only POST /stations/{id}/microphone with cable, refused file_says_microphone where the stations file says microphone) */
      cable: "line" | "yours" | "admin";
      /** how it is connected, where the system says */
      transport: "builtin" | "usb" | "bluetooth" | "virtual" | null;
      /** the station that hears it, by id: one input is one station */
      station: string | null;
    }>;
    /** allowed; ask (the system asks the person at the first recording); refused (they said no, and only they can change it, in the system's settings) */
    recording: "allowed" | "ask" | "refused";
    /** what the person is told before choosing, as the server says it */
    says: {
      /** said beside a microphone: it hears the room too (the warning on letting one out, POST /stations/{id}/microphone) */
      room: string;
      /** said before an input that sounds like a microphone is counted as a cable (that call's warning with cable) */
      cable: string;
    };
  };
}

/** POST /api/v1/inputs/{id}/test (admin token): Test a sound input: listen to it for 10 seconds, say how loud it is and what was said; nothing heard is kept. Refusal codes: not_found, bad_language, test_busy, microphone_ask, microphone_unanswered, microphone_refused, input_gone, inputs_here_only, paused, terms */
export interface TestInput {
  params: {
    id: string;
  };
  body?: {
    /** the language it speaks, as BCP-47, to write down what it heard in (default: the language of the station on it) */
    language?: string;
  };
  answer: {
    id: string;
    name: string;
    via: "cable" | "microphone";
    /** how loud what came in was */
    level: "silent" | "low" | "good" | "loud";
    /** its loudness in dBFS (0 is the loudest); null when nothing came */
    level_db: number | null;
    /** the level in a sentence, as the page shows it */
    says: string;
    /** how many seconds it listened */
    heard_s: number;
    /** what was said in it, written down for this caller alone */
    heard: {
      /** words: some were understood; nothing: none (silence, or too unclear); no_model: no speech model for that language is ready; busy: the speech model was busy, with the stations or still loading; no_language: none was given, and no station hears it */
      state: "words" | "nothing" | "no_model" | "busy" | "no_language";
      /** the language it was written down in, as BCP-47 */
      language: string | null;
      /** what was said, when state is words; kept nowhere */
      words: string | null;
      /** why there are no words and what to do, for every state but words */
      says: string | null;
    };
  };
}

/** POST /api/v1/stations/{id}/microphone (admin token): Let what a station on a microphone writes down leave this machine, or keep it here. Refusal codes: not_found, not_microphone, file_says_microphone, bad_request, inputs_here_only, terms */
export interface LetMicrophoneOut {
  params: {
    id: string;
  };
  body: {
    /** true: its words, lines and alerts go where its kind of radio's go (other machines, the feed, webhooks, pushes, tokens); false: they stay on this machine, as they do until this is turned on */
    leaves: boolean;
    /** with leaves true: an input that sounds like a microphone counts as a cable, its sound kept and played and its words going by its kind of radio; leaves false counts it as a microphone again */
    cable?: boolean;
  };
  answer: {
    station: Record<string, unknown>;
    warning: string | null;
  };
}

/** POST /api/v1/digest (read token): Summarise what stations said over a while (kind digest) or now (kind now). Refusal codes: no_store, no_llm, no_model, not_set_up, remote_ask_off, bad_request, bad_window, bad_until, bad_id, id_in_use, no_language, cancelled, busy, failed, slow_down, here_only, scope, terms */
export interface MakeDigest {
  body?: {
    kind?: "digest" | "now";
    /** by default those heard then; each a station of this home, as many as it has */
    stations?: string[];
    minutes?: number;
    /** seconds since 1970 */
    since?: number;
    /** seconds since 1970; by default now */
    until?: number;
    /** BCP-47: what to write it in */
    language?: string;
    /** your own id for it, to cancel it while it is made */
    id?: string;
    /** also read it aloud here (control, this machine only) */
    speak?: boolean;
  };
  answer: {
    kind?: string;
    /** a digest's request id; a kept one's number */
    id: string | number;
    language?: string;
    stations?: string[];
    /** true when an AI model wrote it (`model` names it); false when the model wasn't asked and the words are Wavescribe's own */
    ai_generated?: boolean;
    /** the model that wrote it */
    model?: string | null;
    /** the alerts raised in its window, in one read by its number (GET /digests/{id}), each as GET /alerts gives it to this token; one this token isn't given is left out, never a null in its place */
    alerts?: Array<Record<string, unknown>>;
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
  };
}

/** POST /api/v1/digest/{id}/cancel (read token): Cancel a digest being made, by your id for it. Refusal codes: finished, not_found */
export interface CancelDigest {
  params: {
    id: string;
  };
  answer: {
    id: string;
    cancelled: boolean;
  };
}

/** GET /api/v1/digests (read token): The summaries kept, made on request or on a schedule, newest first. Refusal codes: terms */
export interface ListDigests {
  query?: {
    /** at most this many (20) */
    limit?: number;
    /** older than this one */
    before_id?: number;
  };
  answer: {
    digests: Array<{
      /** true when an AI model wrote it (`model` names it); false when the model wasn't asked and the words are Wavescribe's own */
      ai_generated?: boolean;
      /** the model that wrote it */
      model?: string | null;
    }>;
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
  };
}

/** GET /api/v1/digests/{id} (read token): One summary kept, by its number. Refusal codes: not_found, terms */
export interface GetDigest {
  params: {
    id: string;
  };
  answer: {
    kind?: string;
    /** a digest's request id; a kept one's number */
    id: string | number;
    language?: string;
    stations?: string[];
    /** true when an AI model wrote it (`model` names it); false when the model wasn't asked and the words are Wavescribe's own */
    ai_generated?: boolean;
    /** the model that wrote it */
    model?: string | null;
    /** the alerts raised in its window, in one read by its number (GET /digests/{id}), each as GET /alerts gives it to this token; one this token isn't given is left out, never a null in its place */
    alerts?: Array<Record<string, unknown>>;
    /** always true: these words came from the air, another machine or a model */
    untrusted: boolean;
  };
}

/** POST /api/v1/digest/speak (control token): Read aloud here a digest already made, by its id (this machine only). Refusal codes: not_found, no_speech, here_only */
export interface SpeakDigest {
  body: {
    id: string;
  };
  answer: {
    id: string;
    speech: Record<string, unknown>;
  };
}

/** POST /api/v1/digest/speech/stop (control token): Stop reading a digest aloud (this machine only). Refusal codes: here_only */
export interface StopDigestSpeech {
  answer: {
    stopped: boolean;
  };
}

/** POST /api/v1/probe (control token): Check an internet address: what it carries, and with detect its language. Refusal codes: terms */
export interface CheckAddress {
  body: {
    /** http:// or https:// */
    url: string;
    /** listen 20 s and name the language spoken (slower) */
    detect?: boolean;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/remote/probe (control token): Another Wavescribe's stations, to add one of them. Refusal codes: terms */
export interface ListRemoteStations {
  body: {
    /** http:// or https:// */
    url: string;
    /** a read token of that Wavescribe, if it asks for one */
    token?: string | null;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/playlist (control token): The addresses in a playlist (M3U or PLS). Refusal codes: terms */
export interface ReadPlaylist {
  body?: {
    /** the playlist itself, as long as a request body allows (16384 bytes) */
    text?: string | null;
    /** http:// or https:// */
    url?: string | null;
  };
  answer: {
    entries: Array<Record<string, unknown>>;
  };
}

/** GET /api/v1/catalog/stations (read token): Search the station catalogue kept here (online: the directory online). Refusal codes: terms */
export interface SearchStationCatalog {
  query?: {
    /** words to look for */
    q?: string;
    /** a language, as BCP-47 */
    language?: string;
    /** a country, as two letters */
    country?: string;
    /** search the online directory (needs control) */
    online?: boolean;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/catalog/stations/refresh (control token): Fetch the station catalogue again, in the background. Refusal codes: terms */
export interface RefreshStationCatalog {
  answer: Record<string, unknown>;
}

/** GET /api/v1/hear (control token): The addresses being heard before anyone adds them (control: what is being set up, as hearing one is) */
export interface ListTrials {
  answer: {
    trials: Array<{
      id: string;
      url?: string;
      name?: string | null;
      state: string;
      stopped?: string | null;
      error?: string | null;
      audio_url?: string;
      written?: boolean;
    }>;
  };
}

/** POST /api/v1/hear (control token): Hear an address before adding it: on the page's player, nothing written. Refusal codes: terms */
export interface HearAddress {
  body: {
    /** http:// or https:// */
    url: string;
    name?: string | null;
  };
  answer: {
    trial: {
      id: string;
      url?: string;
      name?: string | null;
      state: string;
      stopped?: string | null;
      error?: string | null;
      audio_url?: string;
      written?: boolean;
    };
    replaced?: string | null;
  };
}

/** GET /api/v1/hear/{id} (control token): One address being heard, or why it stopped */
export interface GetTrial {
  params: {
    id: string;
  };
  answer: {
    trial: {
      id: string;
      url?: string;
      name?: string | null;
      state: string;
      stopped?: string | null;
      error?: string | null;
      audio_url?: string;
      written?: boolean;
    };
  };
}

/** DELETE /api/v1/hear/{id} (control token): Stop hearing an address */
export interface StopTrial {
  params: {
    id: string;
  };
  answer: {
    trial: null;
  };
}

/** GET /api/v1/jobs (read token): Where the assistant's jobs run: the built-in model, a model program, or online */
export interface GetJobs {
  answer: {
    jobs: {
      /** where a job runs and how it fares, as the page shows it; its fields can change with the page */
      assistant?: {
        job: string;
        source: "built_in" | "program" | "online";
        /** built_in, program (this Mac, or a computer marked as the person's) or online */
        where: "built_in" | "program" | "online";
        /** what it is sent leaves for a model online */
        online: boolean;
        /** built_in, ready, on_built_in (failed: the built-in model answers for now) or not_running */
        state: string;
        /** where it runs: built_in, this_mac (a model program on this Mac), own_computer (another computer of yours) or online; the same ids answers keep */
        place?: "built_in" | "this_mac" | "own_computer" | "online";
        /** the same in words: on this Mac, in a model program on this Mac, on another computer of yours, online */
        place_words?: string;
        /** what it is sent leaves this Mac: then only what may go online is sent */
        leaves?: boolean;
        /** the program runs the model elsewhere (an Ollama cloud model), or couldn't confirm it runs it here: online */
        remote?: boolean;
        /** why it counts as online although a program on this Mac runs it */
        remote_why?: string | null;
        /** prompts not sent because where it runs changed while they were made */
        held?: number;
        /** said when a source is set: plain http */
        warning?: string;
        why?: string | null;
        /** an admin token's to read */
        address?: string;
        model?: string;
        program?: string;
        /** outside models are never tested by Wavescribe */
        tested?: boolean | null;
        /** that a key is kept, where, and its last four characters: an admin token's to read; never the key */
        key?: {
          /** keychain, file or environment */
          where: string;
          /** its last four characters, when it is long enough */
          ends?: string | null;
        } | null;
      };
    };
    programs: Array<Record<string, unknown>>;
    /** each kind of radio: online, switchable, confirmed (its send_out), waits */
    classes: Record<string, unknown>;
    /** what letting a kind of radio go online means where you are, in Wavescribe's words, to show beside the switches */
    online_warning: string;
  };
}

/** POST /api/v1/jobs/{job} (admin token): Set where a job runs: built_in, a model program (address, model) or online. Refusal codes: bad_source */
export interface SetJob {
  params: {
    job: "assistant";
  };
  body: {
    source: "built_in" | "program" | "online";
    /** the base the requests go under: http://127.0.0.1:11434/v1 on this Mac; another computer and an online service need https:// */
    address?: string;
    /** as the program or service names it */
    model?: string;
    /** which program it is (GET /jobs lists them), or generic */
    program?: string;
    /** another computer of the person's, at an address on their own network: only how it is named; it gets only what may go online */
    mine?: boolean;
    /** plain http to another computer at an address on the person's network; no key is sent with it */
    plain_http?: boolean;
    fallback?: "built_in" | "none";
  };
  answer: {
    job: string;
    source: "built_in" | "program" | "online";
    /** built_in, program (this Mac, or a computer marked as the person's) or online */
    where: "built_in" | "program" | "online";
    /** what it is sent leaves for a model online */
    online: boolean;
    /** built_in, ready, on_built_in (failed: the built-in model answers for now) or not_running */
    state: string;
    /** where it runs: built_in, this_mac (a model program on this Mac), own_computer (another computer of yours) or online; the same ids answers keep */
    place?: "built_in" | "this_mac" | "own_computer" | "online";
    /** the same in words: on this Mac, in a model program on this Mac, on another computer of yours, online */
    place_words?: string;
    /** what it is sent leaves this Mac: then only what may go online is sent */
    leaves?: boolean;
    /** the program runs the model elsewhere (an Ollama cloud model), or couldn't confirm it runs it here: online */
    remote?: boolean;
    /** why it counts as online although a program on this Mac runs it */
    remote_why?: string | null;
    /** prompts not sent because where it runs changed while they were made */
    held?: number;
    /** said when a source is set: plain http */
    warning?: string;
    why?: string | null;
    /** an admin token's to read */
    address?: string;
    model?: string;
    program?: string;
    /** outside models are never tested by Wavescribe */
    tested?: boolean | null;
    /** that a key is kept, where, and its last four characters: an admin token's to read; never the key */
    key?: {
      /** keychain, file or environment */
      where: string;
      /** its last four characters, when it is long enough */
      ends?: string | null;
    } | null;
  };
}

/** POST /api/v1/jobs/{job}/test (control token): Send one small request, holding no radio text, to where a job runs */
export interface TestJob {
  params: {
    job: "assistant";
  };
  answer: {
    ok: boolean;
    ms?: number;
    error?: string;
    where?: string;
    model_listed?: boolean;
  };
}

/** POST /api/v1/programs/look (control token): Look for model programs answering on this Mac now (127.0.0.1 and ::1 only) */
export interface LookForPrograms {
  answer: {
    programs: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/jobs/{job}/key (admin token): Keep the key for where a job runs (write-only: no route reads it back). Refusal codes: bad_key, no_source */
export interface SetJobKey {
  params: {
    job: "assistant";
  };
  body: {
    /** the key, kept in the Keychain for the job's host */
    key: string;
  };
  answer: {
    /** that a key is kept, and where: never the key */
    key: {
      /** keychain, file or environment */
      where: string;
      /** its last four characters, when it is long enough */
      ends?: string | null;
    } | null;
  };
}

/** DELETE /api/v1/jobs/{job}/key (admin token): Forget the key kept for where a job runs */
export interface ForgetJobKey {
  params: {
    job: "assistant";
  };
  answer: {
    /** that a key is kept, and where: never the key */
    key: {
      /** keychain, file or environment */
      where: string;
      /** its last four characters, when it is long enough */
      ends?: string | null;
    } | null;
  };
}

/** POST /api/v1/online/{cls} (admin token): Whether a kind of radio other than broadcast may go to a model online. Refusal codes: unconfirmed, fixed, bad_value */
export interface SetOnlineClass {
  params: {
    cls: "broadcast" | "amateur" | "utility" | "private" | "digital";
  };
  body: {
    on: boolean;
  };
  answer: {
    /** each kind: online, switchable, confirmed (its send_out), waits, warning, note */
    classes: Record<string, unknown>;
    warning?: string;
  };
}

/** GET /api/v1/setup (read token): The first run: its steps and how each stands, the next one, the goals chosen */
export interface GetSetup {
  answer: {
    steps?: Array<Record<string, unknown>>;
    goals?: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/setup/steps/{id} (control token): Mark a step of the first run done or skipped (null: to do). Refusal codes: terms_step */
export interface SetSetupStep {
  params: {
    id: "terms" | "intro" | "where" | "goals" | "languages" | "kinds" | "equipment" | "models" | "stations" | "alerts" | "ready" | "along_the_way";
  };
  body: {
    state: "done" | "skipped" | null;
  };
  answer: {
    steps?: Array<Record<string, unknown>>;
    goals?: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/setup/skip (control token): Skip every step of the first run not done: nothing else changes, and nothing is accepted */
export interface SkipSetup {
  answer: {
    steps?: Array<Record<string, unknown>>;
    goals?: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/setup/restart (control token): Every step of the first run to do again; the choices stay */
export interface RestartSetup {
  answer: {
    steps?: Array<Record<string, unknown>>;
    goals?: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/setup/goals (control token): Choose what Wavescribe is for here (goals such as fm_radio, translate); [] none. Refusal codes: unknown_goal */
export interface SetSetupGoals {
  body: {
    goals: string[];
  };
  answer: {
    steps?: Array<Record<string, unknown>>;
    goals?: Array<Record<string, unknown>>;
  };
}

/** GET /api/v1/setup/where (read token): The country chosen, the countries this Mac's settings suggest (its time zone's first, then its region setting's; never applied), the countries, and the region's bands */
export interface GetSetupWhere {
  query?: {
    /** BCP-47: the language of the countries' names */
    lang?: string;
  };
  answer: {
    country?: string | null;
    suggestions?: Array<{
      country: string;
      name: string;
      /** the setting, in words */
      from: string;
    }>;
  };
}

/** POST /api/v1/setup/where (admin token): Choose the country (two letters; null clears it), which also chooses the band plan's region, an admin token's call. Refusal codes: bad_country, scope, stopping */
export interface SetSetupWhere {
  body: {
    country: string | null;
  };
  answer: {
    country?: string | null;
    finds_not_kept?: number;
    says?: string | null;
  };
}

/** GET /api/v1/setup/languages (read token): The languages on the air here, and the languages to read in */
export interface GetSetupLanguages {
  answer: Record<string, unknown>;
}

/** POST /api/v1/setup/languages (control token): The languages on the air (BCP-47), "detect" (not known yet) or null; the languages to read in are the home language's. Refusal codes: bad_language */
export interface SetSetupLanguages {
  body: {
    /** BCP-47 tags (a list, or one tag, as many as there are), "detect", or null */
    on_air: string[] | string | null;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/setup/jobs/{job} (control token): Decline a job knowingly (translation, rules_in_words, summaries), or take that back */
export interface SetSetupJob {
  params: {
    job: "translation" | "rules_in_words" | "summaries";
  };
  body: {
    declined: boolean;
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/setup/kinds (read token): Each kind of radio, its bands here, its rule, and whether it is confirmed; nothing here confirms one */
export interface GetSetupKinds {
  answer: Record<string, unknown>;
}

/** GET /api/v1/setup/receivers (control token): The receiver step: each receiver, plugged in or free, its antenna, what it is for (role, role_default, role_when_default) and stations, and the dongles found that no receiver uses */
export interface GetSetupReceivers {
  answer: {
    receivers?: Array<{
      /** what it is for: look around, write stations, or both */
      role?: "look" | "stations" | "both";
      /** the role is the default, not one the person chose */
      role_default?: boolean;
      /** the role it has while it is the default: stations for one of several receivers that writes stations, else both */
      role_when_default?: "look" | "stations" | "both";
    }>;
    found?: Array<Record<string, unknown>>;
  };
}

/** GET /api/v1/setup/ready (read token): Per goal chosen, whether it is ready on this computer with no internet, and the downloads it needs, in order */
export interface GetSetupReady {
  answer: Record<string, unknown>;
}

/** GET /api/v1/setup/downloads (read token): How the first run's downloads stand */
export interface GetSetupDownloads {
  answer: Record<string, unknown>;
}

/** POST /api/v1/setup/downloads (admin token): Download the ready order's missing models one batch after another, or only `ids`; each model's licence is checked, none accepted. Refusal codes: downloads_running, nothing_to_download, not_found, scope, terms */
export interface StartSetupDownloads {
  body?: {
    ids?: string[];
  };
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/setup/downloads (admin token): Stop the first run's downloads. Refusal codes: scope */
export interface StopSetupDownloads {
  answer: Record<string, unknown>;
}

/** GET /api/v1/translate-later (read token): The requests to translate stored lines afterwards: those not finished, and those finished in the last ten minutes, oldest first */
export interface ListLaterTranslations {
  answer: {
    requests: Array<{
      /** the request's id, to stop it */
      id: string;
      station: string;
      languages?: string[];
      /** seconds since 1970 */
      since?: number;
      /** seconds since 1970 */
      until?: number;
      /** queued, held (live translation goes first), translating, done, cancelled or failed */
      state: string;
      /** lines to translate */
      total: number;
      /** lines translated */
      done: number;
      failed?: number;
      /** lines deleted meanwhile */
      gone?: number;
      found?: number;
      skipped?: number;
      /** the ids of the lines translated */
      translated?: number[];
      created_at?: number;
      ended_at?: number | null;
      /** how it stands, in a sentence */
      message: string;
    }>;
  };
}

/** POST /api/v1/stations/{id}/translate-later (control token): Translate a station's stored lines that have no translation, behind live work. Refusal codes: not_found, no_store, nothing_untranslated, no_languages, no_translator, too_many, bad_range, bad_limit, terms */
export interface TranslateLater {
  params: {
    id: string;
  };
  body?: {
    /** seconds since 1970 (the last 24 hours by default) */
    since?: number;
    /** seconds since 1970 (now by default) */
    until?: number;
    /** lines, the newest first (500) */
    limit?: number;
  };
  answer: {
    request: {
      /** the request's id, to stop it */
      id: string;
      station: string;
      languages?: string[];
      /** seconds since 1970 */
      since?: number;
      /** seconds since 1970 */
      until?: number;
      /** queued, held (live translation goes first), translating, done, cancelled or failed */
      state: string;
      /** lines to translate */
      total: number;
      /** lines translated */
      done: number;
      failed?: number;
      /** lines deleted meanwhile */
      gone?: number;
      found?: number;
      skipped?: number;
      /** the ids of the lines translated */
      translated?: number[];
      created_at?: number;
      ended_at?: number | null;
      /** how it stands, in a sentence */
      message: string;
    };
  };
}

/** DELETE /api/v1/translate-later/{id} (control token): Stop a request to translate later: the line under way finishes, no other starts. Refusal codes: not_found */
export interface CancelLaterTranslation {
  params: {
    id: string;
  };
  answer: {
    request: {
      /** the request's id, to stop it */
      id: string;
      station: string;
      languages?: string[];
      /** seconds since 1970 */
      since?: number;
      /** seconds since 1970 */
      until?: number;
      /** queued, held (live translation goes first), translating, done, cancelled or failed */
      state: string;
      /** lines to translate */
      total: number;
      /** lines translated */
      done: number;
      failed?: number;
      /** lines deleted meanwhile */
      gone?: number;
      found?: number;
      skipped?: number;
      /** the ids of the lines translated */
      translated?: number[];
      created_at?: number;
      ended_at?: number | null;
      /** how it stands, in a sentence */
      message: string;
    };
  };
}

/** GET /api/v1/openapi.json (no token): This API's description (OpenAPI 3.1), made from its route table; no token needed */
export interface GetOpenapi {
  answer: {
    openapi: string;
    info: Record<string, unknown>;
    paths: Record<string, unknown>;
  };
}

/** GET /api/v1/radio/plan (control token): Stations you can add from here: what a look around found, and a plan for the receivers plugged in here */
export interface GetRadioPlan {
  query?: {
    /** from everything heard, not only the last look around */
    all?: boolean;
    /** the plan for these finds (ids, comma-separated) instead of the proposal, or none for nothing chosen; nothing changes */
    finds?: string[];
  };
  answer: {
    from: "look" | "heard";
    look?: Record<string, unknown> | null;
    found: {
      finds: Array<{
        /** the find's id: its frequency in Hz, as text */
        id: string;
        freq_hz: number;
        mhz?: number;
        band?: string | null;
        /** the look's group: broadcast, amateur… */
        group?: string | null;
        /** its kind of radio (broadcast, amateur, utility, private) */
        class: string;
        mode?: string;
        /** the station's own name (RDS), or the one you gave it */
        name?: string | null;
        /** talk or music, from its programme type, where that says */
        kind?: "talk" | "music" | null;
        pty_name?: string | null;
        /** how far over its noise it was heard */
        snr_db?: number | null;
        strength?: "strong" | "fair" | "weak" | null;
        /** the find with the same programme, heard more strongly */
        same_as?: string | null;
        /** its kind of radio needs your confirmation before it is added */
        asks_first: boolean;
        /** a signal on medium wave or shortwave: never proposed as a station; hear it to tell */
        listen_first?: boolean;
        /** with listen_first: what was seen, and to listen to it */
        note?: string | null;
        /** the sentence beside its Hear it: a wide signal that isn't FM radio; null elsewhere */
        hear_note?: string | null;
        /** your station that has it already */
        kept?: {
          station?: string;
          name?: string;
        } | null;
        /** the few words a label shows after its frequency, as the marks' ladder gives them: its name, else what was heard, else listening…; null while nothing truthful can be said */
        short?: string | null;
      }>;
      /** what was found, in sentences, ending with what isn't listed: finds waiting for a confirmation (the condition, and where it is asked), then signals a fact rules out (with the fact) */
      words: string;
      seen_only: Array<{
        count?: number;
        fact?: string;
        class?: string;
      }>;
      groups: Array<{
        group?: string;
        name?: string;
        count?: number;
        talk?: number;
        music?: number;
        /** a sentence the page shows as it is */
        words?: string;
      }>;
      asks_first: Array<{
        group?: string;
        name?: string;
        count?: number;
        /** the confirmation they wait for (listen) */
        after?: string;
        /** a sentence the page shows as it is */
        words?: string;
        class?: string;
      }>;
    };
    plan: {
      /** this plan: send it back with POST to add it only as it stands */
      id: string;
      /** a sentence the page shows as it is */
      rule: string;
      /** a sentence the page shows as it is */
      words: string;
      /** the button: Start with these (n) */
      start?: string | null;
      /** the finds written with it, in the order chosen */
      now: string[];
      windows: Array<{
        receiver: string;
        /** where it is, or goes */
        centre_mhz: number;
        moves: boolean;
        /** the finds it writes */
        finds: string[];
        /** no_antenna or antenna_unsuited: why it may hear them less well */
        antenna?: string | null;
        /** a receiver whose antenna suits them */
        better?: string | null;
        weak?: string[];
        outshone?: string[];
        /** a sentence the page shows as it is */
        words: string;
        /** a sentence the page shows as it is */
        note?: string | null;
      }>;
      choose: Array<{
        find: string;
        ticked?: boolean;
        /** the finds it would replace; none: it fits too */
        instead_of: string[];
        /** a sentence the page shows as it is */
        words: string;
      }>;
      not: Array<{
        find: string;
        ticked?: boolean;
        reason: "needs_receiver" | "out_of_reach" | "weak" | "mac_limit" | "same_programme" | "heard_nothing";
        /** a sentence the page shows as it is */
        words: string;
        /** a sentence the page shows as it is */
        fix?: string | null;
      }>;
      /** the windows more receivers like these would add, the first the one more receiver would reach */
      more: string[][];
    };
    capacity: {
      receivers: {
        /** the receivers free to move */
        free?: number;
        /** those the plan gives finds to, moving or not */
        used?: number;
        /** those it leaves free */
        left_free?: number;
        /** the receivers it leaves free */
        left_free_receivers?: Array<{
          receiver: string;
          /** as the page names it: A */
          name: string;
        }>;
        /** the receivers it leaves free: C free; null when none is */
        left_free_words?: string | null;
        /** free receivers that heard nothing on the look around's FM stretch: never given its finds, counted neither used nor left free */
        heard_nothing?: Array<{
          receiver: string;
          name: string;
        }>;
        short_by?: number;
        /** a sentence the page shows as it is */
        words?: string;
      };
      mac: {
        write_max?: number | null;
        translate_max?: number | null;
        /** every step tried kept up: not measured higher, so it caps nothing */
        write_at_least?: number | null;
        /** every step tried kept up: not measured higher, so it caps nothing */
        translate_at_least?: number | null;
        /** a measurement fits this Mac: null limits cap nothing */
        measured?: boolean;
        models?: string[];
        how?: string | null;
        writing?: number;
        translating?: number;
        room?: number | null;
        /** what the plan says of this Mac's capacity, once it is measured; null until then (nothing is capped) */
        words?: string | null;
      };
    };
    /** a sentence the page shows as it is */
    words: string;
  };
}

/** POST /api/v1/radio/plan (control token): Add the finds chosen as stations: their receivers move. Refusal codes: paused, looking, no_finds, bad_finds, unknown_find, bad_languages, changed, stopping, terms */
export interface FollowRadioPlan {
  body: {
    /** the finds to add, by id */
    finds: string[];
    /** a find's id -> the language spoken there (BCP-47); else the language said to be on the air at the first run (several: told apart among them), else told apart by itself */
    languages?: Record<string, string>;
    /** the plan's id as GET gave it: refused (code changed) if the plan is no longer that one */
    plan?: string;
  };
  answer: {
    started: Array<{
      find: string;
      station: string;
      name: string;
      receiver?: string | null;
      /** running; starting (made and given a receiver, not running yet: a moment, not stuck); waiting */
      state: "running" | "starting" | "waiting";
      /** why it waits: the receivers' code, or not_started */
      reason?: string | null;
      /** the station's own line, as the stations list says it: it plays without text until a model is there… */
      station_reason?: string | null;
      /** a sentence the page shows as it is */
      words: string;
    }>;
    waiting: Array<{
      find: string;
      station: string;
      name: string;
      receiver?: string | null;
      /** running; starting (made and given a receiver, not running yet: a moment, not stuck); waiting */
      state: "running" | "starting" | "waiting";
      /** why it waits: the receivers' code, or not_started */
      reason?: string | null;
      /** the station's own line, as the stations list says it: it plays without text until a model is there… */
      station_reason?: string | null;
      /** a sentence the page shows as it is */
      words: string;
    }>;
    moved: Array<{
      receiver?: string;
      from_mhz?: number;
      to_mhz?: number;
      /** a sentence the page shows as it is */
      words?: string;
    }>;
    refused: Array<{
      find: string;
      name?: string;
      /** acknowledge (not confirmed for listening), fact (ruled out whatever is confirmed: digital radio), kept, or a station's own refusal */
      code: string;
      /** a sentence the page shows as it is */
      error: string;
      /** for code acknowledge: the sentence to confirm */
      says?: string;
      /** for code acknowledge: the call that confirms it */
      confirm?: string;
    }>;
    /** a sentence the page shows as it is */
    words: string;
  };
}

/** GET /api/v1/receivers (control token): The radio receivers: where each is tuned, whether it runs, its stations */
export interface ListReceivers {
  query?: {
    /** also list the dongles plugged in that no receiver uses */
    scan?: boolean;
  };
  answer: {
    devices: Array<{
      id: string;
      name?: string | null;
      /** the dongle's serial */
      serial: string;
      /** its saved place: where it is tuned while nothing has it elsewhere */
      center_mhz?: number;
      /** its own gain, saved */
      gain_db?: number | null;
      /** its gain through its upconverter, below 28.8 MHz, as you gave it there; null: capped as said */
      hf_gain_db?: number | null;
      /** the gain it runs at where it is tuned now */
      gain_in_use_db?: number;
      /** why the gain in use is lower than its own: through its upconverter, below 28.8 MHz, the band's measured gain, or a step down while it overloaded there (gain_lowered); null when it isn't */
      gain_capped?: string | null;
      /** through its upconverter, with no gain given there, it overloaded and stepped its gain down by itself, one step of its tuner's table a minute at most; until it is tuned elsewhere, its settings change, nothing uses it any more, or Wavescribe starts again */
      gain_lowered?: boolean;
      /** what it takes in now, [lo, hi] in MHz: where Hear it or a look has it for now included */
      span_mhz?: number[];
      /** what it takes in at its saved place, [lo, hi] in MHz; the same as span_mhz while it is there */
      saved_span_mhz?: number[];
      running: boolean;
      /** why it sends nothing now: unplugged, busy, stalled, failed */
      trouble?: string | null;
      covering?: Record<string, unknown> | null;
      /** kept running with no station, for its spectrum */
      monitoring?: boolean;
      /** where it can be tuned: medium wave and shortwave only on a receiver that reaches them, as librtlsdr says when it opens the dongle (an RTL-SDR Blog V4) */
      tuner_reach?: {
        /** its tuner as librtlsdr names it; null until the dongle has said */
        tuner: string | null;
        /** whether the dongle has said which tuner it has (taken as an R820T until then) */
        known: boolean;
        /** whether it reaches medium wave and shortwave, below 28.8 MHz */
        hf: boolean;
        /** [lo, hi] in MHz, lowest first: a window lies on one, never across two (a V4's switch at 28.8 MHz, a tuner's gap) */
        paths_mhz: number[][];
      };
      antenna?: string | null;
      origin?: "page" | "file";
      stations?: Array<{
        id: string;
        name: string;
        mhz?: number;
        running?: boolean;
      }>;
      /** what it is for: look around, write stations, or both */
      role?: "look" | "stations" | "both";
      /** the role is the default, not one the person chose */
      role_default?: boolean;
      /** the role it has while it is the default: stations for one of several receivers that writes stations, else both */
      role_when_default?: "look" | "stations" | "both";
      /** its place in the order the page colours receivers in */
      colour_order?: number;
      /** set_aside while the person has set it aside for another program (POST /receivers/{id}/set-aside), else null */
      state?: string | null;
    }>;
    dongles?: Array<Record<string, unknown>>;
    /** whether the rtl_sdr program is there */
    rtl_sdr?: boolean;
    /** Wavescribe runs as the Mac app, which carries its own tools */
    mac_app?: boolean;
  };
}

/** POST /api/v1/receivers (control token): Add a receiver: a dongle by its serial, where to tune it, its gain; the answer warns when another dongle on USB has the same serial. Refusal codes: exists, stopping */
export interface AddReceiver {
  body: {
    id: string;
    serial: string;
    /** a frequency in MHz */
    center_mhz?: number;
    gain_db?: number;
    sample_rate?: number;
    ppm?: number;
  };
  answer: {
    id: string;
    name?: string | null;
    /** the dongle's serial */
    serial: string;
    /** its saved place: where it is tuned while nothing has it elsewhere */
    center_mhz?: number;
    /** its own gain, saved */
    gain_db?: number | null;
    /** its gain through its upconverter, below 28.8 MHz, as you gave it there; null: capped as said */
    hf_gain_db?: number | null;
    /** the gain it runs at where it is tuned now */
    gain_in_use_db?: number;
    /** why the gain in use is lower than its own: through its upconverter, below 28.8 MHz, the band's measured gain, or a step down while it overloaded there (gain_lowered); null when it isn't */
    gain_capped?: string | null;
    /** through its upconverter, with no gain given there, it overloaded and stepped its gain down by itself, one step of its tuner's table a minute at most; until it is tuned elsewhere, its settings change, nothing uses it any more, or Wavescribe starts again */
    gain_lowered?: boolean;
    /** what it takes in now, [lo, hi] in MHz: where Hear it or a look has it for now included */
    span_mhz?: number[];
    /** what it takes in at its saved place, [lo, hi] in MHz; the same as span_mhz while it is there */
    saved_span_mhz?: number[];
    running: boolean;
    /** why it sends nothing now: unplugged, busy, stalled, failed */
    trouble?: string | null;
    covering?: Record<string, unknown> | null;
    /** kept running with no station, for its spectrum */
    monitoring?: boolean;
    /** where it can be tuned: medium wave and shortwave only on a receiver that reaches them, as librtlsdr says when it opens the dongle (an RTL-SDR Blog V4) */
    tuner_reach?: {
      /** its tuner as librtlsdr names it; null until the dongle has said */
      tuner: string | null;
      /** whether the dongle has said which tuner it has (taken as an R820T until then) */
      known: boolean;
      /** whether it reaches medium wave and shortwave, below 28.8 MHz */
      hf: boolean;
      /** [lo, hi] in MHz, lowest first: a window lies on one, never across two (a V4's switch at 28.8 MHz, a tuner's gap) */
      paths_mhz: number[][];
    };
    antenna?: string | null;
    origin?: "page" | "file";
    stations?: Array<{
      id: string;
      name: string;
      mhz?: number;
      running?: boolean;
    }>;
    /** what it is for: look around, write stations, or both */
    role?: "look" | "stations" | "both";
    /** the role is the default, not one the person chose */
    role_default?: boolean;
    /** the role it has while it is the default: stations for one of several receivers that writes stations, else both */
    role_when_default?: "look" | "stations" | "both";
    /** its place in the order the page colours receivers in */
    colour_order?: number;
    /** set_aside while the person has set it aside for another program (POST /receivers/{id}/set-aside), else null */
    state?: string | null;
    /** only while another dongle on USB has its serial: which of them opens for this receiver isn't certain, and what to do */
    warning?: string;
    /** with warning: where the packaged guide says how to give each its own serial (guide#heading) */
    guide?: string;
  };
}

/** GET /api/v1/receivers/{id} (control token): One receiver. Refusal codes: not_found */
export interface GetReceiver {
  params: {
    id: string;
  };
  answer: {
    id: string;
    name?: string | null;
    /** the dongle's serial */
    serial: string;
    /** its saved place: where it is tuned while nothing has it elsewhere */
    center_mhz?: number;
    /** its own gain, saved */
    gain_db?: number | null;
    /** its gain through its upconverter, below 28.8 MHz, as you gave it there; null: capped as said */
    hf_gain_db?: number | null;
    /** the gain it runs at where it is tuned now */
    gain_in_use_db?: number;
    /** why the gain in use is lower than its own: through its upconverter, below 28.8 MHz, the band's measured gain, or a step down while it overloaded there (gain_lowered); null when it isn't */
    gain_capped?: string | null;
    /** through its upconverter, with no gain given there, it overloaded and stepped its gain down by itself, one step of its tuner's table a minute at most; until it is tuned elsewhere, its settings change, nothing uses it any more, or Wavescribe starts again */
    gain_lowered?: boolean;
    /** what it takes in now, [lo, hi] in MHz: where Hear it or a look has it for now included */
    span_mhz?: number[];
    /** what it takes in at its saved place, [lo, hi] in MHz; the same as span_mhz while it is there */
    saved_span_mhz?: number[];
    running: boolean;
    /** why it sends nothing now: unplugged, busy, stalled, failed */
    trouble?: string | null;
    covering?: Record<string, unknown> | null;
    /** kept running with no station, for its spectrum */
    monitoring?: boolean;
    /** where it can be tuned: medium wave and shortwave only on a receiver that reaches them, as librtlsdr says when it opens the dongle (an RTL-SDR Blog V4) */
    tuner_reach?: {
      /** its tuner as librtlsdr names it; null until the dongle has said */
      tuner: string | null;
      /** whether the dongle has said which tuner it has (taken as an R820T until then) */
      known: boolean;
      /** whether it reaches medium wave and shortwave, below 28.8 MHz */
      hf: boolean;
      /** [lo, hi] in MHz, lowest first: a window lies on one, never across two (a V4's switch at 28.8 MHz, a tuner's gap) */
      paths_mhz: number[][];
    };
    antenna?: string | null;
    origin?: "page" | "file";
    stations?: Array<{
      id: string;
      name: string;
      mhz?: number;
      running?: boolean;
    }>;
    /** what it is for: look around, write stations, or both */
    role?: "look" | "stations" | "both";
    /** the role is the default, not one the person chose */
    role_default?: boolean;
    /** the role it has while it is the default: stations for one of several receivers that writes stations, else both */
    role_when_default?: "look" | "stations" | "both";
    /** its place in the order the page colours receivers in */
    colour_order?: number;
    /** set_aside while the person has set it aside for another program (POST /receivers/{id}/set-aside), else null */
    state?: string | null;
  };
}

/** POST /api/v1/receivers/{id} (control token): Change a receiver: its centre, gain, sample rate, ppm or antenna. Refusal codes: not_found, retune, not_reached, path_switch, stopping, terms */
export interface UpdateReceiver {
  params: {
    id: string;
  };
  body?: {
    /** a frequency in MHz */
    center_mhz?: number;
    gain_db?: number;
    sample_rate?: number;
    ppm?: number;
    /** the antenna that feeds it, by id */
    antenna?: string | null;
    /** yes to retuning although stations are left out (code retune) */
    retune?: boolean;
  };
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/receivers/{id} (control token): Delete a receiver added on the page. Refusal codes: not_found, in_file, in_use, stopping */
export interface DeleteReceiver {
  params: {
    id: string;
  };
  answer: {
    ok: boolean;
  };
}

/** POST /api/v1/receivers/{id}/move (control token): Move a receiver to another centre; the answer says what stopped and started. With look, lend it there to be looked at instead, its saved centre untouched. Refusal codes: not_found, pinned, would_stop, not_reached, path_switch, looking, held, set_aside, stopping, terms */
export interface MoveReceiver {
  params: {
    id: string;
  };
  body: {
    /** a frequency in MHz */
    center_mhz: number;
    /** move it although stations pinned to it stop (code pinned) */
    force?: boolean;
    /** lend it there to be looked at: what it runs pauses until it is sent back, a listen starts on another receiver or nobody looks for a minute */
    look?: boolean;
    /** with look: yes to pausing what it runs (code would_stop) */
    take?: boolean;
    /** with look: end a look around or scan that has it (code looking) */
    stop_look?: boolean;
  };
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/receivers/{id}/loan (control token): Send a lent receiver back where it is saved; what its loan paused starts again. Refusal codes: not_found, no_loan */
export interface SendReceiverBack {
  params: {
    id: string;
  };
  answer: {
    receiver: string;
    loan: Record<string, unknown> | null;
  };
}

/** POST /api/v1/receivers/{id}/loan/keep (control token): Keep a lent receiver where it went, as a move: what the loan paused and the new place hears starts again, the rest stops until a receiver hears it. Refusal codes: not_found, no_loan, held, set_aside, stopping, terms */
export interface KeepReceiverLoan {
  params: {
    id: string;
  };
  answer: {
    receiver?: string;
    moved?: Record<string, unknown>;
    stopped?: string[];
    words?: string;
  };
}

/** POST /api/v1/receivers/{id}/undo (control token): Undo a receiver's last move. Refusal codes: not_found, stopping, terms */
export interface UndoMove {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/receivers/{id}/monitor (control token): Keep a receiver running with no station, to watch its spectrum (no sound). Refusal codes: not_found, terms */
export interface MonitorReceiver {
  params: {
    id: string;
  };
  body?: {
    /** true (the default) to keep it running, false to let it go */
    on?: boolean;
  };
  answer: {
    ok: boolean;
  };
}

/** GET /api/v1/receivers/{id}/spectrum (control token): What a running receiver takes in now: its spectrum line. Refusal codes: not_found */
export interface GetSpectrum {
  params: {
    id: string;
  };
  answer: {
    /** the receiver's latest spectrum: the frequencies and the level at each, in dB; null when it isn't running. Where it is centred (center_hz) is left out where the kind of radio there may not be given to this token; a level (db) is null where it has no value: where it reaches a kind not given, and everywhere when center_hz is left out; then how much clipped (clipped) is left out too */
    spectrum: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
      /** when it was taken, in seconds since 1970 */
      t?: number;
      /** where the receiver is centred, in Hz */
      center_hz?: number;
      /** how wide it takes in around center_hz, in Hz */
      sample_rate?: number;
      /** the share of samples at full scale, 0 to 1 */
      clipped?: number;
    } | null;
  };
}

/** GET /api/v1/receivers/{id}/waterfall (control token): A receiver's waterfall: its spectrum lines over time; a free receiver opens to be looked at. Refusal codes: not_found, terms */
export interface GetWaterfall {
  params: {
    id: string;
  };
  query?: {
    /** only lines after this time (a line's first item) */
    since?: number;
  };
  answer: {
    /** its lines, oldest first, each [time, base64 bytes], a byte for each equal slot, lowest frequency first: level = floor_db + byte * step_db; 255 is no value (no reading there, or a kind of radio this token may not be given) */
    rows?: unknown[][];
  };
}

/** GET /api/v1/radio (control token): The Radio page's view: the region and its bands, the receivers, what was heard (as far as this token may be given it), the scan, the spurs and what is kept of each kind of radio */
export interface GetRadio {
  query?: {
    /** also what is plugged in (dongles, listing, usb_seen, usb_held), which comes anyway where no receiver is set up */
    dongles?: boolean;
  };
  answer: {
    region: string;
    bands?: Array<{
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    }>;
    receivers: Array<Record<string, unknown>>;
    heard: Array<{
      freq_hz: number;
      mhz: number;
      band?: string | null;
      label?: string | null;
      mode?: string | null;
      /** its kind of radio */
      privacy: string;
      level_db?: number | null;
      snr_db?: number | null;
      first_heard?: number | null;
      last_heard?: number | null;
      times?: number | null;
      /** a signal on medium wave or shortwave: never proposed as a station; hear it to tell */
      listen_first?: boolean;
      /** something seen beside its carrier: only puts it higher in a list */
      sidebands?: boolean;
      /** with listen_first: what was seen, and to listen to it */
      note?: string | null;
      /** as wide as a wide signal (an FM station's, say) */
      wide?: boolean;
      /** the sentence beside its Hear it: a wide signal that isn't FM radio; null elsewhere */
      hear_note?: string | null;
      /** the name it sends about itself (RDS) */
      name?: string | null;
      user_name?: string | null;
      /** the station made from it, if any */
      station?: string | null;
      /** in GET /radio only: how far it is identified, in the server's words */
      ladder?: Record<string, unknown> | null;
    }>;
    spurs?: Record<string, unknown>;
    /** the scan under way or last made in this run; null when there is none. As far as this token may be given it: what was found of a kind of radio not given is left out; the range swept (start_mhz, stop_mhz, what, band, note, error, and each run's lo_mhz, hi_mhz, bands) only where every kind over it is given; a picture's reach (start_mhz, stop_mhz, warnings) with it, and where it is left out every level (db) is null: no value */
    scan?: {
      /** the receiver scanning */
      device: string;
      what?: string;
      band?: string | null;
      start_mhz?: number;
      stop_mhz?: number;
      /** starting, sweep, rds, done or error */
      phase: string;
      /** a sweep's picture: from start_mhz to stop_mhz, its levels (db) */
      spectrum?: {
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null;
      /** a look around's, one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      done?: number;
      total?: number;
      started?: number;
      error?: string | null;
      /** how long it sweeps again and again, in seconds; 0 for one sweep */
      watch_s?: number;
      /** whether it learns the receiver's own signals */
      learn_spurs?: boolean;
      signals?: Array<Record<string, unknown>>;
    } | null;
    /** the last scan saved. As far as this token may be given it: what was found of a kind of radio not given is left out; the range swept (start_mhz, stop_mhz, what, band, note, error, and each run's lo_mhz, hi_mhz, bands) only where every kind over it is given; a picture's reach (start_mhz, stop_mhz, warnings) with it, and where it is left out every level (db) is null: no value */
    last_scan?: {
      /** a sweep's picture: from start_mhz to stop_mhz, its levels (db) */
      spectrum?: {
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null;
    } | null;
    policies?: Record<string, unknown>;
    /** what is confirmed for each kind of radio and what may be done with each (kind_rules), as GET /radio/confirmations gives them */
    confirmations?: Record<string, unknown>;
    /** where the region comes from: chosen on the page, in the config, else guessed from the system's time zone or locale (none: no guess) */
    region_source?: "page" | "config" | "zone" | "locale" | "none";
    /** the kinds of antenna, as GET /radio/antennas lists */
    antenna_kinds?: Array<Record<string, unknown>>;
    /** the version of GET /radio/antenna_kinds that goes with this answer */
    antenna_catalogue?: string;
    /** the antennas, as GET /radio/antennas lists them */
    antennas?: Array<Record<string, unknown>>;
    tools?: {
      /** the scanning tool is there */
      rtl_power: boolean;
      /** the receiving tool is there */
      rtl_sdr: boolean;
      /** running from the Mac app, which carries its own tools */
      mac_app: boolean;
    };
    groups?: Array<Record<string, unknown>>;
    look_around?: Record<string, unknown>;
    dongles?: Array<Record<string, unknown>>;
    /** why the dongles couldn't be listed; only when that failed, as dongles is */
    listing?: {
      /** the plain reason */
      error: string;
      /** the first line of the listing tool's own output that says it; empty for none */
      detail: string;
    };
    /** how many RTL-SDR dongles the system itself sees on USB, receivers set up included; null where that can't be told; as dongles is */
    usb_seen?: number | null;
    usb_held?: Array<Record<string, unknown>>;
  };
}

/** GET /api/v1/radio/heard (read token): The frequencies the scans found, lowest first, as far as this token may be given them */
export interface ListHeard {
  query?: {
    /** only this band (its id) */
    band?: string;
  };
  answer: {
    heard: Array<{
      freq_hz: number;
      mhz: number;
      band?: string | null;
      label?: string | null;
      mode?: string | null;
      /** its kind of radio */
      privacy: string;
      level_db?: number | null;
      snr_db?: number | null;
      first_heard?: number | null;
      last_heard?: number | null;
      times?: number | null;
      /** a signal on medium wave or shortwave: never proposed as a station; hear it to tell */
      listen_first?: boolean;
      /** something seen beside its carrier: only puts it higher in a list */
      sidebands?: boolean;
      /** with listen_first: what was seen, and to listen to it */
      note?: string | null;
      /** as wide as a wide signal (an FM station's, say) */
      wide?: boolean;
      /** the sentence beside its Hear it: a wide signal that isn't FM radio; null elsewhere */
      hear_note?: string | null;
      /** the name it sends about itself (RDS) */
      name?: string | null;
      user_name?: string | null;
      /** the station made from it, if any */
      station?: string | null;
      /** in GET /radio only: how far it is identified, in the server's words */
      ladder?: Record<string, unknown> | null;
    }>;
    /** always true: these words came from the air */
    untrusted: boolean;
  };
}

/** DELETE /api/v1/radio/heard (control token): Forget every frequency the scans found */
export interface ForgetAllHeard {
  answer: {
    ok: boolean;
  };
}

/** GET /api/v1/radio/spurs (control token): The receivers' own spurs: the frequencies each dongle makes itself, left out of what scans find */
export interface ListSpurs {
  answer: Record<string, unknown>;
}

/** GET /api/v1/radio/achievements (read token): The small firsts Wavescribe notes in finding stations, each with when it was reached */
export interface ListAchievements {
  answer: {
    achievements: Array<{
      id: string;
      title: string;
      /** what it needs, in one line */
      takes: string;
      /** when it was reached, in seconds since 1970; null: not yet */
      reached_at: number | null;
    }>;
  };
}

/** GET /api/v1/radio/catches (read token): What band watches caught, newest first, as far as this token may be given it. Refusal codes: no_store, terms */
export interface ListCatches {
  query?: {
    /** this far back (24; 0: all kept) */
    hours?: number;
    /** only near this frequency */
    mhz?: string;
    /** how near (kHz) */
    width_khz?: number;
    /** only these watches (station ids) */
    stations?: string[];
    /** at most this many */
    limit?: number;
  };
  answer: {
    catches: Array<Record<string, unknown>>;
    /** always true: these words came from the air */
    untrusted: boolean;
  };
}

/** GET /api/v1/radio/scan (control token): How the scan stands: its progress, then what it found */
export interface GetScan {
  answer: {
    /** the scan under way or last made in this run; null when there is none. As far as this token may be given it: what was found of a kind of radio not given is left out; the range swept (start_mhz, stop_mhz, what, band, note, error, and each run's lo_mhz, hi_mhz, bands) only where every kind over it is given; a picture's reach (start_mhz, stop_mhz, warnings) with it, and where it is left out every level (db) is null: no value */
    scan: {
      /** the receiver scanning */
      device: string;
      what?: string;
      band?: string | null;
      start_mhz?: number;
      stop_mhz?: number;
      /** starting, sweep, rds, done or error */
      phase: string;
      /** a sweep's picture: from start_mhz to stop_mhz, its levels (db) */
      spectrum?: {
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null;
      /** a look around's, one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      done?: number;
      total?: number;
      started?: number;
      error?: string | null;
      /** how long it sweeps again and again, in seconds; 0 for one sweep */
      watch_s?: number;
      /** whether it learns the receiver's own signals */
      learn_spurs?: boolean;
      signals?: Array<Record<string, unknown>>;
    } | null;
  };
}

/** POST /api/v1/radio/scan (control token): Sweep a band or a range with one receiver to find what is on the air. Refusal codes: paused, no_receiver, set_aside, checking, looking, busy, unknown_group, not_offered, out_of_band, not_reached, refused, scanning, terms */
export interface StartScan {
  body: {
    /** the receiver */
    device: string;
    /** a band's id, all (the tuner's range) or look_around */
    band?: string;
    /** a frequency in MHz */
    start_mhz?: number;
    /** a frequency in MHz */
    stop_mhz?: number;
    gain_db?: number;
    /** sweep again and again for this long, 60 minutes at most */
    watch_minutes?: number;
    /** name the FM stations found from their RDS (true by default) */
    rds?: boolean;
    /** learn the receiver's own signals (spurs), with no antenna */
    learn_spurs?: boolean;
    /** pause the stations the receiver runs for the scan, instead of a refusal */
    pause?: boolean;
  };
  answer: {
    /** the scan under way or last made in this run; null when there is none. As far as this token may be given it: what was found of a kind of radio not given is left out; the range swept (start_mhz, stop_mhz, what, band, note, error, and each run's lo_mhz, hi_mhz, bands) only where every kind over it is given; a picture's reach (start_mhz, stop_mhz, warnings) with it, and where it is left out every level (db) is null: no value */
    scan: {
      /** the receiver scanning */
      device: string;
      what?: string;
      band?: string | null;
      start_mhz?: number;
      stop_mhz?: number;
      /** starting, sweep, rds, done or error */
      phase: string;
      /** a sweep's picture: from start_mhz to stop_mhz, its levels (db) */
      spectrum?: {
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null;
      /** a look around's, one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      done?: number;
      total?: number;
      started?: number;
      error?: string | null;
      /** how long it sweeps again and again, in seconds; 0 for one sweep */
      watch_s?: number;
      /** whether it learns the receiver's own signals */
      learn_spurs?: boolean;
      signals?: Array<Record<string, unknown>>;
    } | null;
  };
}

/** DELETE /api/v1/radio/scan (control token): Stop the scan; what it found so far is kept */
export interface CancelScan {
  answer: {
    /** the scan under way or last made in this run; null when there is none. As far as this token may be given it: what was found of a kind of radio not given is left out; the range swept (start_mhz, stop_mhz, what, band, note, error, and each run's lo_mhz, hi_mhz, bands) only where every kind over it is given; a picture's reach (start_mhz, stop_mhz, warnings) with it, and where it is left out every level (db) is null: no value */
    scan: {
      /** the receiver scanning */
      device: string;
      what?: string;
      band?: string | null;
      start_mhz?: number;
      stop_mhz?: number;
      /** starting, sweep, rds, done or error */
      phase: string;
      /** a sweep's picture: from start_mhz to stop_mhz, its levels (db) */
      spectrum?: {
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null;
      /** a look around's, one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      done?: number;
      total?: number;
      started?: number;
      error?: string | null;
      /** how long it sweeps again and again, in seconds; 0 for one sweep */
      watch_s?: number;
      /** whether it learns the receiver's own signals */
      learn_spurs?: boolean;
      signals?: Array<Record<string, unknown>>;
    } | null;
  };
}

/** GET /api/v1/radio/scans (control token): A still picture of a stretch of the dial from the saved scans */
export interface GetScanPicture {
  query: {
    /** from (MHz) */
    lo: number;
    /** to (MHz) */
    hi: number;
  };
  answer: {
    /** the stretch asked for, cut from a saved scan: its picture (spectrum: start_mhz, stop_mhz, db) and what was found in it (signals); null when no scan reached it. As far as this token may be given it: finds of a kind of radio not given are left out, and so is what the scan swept (what); the picture spans the stretch asked for, a level null (no value) where the scan didn't reach or where it reaches a kind not given; null when nothing is left */
    scan: {
      /** a sweep's picture: from start_mhz to stop_mhz, its levels (db) */
      spectrum?: {
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      };
    } | null;
  };
}

/** GET /api/v1/radio/look (control token): How the look around stands, then what it found */
export interface GetLook {
  answer: {
    /** the look around under way or last made in this run, as the Radio page shows it; null when there is none. As far as this token may be given it: finds of a kind of radio not given are left out, and a group's count with them (null); each run's and each sweeping receiver's reach (lo_mhz, hi_mhz, bands) only where every kind over it is given; each picture (spectra) with its reach only where every kind over it is given, and every level null (no value) where its reach is left out; of the walk, where a walking receiver is (center_mhz), what it finds and the places checked again only where their kind is given */
    look: {
      /** one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      signals?: Array<{
        /** the few words a label shows after its frequency, as the marks' ladder gives them: its name, else what was heard, else listening…; null for a kind of radio not confirmed and while nothing truthful can be said */
        short?: string | null;
      }>;
    } | null;
  };
}

/** POST /api/v1/radio/look (control token): Look around with every free receiver, in the groups chosen. Refusal codes: paused, bad_receiver, bad_places, unknown_group, not_offered, looking, out_of_band, set_aside, no_receiver, not_given, terms */
export interface StartLook {
  body?: {
    /** where to look first, as look_around chooses */
    groups?: string[];
    /** name FM stations (default true) */
    rds?: boolean;
    /** after the quick pass, carry the receivers' own sessions window by window over what was swept: a moving waterfall, real looks, probes (status: walk) */
    walk?: boolean;
    /** only these receivers look, whatever their role (the look's chosen); none free: no_receiver, saying why */
    receivers?: string[];
    /** check these places again: no sweep, a walk over the windows that hold them, each answered in walk.places (seen, rung, waits) */
    places?: Array<{
      /** a frequency in MHz */
      mhz: number;
      /** its width, if known */
      width_khz?: number;
    }>;
  };
  answer: {
    /** the look around under way or last made in this run, as the Radio page shows it; null when there is none. As far as this token may be given it: finds of a kind of radio not given are left out, and a group's count with them (null); each run's and each sweeping receiver's reach (lo_mhz, hi_mhz, bands) only where every kind over it is given; each picture (spectra) with its reach only where every kind over it is given, and every level null (no value) where its reach is left out; of the walk, where a walking receiver is (center_mhz), what it finds and the places checked again only where their kind is given */
    look: {
      /** one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      signals?: Array<{
        /** the few words a label shows after its frequency, as the marks' ladder gives them: its name, else what was heard, else listening…; null for a kind of radio not confirmed and while nothing truthful can be said */
        short?: string | null;
      }>;
    } | null;
  };
}

/** DELETE /api/v1/radio/look (control token): Stop the look around */
export interface CancelLook {
  answer: {
    /** the look around under way or last made in this run, as the Radio page shows it; null when there is none. As far as this token may be given it: finds of a kind of radio not given are left out, and a group's count with them (null); each run's and each sweeping receiver's reach (lo_mhz, hi_mhz, bands) only where every kind over it is given; each picture (spectra) with its reach only where every kind over it is given, and every level null (no value) where its reach is left out; of the walk, where a walking receiver is (center_mhz), what it finds and the places checked again only where their kind is given */
    look: {
      /** one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      signals?: Array<{
        /** the few words a label shows after its frequency, as the marks' ladder gives them: its name, else what was heard, else listening…; null for a kind of radio not confirmed and while nothing truthful can be said */
        short?: string | null;
      }>;
    } | null;
  };
}

/** POST /api/v1/radio/look_around (control token): Choose where to look around; it asks nothing, whatever the groups hold. Refusal codes: unknown_group, not_offered */
export interface ChooseLookAround {
  body: {
    /** the groups to look in, by id, in the order to sweep them where it costs no time */
    groups: string[];
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/radio/confirmations (control token): What is confirmed for each kind of radio, the sentence of each, and what waits */
export interface ListRadioConfirmations {
  answer: {
    /** each kind of radio that asks: its name, each act it asks (at and by when given, else null), the sentence of each (says), what taking each given one back does now (taking_back: a sentence, with counts) and the number its take-back would answer as count (taking_back_count); each null where it isn't given */
    kinds: Record<string, unknown>;
    /** what the person chose that waits for a confirmation, in one line each */
    waiting: Array<Record<string, unknown>>;
    /** every kind of radio, broadcast included, in the order to list them: label (a short title), name (as in a sentence), words (one line) and warning (what may be forbidden where you live, and what to check; shown beside each confirmation) */
    kind_names?: Record<string, unknown>;
    /** what may be done with each kind of radio now. offers: add, hear, scan, watch, ear (the nearest station, a moment's listening) and caught (Read's Caught on the air), each {now, after, fact, setting, note}: now, whether it may be done now; after, the confirmation that gives it (listen, keep_more) or null; fact, why it can't be whatever is confirmed, or null; setting, the sentence when one of the person's settings closes it now (what is kept), or null; note, the sentence that goes beside it where it is offered (digital radio's hear: it sounds like noise), or null. kept: line (what is kept, in a few words), found_line (how long the frequency and time of its finds are kept, a sentence; null for digital radio), days (a number of days, "never": nothing kept, or "keep": as long as the general retention keeps text), sound, leaves (may leave this Mac now). fact: the kind's fact line, or null. marks_quiet: its marks show only as seen on the dial until listening to it is confirmed */
    kind_rules?: Record<string, unknown>;
    /** a take-back's answer only: what it did, as the confirmations said just before; null when nothing was taken back */
    taking_back?: string | null;
    /** a take-back's answer only: the stations and watches switched off (listen), all it removes (keep_more: 0 exactly when it removes nothing), 0 (send_out); the kind's taking_back_count just before */
    count?: number;
  };
}

/** POST /api/v1/radio/confirmations/{kind}/{act} (admin token): Confirm, for the person, one sentence for a kind of radio: that they may listen to it, keep more of it, or let it leave this Mac. Refusal codes: not_found, bad_request, nothing_to_keep, stopping */
export interface ConfirmRadioKind {
  params: {
    kind: "broadcast" | "amateur" | "utility" | "private" | "digital";
    act: "listen" | "keep_more" | "send_out";
  };
  answer: {
    /** each kind of radio that asks: its name, each act it asks (at and by when given, else null), the sentence of each (says), what taking each given one back does now (taking_back: a sentence, with counts) and the number its take-back would answer as count (taking_back_count); each null where it isn't given */
    kinds: Record<string, unknown>;
    /** what the person chose that waits for a confirmation, in one line each */
    waiting: Array<Record<string, unknown>>;
    /** every kind of radio, broadcast included, in the order to list them: label (a short title), name (as in a sentence), words (one line) and warning (what may be forbidden where you live, and what to check; shown beside each confirmation) */
    kind_names?: Record<string, unknown>;
    /** what may be done with each kind of radio now. offers: add, hear, scan, watch, ear (the nearest station, a moment's listening) and caught (Read's Caught on the air), each {now, after, fact, setting, note}: now, whether it may be done now; after, the confirmation that gives it (listen, keep_more) or null; fact, why it can't be whatever is confirmed, or null; setting, the sentence when one of the person's settings closes it now (what is kept), or null; note, the sentence that goes beside it where it is offered (digital radio's hear: it sounds like noise), or null. kept: line (what is kept, in a few words), found_line (how long the frequency and time of its finds are kept, a sentence; null for digital radio), days (a number of days, "never": nothing kept, or "keep": as long as the general retention keeps text), sound, leaves (may leave this Mac now). fact: the kind's fact line, or null. marks_quiet: its marks show only as seen on the dial until listening to it is confirmed */
    kind_rules?: Record<string, unknown>;
    /** a take-back's answer only: what it did, as the confirmations said just before; null when nothing was taken back */
    taking_back?: string | null;
    /** a take-back's answer only: the stations and watches switched off (listen), all it removes (keep_more: 0 exactly when it removes nothing), 0 (send_out); the kind's taking_back_count just before */
    count?: number;
  };
}

/** DELETE /api/v1/radio/confirmations/{kind}/{act} (admin token): Take back a confirmation; the answer says what that stopped or removes (taking_back, count). Refusal codes: not_found, bad_request, in_file, stopping */
export interface WithdrawRadioConfirmation {
  params: {
    kind: "broadcast" | "amateur" | "utility" | "private" | "digital";
    act: "listen" | "keep_more" | "send_out";
  };
  answer: {
    /** each kind of radio that asks: its name, each act it asks (at and by when given, else null), the sentence of each (says), what taking each given one back does now (taking_back: a sentence, with counts) and the number its take-back would answer as count (taking_back_count); each null where it isn't given */
    kinds: Record<string, unknown>;
    /** what the person chose that waits for a confirmation, in one line each */
    waiting: Array<Record<string, unknown>>;
    /** every kind of radio, broadcast included, in the order to list them: label (a short title), name (as in a sentence), words (one line) and warning (what may be forbidden where you live, and what to check; shown beside each confirmation) */
    kind_names?: Record<string, unknown>;
    /** what may be done with each kind of radio now. offers: add, hear, scan, watch, ear (the nearest station, a moment's listening) and caught (Read's Caught on the air), each {now, after, fact, setting, note}: now, whether it may be done now; after, the confirmation that gives it (listen, keep_more) or null; fact, why it can't be whatever is confirmed, or null; setting, the sentence when one of the person's settings closes it now (what is kept), or null; note, the sentence that goes beside it where it is offered (digital radio's hear: it sounds like noise), or null. kept: line (what is kept, in a few words), found_line (how long the frequency and time of its finds are kept, a sentence; null for digital radio), days (a number of days, "never": nothing kept, or "keep": as long as the general retention keeps text), sound, leaves (may leave this Mac now). fact: the kind's fact line, or null. marks_quiet: its marks show only as seen on the dial until listening to it is confirmed */
    kind_rules?: Record<string, unknown>;
    /** a take-back's answer only: what it did, as the confirmations said just before; null when nothing was taken back */
    taking_back?: string | null;
    /** a take-back's answer only: the stations and watches switched off (listen), all it removes (keep_more: 0 exactly when it removes nothing), 0 (send_out); the kind's taking_back_count just before */
    count?: number;
  };
}

/** POST /api/v1/radio/tune (control token): Make a station of a frequency on a receiver (or on whichever hears it). Refusal codes: acknowledge, retune, bad_frequency, not_reached, out_of_band, bad_mode, language, not_given, stopping, terms */
export interface Tune {
  body: {
    /** the receiver, or any */
    device?: string;
    /** a frequency in MHz */
    mhz: number;
    mode?: string;
    name?: string;
    /** BCP-47, or auto */
    language?: string;
    /** with language auto: the languages it may be (BCP-47) */
    languages?: string[];
    translate_to?: string[];
    squelch_db?: number;
    transcribe?: boolean;
    translate?: boolean;
    /** yes to moving its receiver, when the answer asked (code retune) */
    retune?: boolean;
  };
  answer: {
    /** the receiver writing it now; null while it waits */
    receiver: {
      id: string;
      /** left out where the kind of radio there may not be given to this token */
      center_mhz?: number;
      /** it changed place for this */
      moved: boolean;
      /** only when it took a gain given by hand for the station: that gain */
      gain_db?: number;
      /** with gain_db: what it says, naming the other stations that run at that gain too */
      gain_words?: string;
    } | null;
    /** a receiver lent elsewhere kept as its place */
    loan_kept?: {
      receiver: string;
      /** the move's own answer, with undo */
      moved: Record<string, unknown>;
      stopped: string[];
      words: string;
    } | null;
  };
}

/** GET /api/v1/radio/ear (control token): What the ear plays (the page plays its sound; no route here does) */
export interface GetEar {
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
  };
}

/** POST /api/v1/radio/ear (control token): Hear a frequency, replacing what plays: on a receiver that holds it, else on one borrowed for it, which goes back when the ear ends. Refusal codes: acknowledge, would_stop, looking, held, set_aside, no_receiver, bad_frequency, not_reached, paused, not_given, terms */
export interface Hear {
  body: {
    /** a frequency in MHz */
    mhz: number;
    /** wfm, nfm, am */
    mode?: string;
    /** only this receiver */
    receiver?: string;
    /** a fixed squelch level in dBFS (-99: open); null, automatic; left out, the band's: open on medium wave, shortwave broadcasting, single-sideband and digital bands, else automatic */
    squelch_db?: number | null;
    channel_khz?: number;
    /** yes to borrowing a receiver that would stop what it runs (code would_stop) */
    take?: boolean;
    /** yes to ending a look around or scan that has the only receiver (code looking) */
    stop_look?: boolean;
  };
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
  };
}

/** DELETE /api/v1/radio/ear (control token): Stop the ear */
export interface StopHearing {
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
  };
}

/** POST /api/v1/radio/ear/keep (control token): Keep the receiver lent to the ear where it went, as a move: what the loan paused and the new place hears starts again, the rest stops until a receiver hears it. Refusal codes: no_loan, held, set_aside, stopping, terms */
export interface KeepEarReceiver {
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
    moved: Record<string, unknown>;
    stopped: string[];
    words: string;
  };
}

/** GET /api/v1/radio/ear/take (read token): Whether hearing asks before a receiver is taken from what it runs */
export interface GetEarTake {
  answer: {
    /** "ask" (the default) or "always" */
    take: "ask" | "always";
  };
}

/** POST /api/v1/radio/ear/take (admin token): Remember whether hearing asks ("ask") before a receiver is taken from what it runs, or takes it ("always"). Refusal codes: bad_take */
export interface SetEarTake {
  body: {
    /** "ask" (the default) or "always" */
    take: "ask" | "always";
  };
  answer: {
    /** "ask" (the default) or "always" */
    take: "ask" | "always";
  };
}

/** POST /api/v1/radio/ear/scan (control token): Hear whoever talks: listen on a list of channels and play the one someone talks on. Refusal codes: acknowledge, no_receiver, paused, fact, not_given, terms */
export interface HearWhoeverTalks {
  body: {
    freqs_mhz: number[];
    /** nfm (the default, as on the page), am or wfm */
    mode?: string;
    channel_khz?: number;
    threshold_db?: number;
    hold_s?: number;
    /** only this receiver */
    receiver?: string;
  };
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
  };
}

/** DELETE /api/v1/radio/ear/scan (control token): End Hear whoever talks; the ear stays on the channel it is on */
export interface StopWhoeverTalks {
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
  };
}

/** POST /api/v1/radio/ear/scan/lockout (control token): Skip, or stop skipping, one channel of Hear whoever talks. Refusal codes: not_given */
export interface SkipChannel {
  body: {
    /** a frequency in MHz */
    mhz: number;
    /** true (the default) to skip it */
    on?: boolean;
  };
  answer: {
    /** what the ear plays, or played until it stopped by itself (stopped says why); null when nothing plays */
    ear: {
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    } | null;
  };
}

/** GET /api/v1/radio/marks (control token): What the receivers' detectors saw between two frequencies, as far as this token may be given it */
export interface ListMarks {
  query?: {
    /** from (MHz) */
    lo?: number;
    /** to (MHz) */
    hi?: number;
    /** only what this receiver covers now */
    receiver?: string;
  };
  answer: {
    marks: Array<{
      freq_hz: number;
      privacy?: string | null;
      rung?: number;
      /** found at a place never found before (none there in what is kept), whatever found it */
      new?: boolean;
      /** new, and came on the air while its place was being looked at (it had 5 minutes of looking first) */
      appeared?: boolean;
      /** looks in a row that missed it; a wide mark becomes a ghost after ghost_looks */
      misses?: number;
      ignored?: boolean;
      /** how far it has been identified, each rung saying what its evidence allows or why it waits */
      ladder?: {
        status: {
          id: "seen" | "heard" | "confirmed" | "looks_like" | "unknown";
          /** a sentence the page shows as it is */
          words: string;
          /** with unknown: what to try */
          try?: string | null;
        };
        rungs: Array<{
          n: number;
          /** Where, Shape, Sound or What it is */
          name: string;
          /** a sentence the page shows as it is */
          says: string | null;
          waits: {
            reason: "listening" | "probing" | "next" | "quiet" | "needs_receiver" | "needs_keeping" | "asks_first" | "not_yet";
            /** a sentence the page shows as it is */
            words: string;
          } | null;
        }>;
        /** the highest rung that says something */
        rung: number;
        /** the few words a label shows after the frequency: the name, else what was heard (speech, French; music; talk; voice; digital; short bursts), else listening…; null while nothing truthful can be said */
        short: string | null;
        /** station: the name it sends (confirmed); you: the one you gave it */
        name_from: "station" | "you" | null;
        /** only a sweep's pass saw its shape */
        swept: boolean;
        /** you asked not to be told it is new */
        ignored: boolean;
        /** what a free receiver staying on it would add: name (broadcast FM: its sound, and its name if it sends one), sound, voice (private radio, confirmed), or shape (it can't or may not listen to it) */
        stay_teaches: "name" | "sound" | "voice" | "shape";
        /** once speech was heard there and it isn't one of your stations: what adding it offers, never done by itself */
        offer?: {
          /** the language it sounds like, a guess to add it in; null: none, so ask which */
          language: string | null;
          /** Sounds like French. Add it as a station in French?, or with no guess, Speech heard. Which language is spoken? */
          words: string;
        } | null;
      };
      /** the sentence beside its Hear it: a wide signal that isn't FM radio; null elsewhere */
      hear_note?: string | null;
    }>;
    looks?: Array<Record<string, unknown>>;
    ghost_looks?: number;
    /** what the latest sweep stretches and each receiver's latest look there brought, oldest first; only marks this answer lists */
    news?: Array<{
      /** a finished stretch of a sweep, or a receiver's latest look */
      by: "sweep" | "look";
      /** the look's receiver */
      receiver?: string | null;
      lo_hz: number;
      hi_hz: number;
      t: number;
      /** marks found new (ids) */
      new: number[];
      /** marks back on the air */
      back: number[];
      /** marks still there */
      still: number[];
      /** wide marks not seen just now */
      not_seen: number[];
    }>;
  };
}

/** DELETE /api/v1/radio/marks/{id} (control token): Forget a mark (a ghost) until it is on the air again. Refusal codes: not_found */
export interface ForgetMark {
  params: {
    id: string;
  };
  answer: {
    dismissed: number;
  };
}

/** POST /api/v1/radio/marks/{id}/ignore (control token): Ignore a mark: it stays on the dial, and is never called new. Refusal codes: not_found */
export interface IgnoreMark {
  params: {
    id: string;
  };
  answer: {
    id: number;
    ignored: boolean;
  };
}

/** DELETE /api/v1/radio/marks/{id}/ignore (control token): Take back ignoring a mark: it is called new again when it is. Refusal codes: not_found */
export interface UnignoreMark {
  params: {
    id: string;
  };
  answer: {
    id: number;
    ignored: boolean;
  };
}

/** GET /api/v1/radio/notes (control token): The names, notes and tags given to frequencies, lowest first */
export interface ListNotes {
  answer: {
    notes: Array<{
      freq_hz: number;
      name?: string | null;
      note?: string | null;
      tags?: string[];
    }>;
  };
}

/** POST /api/v1/radio/notes/{freq} (control token): Name a frequency, note something about it, tag it; a field left out stays. Refusal codes: not_given */
export interface NoteFrequency {
  params: {
    freq: string;
  };
  body?: {
    name?: string | null;
    note?: string | null;
    tags?: string[];
  };
  answer: {
    freq_hz: number;
    name?: string | null;
    note?: string | null;
    tags?: string[];
  };
}

/** GET /api/v1/radio/found (control token): Everything found and every place saved by hand, newest first, as far as this token may be given it */
export interface ListFound {
  query?: {
    /** one band only, by id */
    band?: string;
    /** rows (200 if left out) */
    limit?: number;
    /** from this row */
    offset?: number;
  };
  answer: {
    found: Array<{
      /** the place, by its frequency in Hz: what DELETE /radio/found/{id} and POST /radio/found/check take */
      id: number;
      freq_hz: number;
      band?: string | null;
      /** wide, narrow or am; null where no receiver noted it */
      kind?: string | null;
      privacy?: string | null;
      /** what was learnt about it in a few words (the ladder's), else its name */
      words?: string | null;
      name?: string | null;
      /** here, active (on the air now), quiet, seen (seen at last_seen), ghost (not seen since last_seen), saved (saved by hand, nothing found there yet) */
      state: "here" | "active" | "quiet" | "seen" | "ghost" | "saved";
      /** found where nothing was found before */
      new?: boolean;
      /** when it was first found, or saved */
      first_seen: number;
      last_seen?: number | null;
      last_active?: number | null;
      /** its mark's id (GET /radio/marks) */
      mark?: number | null;
      /** saved by you, to look at later: not listened to */
      saved?: {
        /** when */
        t: number;
        name?: string | null;
        note?: string | null;
      } | null;
    }>;
    /** rows there are (of that band) */
    total: number;
    offset: number;
    limit: number;
  };
}

/** POST /api/v1/radio/found (control token): Save a place by hand to look at later; saved is not listened to. Refusal codes: not_given */
export interface SavePlace {
  body: {
    mhz: number;
    name?: string | null;
    note?: string | null;
  };
  answer: {
    saved: {
      /** the place, by its frequency in Hz: what DELETE /radio/found/{id} and POST /radio/found/check take */
      id: number;
      freq_hz: number;
      band?: string | null;
      /** wide, narrow or am; null where no receiver noted it */
      kind?: string | null;
      privacy?: string | null;
      /** what was learnt about it in a few words (the ladder's), else its name */
      words?: string | null;
      name?: string | null;
      /** here, active (on the air now), quiet, seen (seen at last_seen), ghost (not seen since last_seen), saved (saved by hand, nothing found there yet) */
      state: "here" | "active" | "quiet" | "seen" | "ghost" | "saved";
      /** found where nothing was found before */
      new?: boolean;
      /** when it was first found, or saved */
      first_seen: number;
      last_seen?: number | null;
      last_active?: number | null;
      /** its mark's id (GET /radio/marks) */
      mark?: number | null;
      /** saved by you, to look at later: not listened to */
      saved?: {
        /** when */
        t: number;
        name?: string | null;
        note?: string | null;
      } | null;
    };
  };
}

/** DELETE /api/v1/radio/found/{id} (control token): Forget a place of Found: its mark until it is on the air again, what the scans found there, and that it was saved by hand. Refusal codes: not_found */
export interface ForgetFound {
  params: {
    id: string;
  };
  answer: {
    forgot: number;
    what: Array<"mark" | "heard" | "saved">;
  };
}

/** POST /api/v1/radio/found/check (control token): Look again at chosen places of Found, and only them. Refusal codes: not_found, paused, bad_receiver, looking, unknown_group, not_offered, out_of_band, set_aside, no_receiver, terms */
export interface CheckFound {
  body: {
    ids: number[];
    /** left out or null: every free one */
    receivers?: string[] | null;
  };
  answer: {
    /** the look around under way or last made in this run, as the Radio page shows it; null when there is none. As far as this token may be given it: finds of a kind of radio not given are left out, and a group's count with them (null); each run's and each sweeping receiver's reach (lo_mhz, hi_mhz, bands) only where every kind over it is given; each picture (spectra) with its reach only where every kind over it is given, and every level null (no value) where its reach is left out; of the walk, where a walking receiver is (center_mhz), what it finds and the places checked again only where their kind is given */
    look: {
      /** one for each run */
      spectra?: Array<{
        start_mhz?: number;
        stop_mhz?: number;
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
        /** what it couldn't read, and where */
        warnings?: string[];
      } | null>;
      signals?: Array<{
        /** the few words a label shows after its frequency, as the marks' ladder gives them: its name, else what was heard, else listening…; null for a kind of radio not confirmed and while nothing truthful can be said */
        short?: string | null;
      }>;
    } | null;
  };
}

/** POST /api/v1/radio/heard/{freq} (control token): Give a frequency the scans found a name of your own (empty: none). Refusal codes: not_found, not_given */
export interface NameHeard {
  params: {
    freq: string;
  };
  body?: {
    name?: string | null;
  };
  answer: {
    ok: boolean;
  };
}

/** DELETE /api/v1/radio/heard/{freq} (control token): Forget one frequency the scans found (all of them: DELETE /radio/heard). Refusal codes: not_given */
export interface ForgetHeard {
  params: {
    freq: string;
  };
  answer: {
    ok: boolean;
  };
}

/** GET /api/v1/radio/antennas (control token): The antennas, the kinds there are, and per receiver its antenna, tuner and how likely each band is on it */
export interface ListAntennas {
  answer: {
    antenna_kinds?: Array<Record<string, unknown>>;
    /** the version of GET /radio/antenna_kinds that goes with this answer */
    antenna_catalogue?: string;
    antennas: Array<Record<string, unknown>>;
    receivers?: Record<string, unknown>;
  };
}

/** POST /api/v1/radio/antennas (control token): Add an antenna; nothing is retuned. Refusal codes: kind, size, place, filtered, range */
export interface AddAntenna {
  body: {
    name?: string;
    /** one of the kinds GET /radio/antenna_kinds lists */
    kind: string;
    /** for a kind whose length matters; null: its usual one */
    size_cm?: number | null;
    /** where it is: indoors, window, outdoors or roof */
    place?: string;
    /** chargers or other electronics are near it */
    chargers_near?: boolean;
    /** a filter is built in (a kind that may have one) */
    filtered?: boolean | null;
    /** [low, high] printed on it (a log-periodic aerial) */
    range_mhz?: number[] | null;
    /** the windows near it are metal-coated */
    coated_glass?: boolean;
  };
  answer: {
    antenna: Record<string, unknown>;
  };
}

/** GET /api/v1/radio/antenna_kinds (read token): The catalogue of antennas: every kind and group, how likely each band is with one, and the lines said the same for every antenna */
export interface AntennaKinds {
  answer: {
    /** changes only with what is in it */
    version: string;
    region: string;
    antenna_kinds: Array<{
      key: string;
      name: string;
      /** one row a band of the region's plan */
      reach: Array<{
        /** a band of the region's plan, by id */
        band: string;
        /** how likely the band is to come in */
        level: "likely" | "possible" | "unlikely";
        /** why, in one line for the person */
        why: string;
        /** about how many dB the band has to spare; null where no number can be given */
        score: number | null;
        /** what the antenna is at the band; null outside what the tuner tunes */
        fit: "tuned" | "near" | "off" | "deaf" | "unknown" | null;
      }>;
      /** for a kind whose length is set (each arm of rabbit ears, a rod or a whip): per band id, the length to set in cm, a quarter wave at the band's middle, only where it has that length; null for a kind of fixed size */
      set_cm: Record<string, unknown> | null;
    }>;
    antenna_groups: Array<{
      key: string;
      name: string;
      kinds: string[];
      /** one row a band of the region's plan */
      reach: Array<{
        /** a band of the region's plan, by id */
        band: string;
        /** how likely the band is to come in */
        level: "likely" | "possible" | "unlikely";
        /** why, in one line for the person */
        why: string;
        /** about how many dB the band has to spare; null where no number can be given */
        score: number | null;
        /** what the antenna is at the band; null outside what the tuner tunes */
        fit: "tuned" | "near" | "off" | "deaf" | "unknown" | null;
      }>;
    }>;
    texts: {
      strong: string;
      height: string;
      note: string;
      places: Record<string, unknown>;
      coated: string;
    };
  };
}

/** GET /api/v1/radio/antenna_reach (read token): How likely each band would be with an antenna not saved: a kind, a length, a place. Refusal codes: kind, size, place, filtered, range, not_found */
export interface AntennaReach {
  query: {
    /** one of the kinds */
    kind: string;
    /** its length, for a kind whose length matters */
    size_cm?: number;
    /** where it is */
    place?: "indoors" | "window" | "outdoors" | "roof";
    /** a filter is built in */
    filtered?: boolean;
    /** the range printed on it, as 470-790 */
    range_mhz?: string;
    /** the windows near it are metal-coated */
    coated_glass?: boolean;
    /** on this receiver's tuner (by id) */
    receiver?: string;
  };
  answer: {
    /** what was said of it, as it would be saved, and size_known */
    antenna: Record<string, unknown>;
    /** one row a band of the region's plan */
    reach: Array<{
      /** a band of the region's plan, by id */
      band: string;
      /** how likely the band is to come in */
      level: "likely" | "possible" | "unlikely";
      /** why, in one line for the person */
      why: string;
      /** about how many dB the band has to spare; null where no number can be given */
      score: number | null;
      /** what the antenna is at the band; null outside what the tuner tunes */
      fit: "tuned" | "near" | "off" | "deaf" | "unknown" | null;
    }>;
    /** where the antenna is tuned or near, lowest first (MHz) */
    tuned_mhz: Array<{
      lo: number;
      hi: number;
      fit: "tuned" | "near";
    }>;
    texts: {
      /** the bands it suits */
      tuned: string;
      /** what its place costs */
      place: string;
    };
  };
}

/** POST /api/v1/radio/antennas/{id} (control token): Change an antenna's name, kind, length, place, filter, printed range or what is near it; nothing is retuned. Refusal codes: not_found, kind, size, place, filtered, range */
export interface ChangeAntenna {
  params: {
    id: string;
  };
  body?: {
    name?: string;
    /** one of the kinds GET /radio/antenna_kinds lists */
    kind?: string;
    /** for a kind whose length matters; null: its usual one */
    size_cm?: number | null;
    /** where it is: indoors, window, outdoors or roof */
    place?: string;
    /** chargers or other electronics are near it */
    chargers_near?: boolean;
    /** a filter is built in (a kind that may have one) */
    filtered?: boolean | null;
    /** [low, high] printed on it (a log-periodic aerial) */
    range_mhz?: number[] | null;
    /** the windows near it are metal-coated */
    coated_glass?: boolean;
  };
  answer: {
    antenna: Record<string, unknown>;
  };
}

/** DELETE /api/v1/radio/antennas/{id} (control token): Delete an antenna added on the page or here; the receivers it fed have none. Refusal codes: not_found, from_file */
export interface DeleteAntenna {
  params: {
    id: string;
  };
  answer: {
    unlinked: string[];
  };
}

/** POST /api/v1/radio/policy/{cls} (admin token): What is kept of one kind of radio (amateur, utility, private, digital): how long its text, its sound, whether it may leave this Mac. Refusal codes: bad_request, unconfirmed, own_switch, nothing_to_keep */
export interface SetPolicy {
  params: {
    cls: "broadcast" | "amateur" | "utility" | "private" | "digital";
  };
  body?: {
    /** a number of days more than 0, "keep": as long as the general retention keeps text, or "never": none kept, shown live only (0 is refused: say "never"); for digital radio, which gives no words, the frequency and time of each find */
    text_days?: number | string;
    /** its speech audio may be kept */
    audio?: boolean;
    /** its text may leave this Mac (feed, webhooks, followers) */
    export?: boolean;
    /** never set here: whether a kind may go to a model online is its own call (own_switch) */
    online?: boolean;
  };
  answer: {
    policies: Record<string, unknown>;
  };
}

/** DELETE /api/v1/radio/policy (admin token): What is kept of each kind of radio, back to the defaults */
export interface ResetPolicies {
  answer: {
    policies: Record<string, unknown>;
  };
}

/** POST /api/v1/radio/region (admin token): Choose the region's band plan (null: from this Mac's locale). Refusal codes: stopping */
export interface SetRegion {
  body: {
    /** a region, as GET /radio lists them */
    region: string | null;
  };
  answer: {
    region: string;
    region_source?: string;
    finds_not_kept?: number;
    /** what the change did to what was found */
    says?: string | null;
  };
}

/** POST /api/v1/receivers/{id}/set-aside (control token): Set a receiver aside for another program, or take it back. Refusal codes: bad_request, terms */
export interface SetAside {
  params: {
    id: string;
  };
  body: {
    /** true: Wavescribe lets it go and opens it for nothing until it is taken back, a restart included; false: take it back */
    on: boolean;
  };
  answer: {
    receiver: {
      id: string;
      name?: string | null;
      /** the dongle's serial */
      serial: string;
      /** its saved place: where it is tuned while nothing has it elsewhere */
      center_mhz?: number;
      /** its own gain, saved */
      gain_db?: number | null;
      /** its gain through its upconverter, below 28.8 MHz, as you gave it there; null: capped as said */
      hf_gain_db?: number | null;
      /** the gain it runs at where it is tuned now */
      gain_in_use_db?: number;
      /** why the gain in use is lower than its own: through its upconverter, below 28.8 MHz, the band's measured gain, or a step down while it overloaded there (gain_lowered); null when it isn't */
      gain_capped?: string | null;
      /** through its upconverter, with no gain given there, it overloaded and stepped its gain down by itself, one step of its tuner's table a minute at most; until it is tuned elsewhere, its settings change, nothing uses it any more, or Wavescribe starts again */
      gain_lowered?: boolean;
      /** what it takes in now, [lo, hi] in MHz: where Hear it or a look has it for now included */
      span_mhz?: number[];
      /** what it takes in at its saved place, [lo, hi] in MHz; the same as span_mhz while it is there */
      saved_span_mhz?: number[];
      running: boolean;
      /** why it sends nothing now: unplugged, busy, stalled, failed */
      trouble?: string | null;
      covering?: Record<string, unknown> | null;
      /** kept running with no station, for its spectrum */
      monitoring?: boolean;
      /** where it can be tuned: medium wave and shortwave only on a receiver that reaches them, as librtlsdr says when it opens the dongle (an RTL-SDR Blog V4) */
      tuner_reach?: {
        /** its tuner as librtlsdr names it; null until the dongle has said */
        tuner: string | null;
        /** whether the dongle has said which tuner it has (taken as an R820T until then) */
        known: boolean;
        /** whether it reaches medium wave and shortwave, below 28.8 MHz */
        hf: boolean;
        /** [lo, hi] in MHz, lowest first: a window lies on one, never across two (a V4's switch at 28.8 MHz, a tuner's gap) */
        paths_mhz: number[][];
      };
      antenna?: string | null;
      origin?: "page" | "file";
      stations?: Array<{
        id: string;
        name: string;
        mhz?: number;
        running?: boolean;
      }>;
      /** what it is for: look around, write stations, or both */
      role?: "look" | "stations" | "both";
      /** the role is the default, not one the person chose */
      role_default?: boolean;
      /** the role it has while it is the default: stations for one of several receivers that writes stations, else both */
      role_when_default?: "look" | "stations" | "both";
      /** its place in the order the page colours receivers in */
      colour_order?: number;
      /** set_aside while the person has set it aside for another program (POST /receivers/{id}/set-aside), else null */
      state?: string | null;
    };
    stopped: string[];
  };
}

/** POST /api/v1/receivers/{id}/role (control token): Say what a receiver is for: look around, write stations, or both. Refusal codes: not_found, bad_request */
export interface SetReceiverRole {
  params: {
    id: string;
  };
  body: {
    /** look, stations or both; null: back to the default */
    role: "look" | "stations" | "both" | null;
  };
  answer: {
    id: string;
    role: "look" | "stations" | "both";
    role_default: boolean;
    /** the role null goes back to */
    role_when_default: "look" | "stations" | "both";
    colour_order: string[];
  };
}

/** GET /api/v1/radio/receivers/{id}/check (control token): A receiver's last check of its setup, and what a check would do now. Refusal codes: not_found, bad_request */
export interface GetCheck {
  params: {
    id: string;
  };
  answer: {
    check: Record<string, unknown> | null;
    before: {
      /** the stations it stops a while */
      pauses: string[];
      /** about how long it takes */
      seconds: number;
      /** why it can't run now: code and error */
      refusal?: Record<string, unknown> | null;
    };
  };
}

/** POST /api/v1/radio/receivers/{id}/check (control token): Check a receiver's setup: its stations stop for a few seconds and start again. Refusal codes: not_found, paused, looking, scanning, hearing, live, terms */
export interface CheckReceiver {
  params: {
    id: string;
  };
  answer: {
    check: Record<string, unknown>;
  };
}

/** DELETE /api/v1/radio/receivers/{id}/check (control token): Stop a receiver's check; its stations start again. Refusal codes: not_found */
export interface CancelCheck {
  params: {
    id: string;
  };
  answer: {
    check: Record<string, unknown> | null;
  };
}

/** GET /api/v1/radio/events (control token): What happened on the radio, by band: found, caught, alerts, a receiver's trouble; the last hours, at most a week. Refusal codes: bad_request */
export interface RadioEvents {
  query?: {
    /** this far back (1 by default; at most 168) */
    hours?: number;
    /** from this time (seconds since 1970) */
    since?: number;
    /** to this time (now by default); at most a week after since */
    until?: number;
  };
  answer: {
    /** from (seconds since 1970) */
    since: number;
    /** to */
    until: number;
    /** events of one kind at one place closer than this are one; 0: none merged */
    bucket_s: number;
    bands: Array<{
      /** the band's id */
      band: string;
      lo_hz: number;
      hi_hz: number;
      /** the band's kind of radio */
      privacy: string;
      /** how many of each kind */
      counts: Record<string, number>;
      events: Array<{
        /** writing, seen, said, overload, gain_lowered, caught or alert */
        kind: string;
        /** from (seconds since 1970) */
        t_start: number;
        /** to */
        t_end: number;
        /** how many it stands for */
        count: number;
        freq_hz: number;
        /** the band's id; null outside every band */
        band: string | null;
        /** the kind of radio there */
        privacy: string | null;
        /** caught and alert: the catch's or the alert's id, where it is still one */
        id?: number;
        /** writing, caught and alert: the station's id */
        station?: string | null;
        /** writing, seen, overload and gain_lowered: the receiver's id */
        receiver?: string | null;
        /** writing: listened to, nothing written */
        listen_only?: boolean;
        /** seen and said: wide, narrow or am */
        shape?: string | null;
        /** overload: the worst share of samples clipped */
        clipped?: number | null;
        /** caught: whether a voice was heard */
        voice?: boolean | null;
        /** alert: how serious */
        severity?: string;
        /** gain_lowered: the gain it stepped down to, in dB */
        gain_db?: number;
        /** overload and gain_lowered: the receiver's window, from */
        lo_hz?: number;
        /** overload and gain_lowered: to */
        hi_hz?: number;
      }>;
    }>;
    /** a receiver's trouble */
    receivers: Array<{
      kind: "unplugged" | "busy" | "stalled" | "failed";
      t_start: number;
      t_end: number;
      /** the receiver's id */
      receiver: string;
    }>;
    /** outside every known band */
    elsewhere: Array<{
      /** writing, seen, said, overload, gain_lowered, caught or alert */
      kind: string;
      /** from (seconds since 1970) */
      t_start: number;
      /** to */
      t_end: number;
      /** how many it stands for */
      count: number;
      freq_hz: number;
      /** the band's id; null outside every band */
      band: string | null;
      /** the kind of radio there */
      privacy: string | null;
      /** caught and alert: the catch's or the alert's id, where it is still one */
      id?: number;
      /** writing, caught and alert: the station's id */
      station?: string | null;
      /** writing, seen, overload and gain_lowered: the receiver's id */
      receiver?: string | null;
      /** writing: listened to, nothing written */
      listen_only?: boolean;
      /** seen and said: wide, narrow or am */
      shape?: string | null;
      /** overload: the worst share of samples clipped */
      clipped?: number | null;
      /** caught: whether a voice was heard */
      voice?: boolean | null;
      /** alert: how serious */
      severity?: string;
      /** gain_lowered: the gain it stepped down to, in dB */
      gain_db?: number;
      /** overload and gain_lowered: the receiver's window, from */
      lo_hz?: number;
      /** overload and gain_lowered: to */
      hi_hz?: number;
    }>;
    /** more happened than one answer lists: the newest are kept */
    truncated?: boolean;
    /** the kinds of radio shown from this run only */
    memory_only?: string[];
  };
}

/** GET /api/v1/radio/moment (control token): How a moment's listening asked for goes, and what it heard. Refusal codes: not_given */
export interface GetMoment {
  query: {
    /** the frequency asked for (MHz) */
    mhz: number;
  };
  answer: {
    /** a moment's listening asked for at a frequency, as it goes */
    moment: {
      /** the frequency asked for, in MHz */
      mhz: number;
      /** the receiver whose window it is heard through, as the ask found it */
      receiver: string | null;
      /** waiting (for the receiver's next chance, within seconds), listening, heard, missed (not heard within two minutes: ask again), taken_back (listening to its kind was taken back before it was heard: confirm it to ask again), or none (nothing asked there) */
      state: "waiting" | "listening" | "heard" | "missed" | "taken_back" | "none";
      /** how it stands, or what it heard, in the person's words */
      words: string | null;
      /** once heard: whether someone spoke */
      speech: boolean | null;
      /** once heard: whether music played */
      music: boolean | null;
      /** once heard: the language the speech sounds like, a guess, never the station's */
      sounds_like: string | null;
      /** the language of what it heard is still being told: read again for it */
      telling: boolean;
      /** once speech was heard and it isn't one of your stations: what adding it offers, never done by itself */
      offer: {
        /** the language it sounds like; null: none, so ask which */
        language: string | null;
        words: string;
      } | null;
    };
  };
}

/** POST /api/v1/radio/moment (control token): Listen to a signal for a moment and say what it is. Refusal codes: acknowledge, not_given, digital, ssb, no_sound, cant_hear, not_covered, busy, paused, terms */
export interface AskMoment {
  body: {
    /** a frequency in MHz */
    mhz: number;
  };
  answer: {
    /** a moment's listening asked for at a frequency, as it goes */
    moment: {
      /** the frequency asked for, in MHz */
      mhz: number;
      /** the receiver whose window it is heard through, as the ask found it */
      receiver: string | null;
      /** waiting (for the receiver's next chance, within seconds), listening, heard, missed (not heard within two minutes: ask again), taken_back (listening to its kind was taken back before it was heard: confirm it to ask again), or none (nothing asked there) */
      state: "waiting" | "listening" | "heard" | "missed" | "taken_back" | "none";
      /** how it stands, or what it heard, in the person's words */
      words: string | null;
      /** once heard: whether someone spoke */
      speech: boolean | null;
      /** once heard: whether music played */
      music: boolean | null;
      /** once heard: the language the speech sounds like, a guess, never the station's */
      sounds_like: string | null;
      /** the language of what it heard is still being told: read again for it */
      telling: boolean;
      /** once speech was heard and it isn't one of your stations: what adding it offers, never done by itself */
      offer: {
        /** the language it sounds like; null: none, so ask which */
        language: string | null;
        words: string;
      } | null;
    };
  };
}

/** GET /api/v1/receivers/{id}/closeup (control token): A close look at part of a running receiver's window: fine power bins, worked out from what it takes in while asked. Refusal codes: bad_request, not_found, closed, outside_window, not_given, terms */
export interface GetCloseup {
  params: {
    id: string;
  };
  query: {
    /** from (MHz), inside the receiver's window */
    lo: number;
    /** to (MHz) */
    hi: number;
    /** only lines after this time (a row's first item) */
    since?: number;
    /** slots in a line (default 1024) */
    bins?: number;
  };
  answer: {
    /** the receiver's id */
    receiver: string;
    /** where the receiver is tuned */
    center_hz?: number;
    /** how wide its window is, in Hz */
    sample_rate?: number;
    /** the lowest frequency of the part given */
    lo_hz: number;
    /** the highest */
    hi_hz: number;
    /** each line's slots: as many as asked, or fewer on a narrow part, where a slot is never finer than the spectrum resolves there (about 12 Hz at best): 1024 asked over 15 kHz on a 2.4 MS/s receiver come as 819 of 18.3 Hz */
    bins: number;
    /** each slot's width */
    bin_hz: number;
    /** a row's byte 0, in dB against full scale */
    floor_db: number;
    /** what each byte up adds */
    step_db: number;
    /** its lines, oldest first, each [time, base64 bytes], a byte for each equal slot, lowest frequency first: level = floor_db + byte * step_db; 255 is no value (no reading there, or a kind of radio this token may not be given) */
    rows: unknown[][];
  };
}

/** GET /api/v1/rds (read token): What each running FM station sends about itself (RDS): name, programme type, traffic flags, radiotext and the rest */
export interface ListRds {
  answer: {
    stations: Array<{
      station: string;
      rds: {
        /** programme identification, 4 hex digits: the same on every frequency of a programme */
        pi: string | null;
        /** the station's name, up to 8 characters */
        ps: string | null;
        /** programme type, 0 to 31 */
        pty?: number | null;
        /** the programme type, named as in Europe's table (North America numbers them differently) */
        pty_name?: string | null;
        /** programme type name: the station's own word for what is on, up to 8 characters */
        ptyn?: string | null;
        /** the station carries traffic announcements */
        tp: boolean;
        /** a traffic announcement is on now */
        ta: boolean;
        /** music or speech, as the station flags what it sends now */
        ms?: string | null;
        /** the station flags its sound as stereo */
        stereo?: boolean | null;
        /** radiotext: what's on, a headline, up to 64 characters */
        rt?: string | null;
        /** RadioText Plus: parts of the radiotext by what they are (item.title, item.artist, programme.now…) */
        rt_plus?: Record<string, string>;
        /** other frequencies with the same programme, MHz */
        af?: number[];
        /** extended country code, 2 hex digits: with the PI's first digit, the country */
        ecc?: string | null;
        /** the station's clock, UTC, to the minute (ISO 8601): its claim only */
        ct?: string | null;
        /** the station's local time offset from UTC, minutes */
        ct_offset_min?: number | null;
        /** RDS groups taken from this station since its decoder started */
        groups?: number;
        /** each field → when it was last confirmed, in seconds since 1970 */
        seen: Record<string, number>;
      };
    }>;
    /** always true: a station's name and text can be anything anyone on the air sends */
    untrusted: boolean;
  };
}

/** GET /api/v1/stations/{id}/rds (read token): What one station sends about itself (RDS). Refusal codes: not_found */
export interface GetStationRds {
  params: {
    id: string;
  };
  answer: {
    station: string;
    rds: {
      /** programme identification, 4 hex digits: the same on every frequency of a programme */
      pi: string | null;
      /** the station's name, up to 8 characters */
      ps: string | null;
      /** programme type, 0 to 31 */
      pty?: number | null;
      /** the programme type, named as in Europe's table (North America numbers them differently) */
      pty_name?: string | null;
      /** programme type name: the station's own word for what is on, up to 8 characters */
      ptyn?: string | null;
      /** the station carries traffic announcements */
      tp: boolean;
      /** a traffic announcement is on now */
      ta: boolean;
      /** music or speech, as the station flags what it sends now */
      ms?: string | null;
      /** the station flags its sound as stereo */
      stereo?: boolean | null;
      /** radiotext: what's on, a headline, up to 64 characters */
      rt?: string | null;
      /** RadioText Plus: parts of the radiotext by what they are (item.title, item.artist, programme.now…) */
      rt_plus?: Record<string, string>;
      /** other frequencies with the same programme, MHz */
      af?: number[];
      /** extended country code, 2 hex digits: with the PI's first digit, the country */
      ecc?: string | null;
      /** the station's clock, UTC, to the minute (ISO 8601): its claim only */
      ct?: string | null;
      /** the station's local time offset from UTC, minutes */
      ct_offset_min?: number | null;
      /** RDS groups taken from this station since its decoder started */
      groups?: number;
      /** each field → when it was last confirmed, in seconds since 1970 */
      seen: Record<string, number>;
    } | null;
    /** always true: a station's name and text can be anything anyone on the air sends */
    untrusted: boolean;
  };
}

/** GET /api/v1/rds/changes (read token): What the stations' RDS said as it changed: a new name, programme type, traffic announcement, radiotext */
export interface ListRdsChanges {
  query?: {
    /** only the changes after this one (its id); 0, the default, from the oldest kept */
    after?: number;
    /** only these stations (ids, comma-separated) */
    stations?: string[];
    /** at most this many (default 100) */
    limit?: number;
  };
  answer: {
    changes: Array<{
      /** the change's number: after= goes on from it */
      id: number;
      station: string;
      /** when it was seen, in seconds since 1970 */
      time: number;
      /** each field that changed, with its new value (as in an RDS object; pty with pty_name) */
      changed: Record<string, unknown>;
    }>;
    /** the latest change's id: after= this to get only what comes next */
    latest: number;
    /** always true: a station's name and text can be anything anyone on the air sends */
    untrusted: boolean;
  };
}

/** GET /api/v1/node (read token): This Wavescribe: its name, id and public address, and where it listens */
export interface GetNode {
  answer: {
    name: string;
    url?: string | null;
    id?: string;
    settings?: Record<string, unknown>;
    lan?: boolean;
    port?: number | null;
    tokens_required?: boolean;
    mac_app?: boolean;
  };
}

/** POST /api/v1/node (admin token): Name this Wavescribe, and give the address other machines reach its page at */
export interface SetNode {
  body?: {
    name?: string | null;
    /** https://…, used in links in alerts */
    public_url?: string | null;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/retention (admin token): How long what is heard is kept: text and audio, in days ("keep": text with no age limit; "never": no speech audio). Refusal codes: no_store, audio_off */
export interface SetRetention {
  body?: {
    /** days text is kept (more than 0), or "keep": no age limit; 0 is refused: say "keep"; null or left out: as it is */
    text_days?: number | string | null;
    /** days speech audio is kept (more than 0), or "never": speech audio is not recorded; 0 is refused: say "never"; null or left out: as it is */
    audio_days?: number | string | null;
    /** the most audio kept, in GB as Finder counts them (more than 0; 0 is refused: say "never" for audio_days) */
    audio_max_gb?: number | null;
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/home-language (read token): The home's languages: what every station that names none is translated into */
export interface GetHomeLanguage {
  answer: {
    state: "unset" | "none" | "set";
    translate_to: string[];
    source?: "page" | "file" | null;
  };
}

/** POST /api/v1/home-language (admin token): Choose the home's languages ([] for the original words only). Refusal codes: bad_language, stopping */
export interface SetHomeLanguage {
  body: {
    translate_to: string[];
  };
  answer: {
    state: "unset" | "none" | "set";
    translate_to: string[];
    source?: "page" | "file" | null;
  };
}

/** GET /api/v1/models (read token): The models: each job's chain, what is downloaded, licences and downloads */
export interface ListModels {
  answer: Record<string, unknown>;
}

/** GET /api/v1/models/plan (read token): What to download for what you want on this Mac, job by job; downloads nothing */
export interface PlanModels {
  query: {
    /** read (written down), translate (also translated), or assist (also summaries and answers) */
    want: "read" | "translate" | "assist";
    /** the languages spoken, comma-separated (auto: detected) */
    languages: string;
    /** the languages to translate into, comma-separated */
    into?: string;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/models/chain (admin token): The order a job tries its models in. Refusal codes: stopping */
export interface SetModelChain {
  body: {
    capability: "asr" | "translate" | "vad" | "gate";
    ids: string[];
  };
  answer: {
    ok: boolean;
  };
}

/** POST /api/v1/models/{id}/fetch (admin token): Download a model from where its makers publish it. Refusal codes: not_found, licence, no_room, terms */
export interface FetchModel {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/models/{id}/stop (admin token): Stop a download; what it finished is kept for the next. Refusal codes: not_found, not_downloading */
export interface StopModelFetch {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/models/{id}/remove (read token): What removing a model would free, and why it can't be removed now. Refusal codes: not_found, own_model */
export interface GetModelRemoval {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/models/{id}/remove (admin token): Remove a downloaded model from this Mac. Refusal codes: not_found, in_use, downloading, not_installed, own_model */
export interface RemoveModel {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/guides/videos (read token): The short videos for each screen this version lists, which are on this Mac, and their download; nothing is fetched to list them */
export interface ListGuideVideos {
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/guides/videos (admin token): Remove the downloaded screen videos, never those that come with Wavescribe. Refusal codes: downloading */
export interface RemoveGuideVideos {
  answer: Record<string, unknown>;
}

/** POST /api/v1/guides/videos/download (admin token): Download the screen videos not on this Mac, as one download, from where the list that comes with this version says. Refusal codes: not_listed, no_room, terms */
export interface DownloadGuideVideos {
  answer: Record<string, unknown>;
}

/** POST /api/v1/guides/videos/stop (admin token): Stop the screen videos' download; what it finished is kept for the next. Refusal codes: not_downloading */
export interface StopGuideVideos {
  answer: Record<string, unknown>;
}

/** POST /api/v1/models/{id}/accept (admin token): Accept a model's licence, as the person whose Mac this is. Refusal codes: not_found */
export interface AcceptModelLicence {
  params: {
    id: string;
  };
  body: {
    /** the licence's id, as the model lists it: what is accepted */
    license: string;
    /** for a restricted model: it is used for no commercial purpose */
    non_commercial?: boolean;
  };
  answer: {
    ok: boolean;
  };
}

/** GET /api/v1/recheck (read token): Whisper's second listen to lines heard in another language: on or off, and how */
export interface GetRecheck {
  answer: Record<string, unknown>;
}

/** POST /api/v1/recheck (admin token): Switch Whisper's second listen on or off; off, Whisper isn't loaded for it. Refusal codes: bad_body */
export interface SetRecheck {
  body: {
    on: boolean;
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/catalog/models (control token): Search the model hub for more models of a job (reaches the network). Refusal codes: terms */
export interface SearchModelCatalog {
  query?: {
    /** words to look for */
    q?: string;
    /** the job (default asr) */
    capability?: "asr" | "translate";
  };
  answer: {
    results: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/catalog/models (admin token): Add a model a search found to its job's chain, pinned to its revision. Refusal codes: terms */
export interface AddCatalogModel {
  body: {
    /** a search result, as found */
    model: Record<string, unknown>;
    capability: "asr" | "translate";
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/rules (read token): The alert rules, and how alerts are delivered */
export interface ListRules {
  answer: Record<string, unknown>;
}

/** POST /api/v1/rules (admin token): Add or change an alert rule (keyword, or written for the model) */
export interface SaveRule {
  body: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/rules/{id} (admin token): Delete an alert rule; alerts it raised stay */
export interface DeleteRule {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/rules/{id}/enable (admin token): Switch an alert rule on or off */
export interface EnableRule {
  params: {
    id: string;
  };
  body?: {
    on?: boolean;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/rules/{id}/mute (admin token): Mute a rule for an hour, until tomorrow or until switched back on (for: null). Refusal codes: not_found */
export interface MuteRule {
  params: {
    id: string;
  };
  body: {
    for: "hour" | "tomorrow" | "until_unmuted" | null;
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/rules/try (read token): The rules a text would match, without an alert. Refusal codes: no_language */
export interface TryRules {
  body: {
    text: string;
    /** BCP-47 */
    language: string;
    station?: string;
  };
  answer: {
    hits: Array<Record<string, unknown>>;
  };
}

/** POST /api/v1/rules/suggest (control token): Words to add to a rule, in other languages, written by the local model */
export interface SuggestRuleTerms {
  body: {
    /** the rule's words; the first 30 are used */
    terms: string[];
    /** BCP-47; the first 12 different ones are used */
    languages?: string[];
  };
  answer: Record<string, unknown>;
}

/** POST /api/v1/alerts/settings (admin token): How alerts are delivered: notifications, speech, the sound, by severity */
export interface SetAlertDelivery {
  body?: {
    delivery?: Record<string, unknown>;
    actions?: Record<string, unknown>;
    speak?: Record<string, unknown>;
    sound?: "valve" | "wood" | "system" | "none";
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/digest/schedule (read token): Digests on a schedule: what is set, whether they run, when the next comes */
export interface GetDigestSchedule {
  answer: Record<string, unknown>;
}

/** POST /api/v1/digest/schedule (admin token): Set when digests are written */
export interface SetDigestSchedule {
  body?: {
    every_minutes?: number;
    enabled?: boolean;
  };
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/digest/schedule (admin token): Forget the schedule set here: alerts.toml's, if any, runs again */
export interface ResetDigestSchedule {
  answer: Record<string, unknown>;
}

/** GET /api/v1/outputs (admin token): Outputs and webhooks, with how each last went (a URL can hold a secret) */
export interface ListOutputs {
  answer: Record<string, unknown>;
}

/** POST /api/v1/outputs (admin token): Add an output or webhook (no id: Wavescribe makes its id from its name, and refuses one an output has), or change one (its id) */
export interface SaveOutput {
  body?: {
    /** the output to change; left out for a new one, whose id is made from its name (409 when an output has that id: its secrets stay) */
    id?: string;
    /** what the person calls it; a new one's id is made from it */
    name?: string;
    /** header name -> value, sent with each push */
    headers?: Record<string, string>;
  };
  answer: Record<string, unknown>;
}

/** DELETE /api/v1/outputs/{id} (admin token): Delete an output */
export interface DeleteOutput {
  params: {
    id: string;
  };
  answer: {
    ok: boolean;
  };
}

/** POST /api/v1/outputs/{id}/test (admin token): Send an output a test event now. Refusal codes: terms */
export interface TestOutput {
  params: {
    id: string;
  };
  answer: Record<string, unknown>;
}

/** GET /api/v1/deliveries (admin token): What the outputs sent lately, and how it went */
export interface ListDeliveries {
  query?: {
    /** only this output */
    output?: string;
  };
  answer: {
    deliveries: Array<Record<string, unknown>>;
  };
}

/** GET /api/v1/tokens (admin token): The tokens made, without their secrets */
export interface ListTokens {
  answer: {
    tokens: Array<{
      id: string;
      label?: string;
      scopes: string[];
      created?: number;
      all_kept?: boolean;
      remote?: boolean;
    }>;
  };
}

/** POST /api/v1/tokens (admin token): Make a read, control or push token, never wider than the one asking: an admin token only by the person on the Wavescribe machine, one used from other machines by them or by a token that is one itself; shown once. Refusal codes: scope */
export interface MakeToken {
  body?: {
    label?: string;
    scopes?: Array<"read" | "push" | "control" | "admin">;
    all_kept?: boolean;
    remote?: boolean;
  };
  answer: {
    id: string;
    /** the secret, shown only now */
    token: string;
    label?: string;
    scopes: string[];
    created?: number;
    all_kept?: boolean;
    remote?: boolean;
    note?: string;
  };
}

/** DELETE /api/v1/tokens/{id} (admin token): Revoke a token now: its streams end. Refusal codes: not_found, scope */
export interface RevokeToken {
  params: {
    id: string;
  };
  answer: {
    ok: boolean;
  };
}

/** GET /api/v1/terms (read token): The terms of use: their text, version and sha256, and whether they are accepted */
export interface GetTerms {
  answer: {
    /** false: this install has no terms to show (install it again) */
    available: boolean;
    /** the version line's (`Version 1 · …`) */
    version?: string;
    /** of the text as shown: what accepting names */
    sha256?: string;
    title?: string;
    /** the text */
    markdown?: string;
    sections?: Array<Record<string, unknown>>;
    heading?: string;
    /** the three lines shown above the text */
    summary?: string[];
    question?: string;
    what_changed?: string[] | null;
    /** the text here now is accepted */
    accepted: boolean;
    /** an older text was accepted, not this one; stations that are already running keep running */
    changed: boolean;
    /** when, in seconds since 1970 */
    accepted_at?: number | null;
    /** where it was accepted: page, cli, env or api */
    via?: string | null;
    accepted_previous?: {
      version: string;
      at: number;
    } | null;
    /** what waits: receiver, station, listen, download, assistant, send */
    gates: string[];
    /** whether anything waits for them */
    required: boolean;
  };
}

/** POST /api/v1/terms/accept (admin token): Accept the terms of use, the person's own decision: the version and sha256 of the text they were shown. Refusal codes: terms_changed, no_terms, scope */
export interface AcceptTerms {
  body: {
    version: string;
    sha256: string;
    /** how the person accepted, said only with this machine's control key and no token, as the `terms` command sends them: `cli` (at the Terminal) or `env` (WAVESCRIBE_ACCEPT_TERMS=1) */
    via?: "cli" | "env";
  };
  answer: {
    /** false: this install has no terms to show (install it again) */
    available: boolean;
    /** the version line's (`Version 1 · …`) */
    version?: string;
    /** of the text as shown: what accepting names */
    sha256?: string;
    title?: string;
    /** the text */
    markdown?: string;
    sections?: Array<Record<string, unknown>>;
    heading?: string;
    /** the three lines shown above the text */
    summary?: string[];
    question?: string;
    what_changed?: string[] | null;
    /** the text here now is accepted */
    accepted: boolean;
    /** an older text was accepted, not this one; stations that are already running keep running */
    changed: boolean;
    /** when, in seconds since 1970 */
    accepted_at?: number | null;
    /** where it was accepted: page, cli, env or api */
    via?: string | null;
    accepted_previous?: {
      version: string;
      at: number;
    } | null;
    /** what waits: receiver, station, listen, download, assistant, send */
    gates: string[];
    /** whether anything waits for them */
    required: boolean;
  };
}

/** GET /api/v1/radio/hand (control token): Each receiver as the hand tuner has it */
export interface ListHandTuned {
  answer: {
    receivers: Array<{
      /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
      spectrum?: {
        /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
        db?: Array<number | null>;
      } | null;
      band?: {
        id: string;
        name: string;
        start_mhz: number;
        stop_mhz: number;
        /** wfm, nfm or am; null for a digital band, which gives only noise */
        mode: string | null;
        /** its kind of radio: broadcast, amateur, utility, private or digital */
        privacy: string;
        /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
        tunable: boolean;
        /** the receivers here that reach all of it, by id */
        tunable_by?: string[];
        /** why no receiver here reaches it, and what kind would; null when one does */
        reach_note?: string | null;
        /** why a scan offers nothing found there yet (medium wave); null elsewhere */
        finds_note?: string | null;
        /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
        auto_note?: string | null;
        /** ssb where voice there is mostly single sideband */
        voice?: "ssb" | null;
        /** a measured starting point for a receiver's gain there, in dB */
        gain_db?: number | null;
        /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
        note?: string | null;
        /** the step through it, in kHz; null where it has none of its own */
        step_khz: number | null;
        /** a channel's width there, in kHz; null: the mode's usual */
        channel_khz: number | null;
        /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
        channels_mhz: number[];
        /** the regions whose band plan has it */
        regions: string[];
      } | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
    }>;
  };
}

/** GET /api/v1/radio/hand/{id} (control token): How a receiver tuned by hand stands, with its spectrum; asking keeps it tuned. Refusal codes: not_found */
export interface GetHandTuned {
  params: {
    id: string;
  };
  query?: {
    /** the spectrum from this frequency, in MHz */
    lo?: number;
    /** the spectrum to this frequency, in MHz */
    hi?: number;
  };
  answer: {
    /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
    spectrum?: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
    } | null;
    band?: {
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    } | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
  };
}

/** POST /api/v1/radio/hand/{id} (control token): Tune a receiver to a frequency by hand; a frequency outside what it hears now moves it, stopping its stations. Refusal codes: acknowledge, not_found, paused, set_aside, scanning, looking, closed, band, bad_frequency, out_of_band, not_reached, bad_mode, bad_channel, not_given, terms */
export interface TuneByHand {
  params: {
    id: string;
  };
  body: {
    /** a frequency in MHz */
    mhz: number;
    /** wfm, nfm or am (the band's own by default) */
    mode?: string;
    /** a fixed squelch level in dBFS (-99: open); null, automatic; left out, the band's: open on medium wave, shortwave broadcasting, single-sideband and digital bands, else automatic */
    squelch_db?: number | null;
    channel_khz?: number;
    /** the receiver's gain, above 0 dB */
    gain_db?: number;
    /** yes to stopping its stations when the frequency is outside what it hears now */
    pause?: boolean;
  };
  answer: {
    /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
    spectrum?: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
    } | null;
    band?: {
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    } | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
  };
}

/** DELETE /api/v1/radio/hand/{id} (control token): Let a receiver tuned by hand go: what it stopped starts again. Refusal codes: not_found */
export interface StopTuningByHand {
  params: {
    id: string;
  };
  answer: {
    /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
    spectrum?: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
    } | null;
    band?: {
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    } | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
  };
}

/** POST /api/v1/radio/hand/{id}/scan (control token): Scan channels in what a receiver tuned by hand hears, stopping where someone talks. Refusal codes: acknowledge, not_found, paused, set_aside, scanning, looking, closed, band, bad_frequency, out_of_band, not_reached, bad_mode, bad_channel, not_given, terms */
export interface ScanByHand {
  params: {
    id: string;
  };
  body: {
    freqs_mhz: number[];
    /** nfm or am */
    mode?: string;
    channel_khz?: number;
    threshold_db?: number;
    hold_s?: number;
  };
  answer: {
    /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
    spectrum?: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
    } | null;
    band?: {
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    } | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
  };
}

/** DELETE /api/v1/radio/hand/{id}/scan (control token): End the scan; the receiver stays on the channel it is on. Refusal codes: not_found */
export interface StopScanByHand {
  params: {
    id: string;
  };
  answer: {
    /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
    spectrum?: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
    } | null;
    band?: {
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    } | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
  };
}

/** POST /api/v1/radio/hand/{id}/lockout (control token): Skip, or stop skipping, a channel of the scan by hand. Refusal codes: not_found, closed, not_given */
export interface SkipHandChannel {
  params: {
    id: string;
  };
  body: {
    /** a frequency in MHz */
    mhz: number;
    /** true (the default) to skip it */
    on?: boolean;
  };
  answer: {
    /** its power from start_hz to stop_hz (db), and the floor (noise_db). Where a slot reaches a kind of radio this token may not be given, its level is null, and the floor is left out; where the receiver's window is left out, so is where the picture reaches (start_hz, stop_hz), and no level has a value */
    spectrum?: {
      /** the level of each equal slot in dB, lowest frequency first; null where it has no value: no reading there, or a kind of radio this token may not be given */
      db?: Array<number | null>;
    } | null;
    band?: {
      id: string;
      name: string;
      start_mhz: number;
      stop_mhz: number;
      /** wfm, nfm or am; null for a digital band, which gives only noise */
      mode: string | null;
      /** its kind of radio: broadcast, amateur, utility, private or digital */
      privacy: string;
      /** some receiver here reaches all of it (with no receiver here: one taken to be an R820T would) */
      tunable: boolean;
      /** the receivers here that reach all of it, by id */
      tunable_by?: string[];
      /** why no receiver here reaches it, and what kind would; null when one does */
      reach_note?: string | null;
      /** why a scan offers nothing found there yet (medium wave); null elsewhere */
      finds_note?: string | null;
      /** below 30 MHz: what leaving a station's language to be detected does; null elsewhere */
      auto_note?: string | null;
      /** ssb where voice there is mostly single sideband */
      voice?: "ssb" | null;
      /** a measured starting point for a receiver's gain there, in dB */
      gain_db?: number | null;
      /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
      note?: string | null;
      /** the step through it, in kHz; null where it has none of its own */
      step_khz: number | null;
      /** a channel's width there, in kHz; null: the mode's usual */
      channel_khz: number | null;
      /** its channels where it has a fixed list (PMR446, marine), in MHz; else empty */
      channels_mhz: number[];
      /** the regions whose band plan has it */
      regions: string[];
    } | null;
    /** what a listener there should know first: voices sent as single sideband, which can't be turned into speech yet, so a garbled hiss, not words */
    note?: string | null;
  };
}

/** POST /api/v1/radio/hand/{id}/station (control token): Add what a receiver is tuned to by hand as one of your stations. Refusal codes: acknowledge, retune, not_found, closed, language, not_given, stopping, terms */
export interface AddTunedStation {
  params: {
    id: string;
  };
  body?: {
    name?: string;
    /** BCP-47, or auto */
    language?: string;
    /** with language auto: those it may be */
    languages?: string[];
    translate_to?: string[];
    does?: "listen" | "transcribe" | "translate";
    /** yes to moving its receiver or changing its gain, when the answer asked (code retune) */
    retune?: boolean;
  };
  answer: {
    /** the receiver writing it now; null while it waits */
    receiver: {
      id: string;
      /** left out where the kind of radio there may not be given to this token */
      center_mhz?: number;
      /** it changed place for this */
      moved: boolean;
      /** only when it took a gain given by hand for the station: that gain */
      gain_db?: number;
      /** with gain_db: what it says, naming the other stations that run at that gain too */
      gain_words?: string;
    } | null;
    /** a receiver lent elsewhere kept as its place */
    loan_kept?: {
      receiver: string;
      /** the move's own answer, with undo */
      moved: Record<string, unknown>;
      stopped: string[];
      words: string;
    } | null;
  };
}

/** Every /api/v1 operation, by its path as the description writes it and its method. */
export interface V1 {
  "/api/v1/": { GET: ApiIndex };
  "/api/v1/status": { GET: GetStatus };
  "/api/v1/hello": { GET: GetHello };
  "/api/v1/notify/test": { POST: TestNotification };
  "/api/v1/notify/{id}/{answer}": { POST: AnswerNotification };
  "/api/v1/health": { GET: GetHealth };
  "/api/v1/stations": { GET: ListStations; POST: AddStation };
  "/api/v1/stations/{id}": { GET: GetStation; POST: UpdateStation; DELETE: DeleteStation };
  "/api/v1/stations/{id}/confirm": { POST: ConfirmStation };
  "/api/v1/stations/{id}/start": { POST: StartStation };
  "/api/v1/stations/{id}/stop": { POST: StopStation };
  "/api/v1/stop": { POST: StopServing };
  "/api/v1/pause": { POST: Pause };
  "/api/v1/resume": { POST: Resume };
  "/api/v1/utterances": { GET: ListUtterances };
  "/api/v1/utterances/days": { GET: ListDays };
  "/api/v1/search": { GET: Search };
  "/api/v1/alerts": { GET: ListAlerts };
  "/api/v1/alerts/{id}": { GET: GetAlert };
  "/api/v1/ask": { POST: Ask };
  "/api/v1/events": { GET: FollowEvents };
  "/api/v1/inputs": { GET: ListInputs };
  "/api/v1/inputs/{id}/test": { POST: TestInput };
  "/api/v1/stations/{id}/microphone": { POST: LetMicrophoneOut };
  "/api/v1/digest": { POST: MakeDigest };
  "/api/v1/digest/{id}/cancel": { POST: CancelDigest };
  "/api/v1/digests": { GET: ListDigests };
  "/api/v1/digests/{id}": { GET: GetDigest };
  "/api/v1/digest/speak": { POST: SpeakDigest };
  "/api/v1/digest/speech/stop": { POST: StopDigestSpeech };
  "/api/v1/probe": { POST: CheckAddress };
  "/api/v1/remote/probe": { POST: ListRemoteStations };
  "/api/v1/playlist": { POST: ReadPlaylist };
  "/api/v1/catalog/stations": { GET: SearchStationCatalog };
  "/api/v1/catalog/stations/refresh": { POST: RefreshStationCatalog };
  "/api/v1/hear": { GET: ListTrials; POST: HearAddress };
  "/api/v1/hear/{id}": { GET: GetTrial; DELETE: StopTrial };
  "/api/v1/jobs": { GET: GetJobs };
  "/api/v1/jobs/{job}": { POST: SetJob };
  "/api/v1/jobs/{job}/test": { POST: TestJob };
  "/api/v1/programs/look": { POST: LookForPrograms };
  "/api/v1/jobs/{job}/key": { POST: SetJobKey; DELETE: ForgetJobKey };
  "/api/v1/online/{cls}": { POST: SetOnlineClass };
  "/api/v1/setup": { GET: GetSetup };
  "/api/v1/setup/steps/{id}": { POST: SetSetupStep };
  "/api/v1/setup/skip": { POST: SkipSetup };
  "/api/v1/setup/restart": { POST: RestartSetup };
  "/api/v1/setup/goals": { POST: SetSetupGoals };
  "/api/v1/setup/where": { GET: GetSetupWhere; POST: SetSetupWhere };
  "/api/v1/setup/languages": { GET: GetSetupLanguages; POST: SetSetupLanguages };
  "/api/v1/setup/jobs/{job}": { POST: SetSetupJob };
  "/api/v1/setup/kinds": { GET: GetSetupKinds };
  "/api/v1/setup/receivers": { GET: GetSetupReceivers };
  "/api/v1/setup/ready": { GET: GetSetupReady };
  "/api/v1/setup/downloads": { GET: GetSetupDownloads; POST: StartSetupDownloads; DELETE: StopSetupDownloads };
  "/api/v1/translate-later": { GET: ListLaterTranslations };
  "/api/v1/stations/{id}/translate-later": { POST: TranslateLater };
  "/api/v1/translate-later/{id}": { DELETE: CancelLaterTranslation };
  "/api/v1/openapi.json": { GET: GetOpenapi };
  "/api/v1/radio/plan": { GET: GetRadioPlan; POST: FollowRadioPlan };
  "/api/v1/receivers": { GET: ListReceivers; POST: AddReceiver };
  "/api/v1/receivers/{id}": { GET: GetReceiver; POST: UpdateReceiver; DELETE: DeleteReceiver };
  "/api/v1/receivers/{id}/move": { POST: MoveReceiver };
  "/api/v1/receivers/{id}/loan": { DELETE: SendReceiverBack };
  "/api/v1/receivers/{id}/loan/keep": { POST: KeepReceiverLoan };
  "/api/v1/receivers/{id}/undo": { POST: UndoMove };
  "/api/v1/receivers/{id}/monitor": { POST: MonitorReceiver };
  "/api/v1/receivers/{id}/spectrum": { GET: GetSpectrum };
  "/api/v1/receivers/{id}/waterfall": { GET: GetWaterfall };
  "/api/v1/radio": { GET: GetRadio };
  "/api/v1/radio/heard": { GET: ListHeard; DELETE: ForgetAllHeard };
  "/api/v1/radio/spurs": { GET: ListSpurs };
  "/api/v1/radio/achievements": { GET: ListAchievements };
  "/api/v1/radio/catches": { GET: ListCatches };
  "/api/v1/radio/scan": { GET: GetScan; POST: StartScan; DELETE: CancelScan };
  "/api/v1/radio/scans": { GET: GetScanPicture };
  "/api/v1/radio/look": { GET: GetLook; POST: StartLook; DELETE: CancelLook };
  "/api/v1/radio/look_around": { POST: ChooseLookAround };
  "/api/v1/radio/confirmations": { GET: ListRadioConfirmations };
  "/api/v1/radio/confirmations/{kind}/{act}": { POST: ConfirmRadioKind; DELETE: WithdrawRadioConfirmation };
  "/api/v1/radio/tune": { POST: Tune };
  "/api/v1/radio/ear": { GET: GetEar; POST: Hear; DELETE: StopHearing };
  "/api/v1/radio/ear/keep": { POST: KeepEarReceiver };
  "/api/v1/radio/ear/take": { GET: GetEarTake; POST: SetEarTake };
  "/api/v1/radio/ear/scan": { POST: HearWhoeverTalks; DELETE: StopWhoeverTalks };
  "/api/v1/radio/ear/scan/lockout": { POST: SkipChannel };
  "/api/v1/radio/marks": { GET: ListMarks };
  "/api/v1/radio/marks/{id}": { DELETE: ForgetMark };
  "/api/v1/radio/marks/{id}/ignore": { POST: IgnoreMark; DELETE: UnignoreMark };
  "/api/v1/radio/notes": { GET: ListNotes };
  "/api/v1/radio/notes/{freq}": { POST: NoteFrequency };
  "/api/v1/radio/found": { GET: ListFound; POST: SavePlace };
  "/api/v1/radio/found/{id}": { DELETE: ForgetFound };
  "/api/v1/radio/found/check": { POST: CheckFound };
  "/api/v1/radio/heard/{freq}": { POST: NameHeard; DELETE: ForgetHeard };
  "/api/v1/radio/antennas": { GET: ListAntennas; POST: AddAntenna };
  "/api/v1/radio/antenna_kinds": { GET: AntennaKinds };
  "/api/v1/radio/antenna_reach": { GET: AntennaReach };
  "/api/v1/radio/antennas/{id}": { POST: ChangeAntenna; DELETE: DeleteAntenna };
  "/api/v1/radio/policy/{cls}": { POST: SetPolicy };
  "/api/v1/radio/policy": { DELETE: ResetPolicies };
  "/api/v1/radio/region": { POST: SetRegion };
  "/api/v1/receivers/{id}/set-aside": { POST: SetAside };
  "/api/v1/receivers/{id}/role": { POST: SetReceiverRole };
  "/api/v1/radio/receivers/{id}/check": { GET: GetCheck; POST: CheckReceiver; DELETE: CancelCheck };
  "/api/v1/radio/events": { GET: RadioEvents };
  "/api/v1/radio/moment": { GET: GetMoment; POST: AskMoment };
  "/api/v1/receivers/{id}/closeup": { GET: GetCloseup };
  "/api/v1/rds": { GET: ListRds };
  "/api/v1/stations/{id}/rds": { GET: GetStationRds };
  "/api/v1/rds/changes": { GET: ListRdsChanges };
  "/api/v1/node": { GET: GetNode; POST: SetNode };
  "/api/v1/retention": { POST: SetRetention };
  "/api/v1/home-language": { GET: GetHomeLanguage; POST: SetHomeLanguage };
  "/api/v1/models": { GET: ListModels };
  "/api/v1/models/plan": { GET: PlanModels };
  "/api/v1/models/chain": { POST: SetModelChain };
  "/api/v1/models/{id}/fetch": { POST: FetchModel };
  "/api/v1/models/{id}/stop": { POST: StopModelFetch };
  "/api/v1/models/{id}/remove": { GET: GetModelRemoval; POST: RemoveModel };
  "/api/v1/guides/videos": { GET: ListGuideVideos; DELETE: RemoveGuideVideos };
  "/api/v1/guides/videos/download": { POST: DownloadGuideVideos };
  "/api/v1/guides/videos/stop": { POST: StopGuideVideos };
  "/api/v1/models/{id}/accept": { POST: AcceptModelLicence };
  "/api/v1/recheck": { GET: GetRecheck; POST: SetRecheck };
  "/api/v1/catalog/models": { GET: SearchModelCatalog; POST: AddCatalogModel };
  "/api/v1/rules": { GET: ListRules; POST: SaveRule };
  "/api/v1/rules/{id}": { DELETE: DeleteRule };
  "/api/v1/rules/{id}/enable": { POST: EnableRule };
  "/api/v1/rules/{id}/mute": { POST: MuteRule };
  "/api/v1/rules/try": { POST: TryRules };
  "/api/v1/rules/suggest": { POST: SuggestRuleTerms };
  "/api/v1/alerts/settings": { POST: SetAlertDelivery };
  "/api/v1/digest/schedule": { GET: GetDigestSchedule; POST: SetDigestSchedule; DELETE: ResetDigestSchedule };
  "/api/v1/outputs": { GET: ListOutputs; POST: SaveOutput };
  "/api/v1/outputs/{id}": { DELETE: DeleteOutput };
  "/api/v1/outputs/{id}/test": { POST: TestOutput };
  "/api/v1/deliveries": { GET: ListDeliveries };
  "/api/v1/tokens": { GET: ListTokens; POST: MakeToken };
  "/api/v1/tokens/{id}": { DELETE: RevokeToken };
  "/api/v1/terms": { GET: GetTerms };
  "/api/v1/terms/accept": { POST: AcceptTerms };
  "/api/v1/radio/hand": { GET: ListHandTuned };
  "/api/v1/radio/hand/{id}": { GET: GetHandTuned; POST: TuneByHand; DELETE: StopTuningByHand };
  "/api/v1/radio/hand/{id}/scan": { POST: ScanByHand; DELETE: StopScanByHand };
  "/api/v1/radio/hand/{id}/lockout": { POST: SkipHandChannel };
  "/api/v1/radio/hand/{id}/station": { POST: AddTunedStation };
}
