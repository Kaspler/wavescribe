// My setup (#/radio/setup): the receivers, each one's tuner and antenna, the region whose band
// plan names the bands, and the scale lit where the chosen receiver's antenna hears. Pointing at
// an antenna in the picker relights the scale, with a thin line for what the receiver has now.
// Setting up receivers is here too, in its own pieces: a receiver plugged in and
// not used yet comes first, each receiver's tuning, stations, antenna test and own signals wait
// under its Details, and adding one by its serial number sits in a quiet line at the end.
import { useEffect, useState } from "react";
import { Segmented, Tag } from "../../components/ui";
import { EXPERIMENTAL } from "../../manage/bands";
import { type Any, v1 } from "../../lib/http";
import { usePoll } from "../../lib/poll";
import { forgetBandPlan } from "../../manage/bandplan";
import { REGION_WHY, RegionChoice, useRadio } from "../../manage/Radio";
import { FirstReceiver } from "../../manage/Receivers";
import { usbOf } from "../usb";
import { AddAnchor, AddLine, AddOffer } from "./Add";
import { setupOf, useCatalogue } from "./api";
import { LightSide } from "./Column";
import { CheckSetup } from "./Check";
import { RxDetails } from "./Details";
import { lengthUnsaid, type Range, SCALE, scaleOf, type Setup, tunerWords } from "./model";
import { type Preview, ReceiverAntenna, savedWords } from "./Picker";
import { addPlace, freshDongles, heldByRegion, isGone, rxEvery, rxName } from "./receivers";
import { useShownReceiver } from "./at";
import { GoneReceiver } from "./Gone";
import { YourAntennas } from "./Yours";
import { Strip } from "./Strip";
import { FirstVisit } from "../../help/FirstVisit";
import "../../manage/manage.css";
import "./setup.css";
import { rxColours } from "../words";

