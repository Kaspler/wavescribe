// Read's first screen, while the Wavescribe machine has no station at all: one question and two
// doors, Internet and Radio, each opening its place (firstChoices.ts). The radio door says whether
// a receiver is set up, else how many are plugged in and not in use, as Radio says it: looked for
// once, only while none is set up (firstChoices.ts pluggedIn); listing them opens none.
import { useEffect, useState } from "react";
import { Icon } from "../components/Icon";
import { Lamp } from "../components/ui";
import { get } from "../manage/api";
import { CHOICES, type Choice, pluggedIn } from "./firstChoices";
import { T } from "./strings";

const WORDS: Record<Choice["id"], [title: string, what: string, go: string]> = {
  internet: [T.firstInternet, T.firstInternetWhat, T.firstInternetGo],
  radio: [T.firstRadio, T.firstRadioWhat, T.firstRadioGo],
};

export function FirstScreen() {
  // The receivers set up, by id, from the stations view (it lists them without opening any).
  const [rx, setRx] = useState<string[] | null>(null);
  // USB receivers plugged in, read only while none is set up
  const [plugged, setPlugged] = useState(0);
  useEffect(() => {
    get("/stations")
      .then((v) => setRx(((v.devices || []) as string[]).map((d) => d.toUpperCase())))
      .catch(() => {});
  }, []);
  // once per opening, never on a timer; the screen doesn't wait for it: the line changes when it answers
  useEffect(() => {
    if (!rx) return;
    let live = true;
    pluggedIn(rx, get).then((n) => live && setPlugged(n));
    return () => {
      live = false;
    };
  }, [rx]);
  // none set up: with one plugged in, Radio (where one press puts it to work); else setting one up
  const setUp = !!rx && !rx.length && !plugged;
  return (
    <section className="first" aria-labelledby="first-h">
      <h2 id="first-h">{T.firstHear}</h2>
      <p className="first-what">{T.firstHearWhat}</p>
      <ul className="first-doors">
        {CHOICES.map((c) => {
          const [title, what, go] = WORDS[c.id];
          return (
            <li key={c.id}>
              {/* No receiver yet: the Radio door leads straight into setting one up. */}
              <a className="first-door" href={c.id === "radio" && setUp ? "#/radio/setup" : c.href}>
                <Icon name={c.icon} className="first-icon" />
                <strong>{title}</strong>
                <span className="first-door-what">{what}</span>
                {c.id === "radio" && rx && (
                  <span className="first-door-state">
                    <Lamp state={rx.length ? "on" : "off"} />
                    {rx.length
                      ? T.firstRadioSet(rx)
                      : plugged
                        ? T.firstRadioPlugged(plugged)
                        : T.firstRadioNone}
                  </span>
                )}
                <span className="first-door-go">
                  {c.id === "radio" && setUp ? T.firstRadioSetUp : go}
                  <Icon name="right" />
                </span>
              </a>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
