// A receiver's Details on My setup: everything technical about it, folded under one line, so its
// section stays as calm as its name, its tuner and its antenna. The parts are
// ReceiverParts.tsx's, laid out by use: what it is doing, its stations, where it is tuned, what
// the antenna picks up, its own signals; the width it takes in and its frequency correction wait
// behind Advanced.
import { useEffect, useState } from "react";
import { ActButton, Advanced, Button, ConfirmButton, Fold, act } from "../../components/ui";
import { waitsForTerms } from "../../lib/waitsForTerms";
import { type Any, ApiError, v1 } from "../../lib/http";
import { andWords } from "../../lib/words";
import { type Band, watchListensWords } from "../../manage/bands";
import type { Receiver } from "../../manage/dial";
import { ScanProgress } from "../../manage/Radio";
import { watchOf } from "../../manage/Receivers";
import { ignoredWords, parseMarks } from "../marks";
import { SCALE } from "./model";
import {
  AntennaTest,
  ApplyBar,
  AwayNotes,
  RemoveReceiver,
  Spectrum,
  StationsTable,
  StatusTags,
  TuningFields,
  WidthFields,
  learnOwnSignals,
  useTuning,
} from "./ReceiverParts";
import {
  ONE_SCAN,
  OWN_SIGNALS,
  learnRefusal,
  learningOn,
  learntWords,
  rxName,
  takesInWords,
} from "./receivers";

/** The steady carriers the receiver's window holds now and leaves unmarked, asked for while its
 * Details are open; null where the server has no marks or the receiver isn't running. */
function useSteady(id: string, on: boolean): number | null {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    if (!on) {
      setN(null);
      return;
    }
    let live = true;
    const ask = () =>
      v1("GET", "/api/v1/radio/marks", {
        query: { lo: SCALE[0], hi: SCALE[1], receiver: id },
      }).then(
        (b) => {
          if (live) setN(parseMarks(b).steadyIgnored);
        },
        () => {
          if (live) setN(null);
        },
      );
    ask();
    const every = setInterval(() => {
      if (!document.hidden) ask();
    }, 10_000);
    return () => {
      live = false;
      clearInterval(every);
    };
  }, [id, on]);
  return n;
}

/** Its own signals: what it has learnt, the steady carriers it leaves out now, and learning them
 * once, which takes the one scan slot: a refusal (a look or scan already running, its stations
 * running) is said in the server's words, with the pause where one helps. */
function OwnSignals({
  d,
  learnt,
  job,
  onJob,
  bands,
  open,
}: {
  d: Receiver;
  learnt: Any;
  job: Any;
  onJob: (j: Any) => void;
  bands: Band[];
  open: boolean;
}) {
  const [refused, setRefused] = useState<{ sentence: string; pause: string[] } | null>(null);
  const steady = useSteady(d.id, open && !!d.running);
  const ignored = steady ? ignoredWords(steady, 0) : null;
  const mine = learningOn(job, d.id) ? job : null;
  const busy = !!mine && !["done", "error"].includes(mine.phase);
  const start = async (pause = false) => {
    setRefused(null);
    try {
      onJob(await learnOwnSignals(d.id, pause));
    } catch (e) {
      if (waitsForTerms(e)) return;
      if (e instanceof ApiError) {
        setRefused(learnRefusal(e));
        return;
      }
      throw e;
    }
  };
  const words = learntWords(learnt);
  return (
    <>
      <p className="m-line">{words ? `Learnt signals: ${words}.` : "Learnt signals: none yet."}</p>
      {ignored?.text && (
        <p className="m-hint">
          {ignored.text} where it listens now. {ignored.title}
        </p>
      )}
      <p className="m-hint">
        {OWN_SIGNALS} {ONE_SCAN}
      </p>
      {mine && <ScanProgress job={mine} bands={bands} />}
      {refused && (
        <p className="m-line su-refused" role="status">
          {refused.sentence}
        </p>
      )}
      {!busy && (
        <div className="m-actions">
          {refused?.pause.length ? (
            <>
              <ActButton variant="primary" run={() => start(true)}>
                Pause {andWords(refused.pause)} and learn
              </ActButton>
              <Button variant="ghost" onClick={() => setRefused(null)}>
                Cancel
              </Button>
            </>
          ) : (
            <ConfirmButton
              variant="secondary"
              icon="antenna"
              confirm="The antenna is disconnected: learn"
              onConfirm={() => act(() => start())}
            >
              {learnt ? "Learn them again" : "Learn them once"}
            </ConfirmButton>
          )}
        </div>
      )}
    </>
  );
}

/** Its stations out of reach (said whether Details are open or not), and the Details fold. */
export function RxDetails({
  d,
  bands,
  reload,
  learnt,
  job,
  onJob,
}: {
  d: Receiver;
  bands: Band[];
  reload: () => Promise<void>;
  /** What it has learnt of its own signals (the radio view's `spurs` for its serial). */
  learnt: Any;
  /** The scan job, if any: learning takes it. */
  job: Any;
  onJob: (j: Any) => void;
}) {
  const t = useTuning(d, reload);
  // A watch hears its channels, not where the receiver is tuned: said beside what it takes in.
  const watch = watchOf(d);
  const name = rxName(d.id);
  return (
    <>
      <AwayNotes d={d} t={t} />
      <Fold
        id={`su-rx.${d.id}`}
        summary={
          <>
            Details<span className="sr-only"> of Receiver {name}</span>
          </>
        }
        className="su-details"
      >
        {(open) => (
          <div className="su-dt">
            <p className="su-dt-now">
              <span className="su-tags">
                <StatusTags d={d} />
              </span>
              <span>
                {takesInWords(d.span_mhz)}
                {watch != null ? ` Watching ${watchListensWords(watch, bands)}.` : ""}
              </span>
            </p>
            <p className="m-hint">
              Serial <span className="mono">{d.serial}</span>
            </p>

            <h5 className="su-dt-h">Its stations</h5>
            <StationsTable d={d} bands={bands} />

            <h5 className="su-dt-h">Where it is tuned</h5>
            <TuningFields d={d} t={t} />
            <Advanced
              id={`su-rx-${d.id}`}
              label={
                <>
                  Advanced<span className="sr-only"> settings of Receiver {name}</span>
                </>
              }
            >
              <WidthFields d={d} t={t} />
              <p className="m-hint">Apply, below, sends these with the centre and gain.</p>
            </Advanced>
            <ApplyBar t={t} />

            <h5 className="su-dt-h">What the antenna picks up</h5>
            <div className="m-actions su-dt-test">
              <AntennaTest d={d} reload={reload} />
            </div>
            {open && <Spectrum d={d} bands={bands} />}

            <h5 className="su-dt-h">Its own signals</h5>
            <OwnSignals d={d} learnt={learnt} job={job} onJob={onJob} bands={bands} open={open} />

            {d.origin === "page" && (
              <div className="m-actions su-dt-remove">
                <RemoveReceiver d={d} reload={reload} />
              </div>
            )}
          </div>
        )}
      </Fold>
    </>
  );
}