export default function MySetup() {
  // The radio view, polled, with the scan job learning takes.
  const { v, error, reload, job, setJob } = useRadio();
  const [setup, setSetup] = useState<Setup | null>(null);
  // Each receiver's tuning and state, and the USB receivers plugged in: the listing opens none, so
  // asking now and then costs a running station nothing, and one plugged in shows by itself;
  // often while no receiver is set up yet, so one plugged in shows within seconds.
  const { data: rv, reload: reloadRx } = usePoll(
    () => v1("GET", "/api/v1/receivers", { query: { scan: true } }) as Promise<Any>,
    rxEvery(setup ? setup.receivers.length : null),
  );
  // The radio stations a change of region holds at their earlier kind of radio.
  const { data: st, reload: reloadStations } = usePoll(() => v1("GET", "/api/v1/stations"), null);
  const cat = useCatalogue((v as Any)?.antenna_catalogue);
  useEffect(() => {
    if (v) setSetup(setupOf(v as Any, cat));
  }, [v, cat]);
  const [rx, setRx] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  useEffect(() => {
    document.title = "My setup · Wavescribe";
    return () => {
      document.title = "Wavescribe";
    };
  }, []);
  // #/radio/setup/add (the Mac app's Radio → Add a Receiver…): the address goes back to My setup,
  // so asking again works again, and adding a receiver comes into view, open.
  const [addAsk, setAddAsk] = useState(0);
  useEffect(() => {
    const take = () => {
      if (location.hash === "#/radio/setup/add") {
        location.replace("#/radio/setup");
        setAddAsk((n) => n + 1);
      }
    };
    take();
    addEventListener("hashchange", take);
    return () => removeEventListener("hashchange", take);
  }, []);
  // Opened at one receiver (Radio's receiver menu, or the lane of one not plugged in): shown, and
  // the focus on it.
  useShownReceiver(!!setup, (at) => {
    setRx(at);
    const el = document.getElementById(`su-rx-${at}`);
    if (el) {
      el.closest("section")?.scrollIntoView({ block: "start" });
      el.setAttribute("tabindex", "-1");
      el.focus({ preventScroll: true });
    }
  });
  if (!v || !setup)
    return (
      <div className="su">
        <p className="m-loading">{error ? `Couldn't load the receivers: ${error}` : "Loading…"}</p>
      </div>
    );
  // each receiver's colour as Radio gives it (its chip, its light), a fourth one included
  const colours = rxColours(setup.receivers.map((r) => r.id));
  const ids = setup.receivers.map((r) => r.id);
  const cur = setup.receivers.find((r) => r.id === rx) || setup.receivers[0] || null;
  const a = setup.antennas.find((x) => x.id === cur?.antenna) || null;
  // The light: what the antenna being chosen would give, else what the shown receiver has.
  const rows = preview ? preview.rows : (cur?.reach ?? (cur ? null : (a?.reach ?? null)));
  const now = preview?.now ?? null;
  // a length not said: its line asks for it once, under Your antennas, and is left out here
  const tuned = preview ? preview.tuned : lengthUnsaid(a) ? null : (cur?.texts?.tuned ?? null);
  const placeLine = preview ? null : (cur?.texts?.place ?? null);
  const heard: number[] = (v.heard || []).map((e: Any) => e.freq_hz / 1e6);
  // What the tuner can't reach inside the scale (the E4000's gap).
  const gaps: Range[] = [];
  if (cur) {
    const t = cur.tunes_mhz.slice().sort((x, y) => x[0] - y[0]);
    for (let i = 1; i < t.length; i++)
      if (t[i][0] > t[i - 1][1] && t[i - 1][1] < SCALE[1])
        gaps.push([t[i - 1][1], Math.min(t[i][0], SCALE[1])]);
  }
  const lower = (t: string) => t.replace(/^\w/, (c) => c.toLowerCase());
  const sentence = !cur
    ? preview?.rows
      ? `With ${preview.title || "this antenna"}: ${preview.tuned || ""}`
      : "No receiver yet. Point at an antenna below, and the light shows what it should hear."
    : preview?.rows
      ? `With ${preview.title || "this antenna"} on Receiver ${rxName(cur.id)}: ${preview.tuned || ""}${now ? " The thin line is what it has now." : ""}`
      : a
        ? `Receiver ${rxName(cur.id)}, ${lower(savedWords(a, setup.kinds))}. ${tuned || ""}`
        : `No antenna is set on Receiver ${rxName(cur.id)}. Choose the one it has, and the light shows what it should hear.`;
  const refresh = async () => {
    await reload();
  };
  // A receiver added, retuned, tested or removed: both views say so.
  const changed = async () => {
    await Promise.all([reload(), reloadRx()]);
  };
  const devices: Any[] = rv?.devices || [];
  const tools = !!rv?.rtl_sdr;
  const inApp = !!rv?.mac_app; // the Mac app carries its own tools: none is ever to install
  const fresh = freshDongles(rv?.dongles, devices);
  const place = rv ? addPlace(ids.length, fresh.length, tools) : null;
  const look = async () => {
    await reloadRx();
  };
  // Nothing set up yet: the page leads, step by step.
  const first = !ids.length;
  return (
    <div className="su">
      <LightSide
        title={cur ? `Receiver ${rxName(cur.id)} · what's likely` : "What's likely"}
        rx={cur?.id}
        colours={colours}
        rows={rows}
        now={now}
        bands={v.bands || []}
        heard={heard}
        gaps={gaps}
        tuned={tuned}
        place={placeLine}
        truth={[setup.texts?.strong, setup.texts?.height]}
        scale={scaleOf(cur?.tunes_mhz)}
      >
        {ids.length > 1 && cur && (
          <Segmented
            label="Show the light for"
            value={cur.id}
            onChange={(id) => setRx(id)}
            options={ids.map((id) => ({
              value: id,
              label: rxName(id),
              name: `Receiver ${rxName(id)}`,
            }))}
          />
        )}
      </LightSide>
      <main className="su-main" id="main" tabIndex={-1}>
        <a className="su-back rd-link" href="#/radio">
          ‹ Radio
        </a>
        <h2 className="m-title">My setup</h2>
        <FirstVisit screen="setup" />
        <p className="su-intro">
          {first
            ? "Nothing is set up yet. Three steps: the receiver, the antennas you have, and where you are. The second and third can be done now, before any receiver is here."
            : "What you have and what it can hear. Choosing an antenna lights each band as likely, possible or unlikely with it; pointing at one shows it before you choose."}
        </p>
        <div className="su-phone-strip">
          <Strip
            rows={rows}
            bands={setup.bands}
            now={now}
            big
            label={sentence}
            rx={cur?.id}
            colours={colours}
            scale={scaleOf(cur?.tunes_mhz)}
          />
        </div>
        <p className="su-sentence" aria-live="polite">
          {sentence}
        </p>
        {place === "top" && <AddAnchor ask={addAsk} />}
        {place === "top" && (
          <AddOffer
            dongles={fresh}
            tools={tools}
            inApp={inApp}
            taken={ids}
            look={look}
            onAdded={changed}
          />
        )}

        <h3 className="su-h">{first ? "1. Your receiver" : "What you have"}</h3>
        {place === "first" && <AddAnchor ask={addAsk} />}
        {place === "first" && (
          <FirstReceiver
            dongles={fresh}
            tools={tools}
            inApp={inApp}
            usb={usbOf(rv)}
            taken={[]}
            look={look}
            onAdded={changed}
            looking
          />
        )}
        {setup.receivers.map((r) => {
          const d = devices.find((x) => x.id === r.id);
          return (
            <section
              key={r.id}
              className={r.id === cur?.id ? "su-rx is-shown" : "su-rx"}
              aria-labelledby={`su-rx-${r.id}`}
              onPointerEnter={() => {
                if (!preview) setRx(r.id);
              }}
              onFocus={() => {
                if (!preview) setRx(r.id);
              }}
            >
              <div className="su-rx-head">
                <span
                  className={`su-chip su-chip-${r.id}`}
                  style={{ background: colours[r.id] }}
                  aria-hidden="true"
                >
                  {rxName(r.id)}
                </span>
                <h4 id={`su-rx-${r.id}`}>Receiver {rxName(r.id)}</h4>
                <span className="m-hint su-tuner">
                  {tunerWords(r)}
                  {r.tuner_reach.known && r.tuner_reach.hf && (
                    <>
                      {" "}
                      <Tag>{EXPERIMENTAL}</Tag>
                    </>
                  )}
                </span>
              </div>
              {d && isGone(d, rv?.dongles) && <GoneReceiver d={d} reload={changed} />}
              <ReceiverAntenna
                setup={setup}
                rx={r.id}
                onChange={async () => {
                  setPreview(null);
                  await refresh();
                }}
                onOpen={() => setRx(r.id)}
                onPreview={setPreview}
              />
              {d && !isGone(d, rv?.dongles) && (
                <>
                  <h5 className="su-check-h">Check it</h5>
                  <CheckSetup id={r.id} onDone={changed} />
                </>
              )}
              {d && (
                <RxDetails
                  d={d}
                  bands={v.bands || []}
                  reload={changed}
                  learnt={v.spurs?.[d.serial]}
                  job={job}
                  onJob={setJob}
                />
              )}
            </section>
          );
        })}
        {place && (
          <AddLine
            tools={tools}
            inApp={inApp}
            taken={ids}
            look={look}
            onAdded={changed}
            offered={place !== "end"}
            ask={place === "end" ? addAsk : 0}
          />
        )}

        {/* Only while a receiver still has no antenna chosen: a real need, not a tour. */}
        {setup.receivers.some((r) => !r.antenna) && <FirstVisit screen="antenna" />}
        <YourAntennas
          setup={setup}
          onChange={refresh}
          onPreview={setPreview}
          step={first ? 2 : undefined}
          openAtFirst={first}
        />

        <h3 className="su-h" id="su-region-h">
          {first ? "3. Where you are" : "Where you are"}
        </h3>
        <p className="m-hint su-region-why">{REGION_WHY}</p>
        <RegionChoice
          v={v}
          held={heldByRegion(st?.stations).length}
          reload={async () => {
            forgetBandPlan();
            await reload();
            await reloadStations();
          }}
        />

        {setup.texts?.note && <p className="m-hint su-estimate">{setup.texts.note}</p>}
      </main>
    </div>
  );
}
