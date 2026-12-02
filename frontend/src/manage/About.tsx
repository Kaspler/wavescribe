// Settings → About: the terms of use, which version was accepted and when, and where to read
// them again; the first run, to go through again; the licences of the page's own parts.
import { useEffect } from "react";
import { LinkButton, Section } from "../components/ui";
import { useTopics } from "../lib/store";
import { TS, loadTerms } from "../terms/state";
import { acceptedLine } from "../terms/words";

export function About() {
  useTopics("terms");
  useEffect(() => {
    loadTerms();
  }, []);
  const v = TS.view;
  const said =
    !v || !v.available
      ? "Not in this install."
      : (acceptedLine(v) ??
        (v.changed ? "A new version waits for you to accept it." : "Not accepted yet."));
  return (
    <>
      <Section
        id="about-terms"
        title="Terms of use"
        description={said}
        actions={
          v?.available ? (
            <LinkButton href="#/terms">{v.accepted ? "Read them" : "Read and accept"}</LinkButton>
          ) : undefined
        }
      />
      <Section
        id="about-start"
        title="First run"
        description="The few steps Wavescribe offers at its first start: what it's for, where you are, what to download and the receivers. Your choices stay as they are."
        actions={<LinkButton href="#/start">Go through it again</LinkButton>}
      />
      <Section
        id="about-licences"
        title="Licences"
        description="The page's own parts, each under its licence."
        actions={
          <LinkButton href="/licenses.txt" target="_blank">
            Open the list
          </LinkButton>
        }
      />
    </>
  );
}
