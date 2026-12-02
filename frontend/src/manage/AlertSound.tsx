// The Alert sound setting, with Play buttons to hear Wavescribe's own sounds before choosing.
// A sound plays only when a person presses Play.
import { useEffect, useRef } from "react";
import { Button, Field, Segmented, toast } from "../components/ui";
import { SOUND_CHOICES, type SoundChoice, soundHint, soundUrl, soundsOf } from "./soundChoice";

export function AlertSound({
  value,
  onChange,
}: {
  value: SoundChoice;
  onChange: (v: SoundChoice) => void;
}) {
  const playing = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => playing.current?.pause(), []);
  const play = (name: string) => {
    playing.current?.pause();
    const audio = new Audio(soundUrl(name));
    playing.current = audio;
    audio.play().catch(() => toast("The browser didn't play the sound", true));
  };
  return (
    <Field label="Alert sound" hint={soundHint(value)} wide>
      <div className="m-row">
        <Segmented label="Alert sound" value={value} onChange={onChange} options={SOUND_CHOICES} />
        {soundsOf(value).length > 0 && (
          <span className="m-row-pair" role="group" aria-label="Play the sounds">
            {soundsOf(value).map(([name, label]) => (
              <Button
                key={name}
                size="sm"
                variant="ghost"
                icon="play"
                aria-label={`Play the ${label.toLowerCase()} alert sound`}
                onClick={() => play(name)}
              >
                {label}
              </Button>
            ))}
          </span>
        )}
      </div>
    </Field>
  );
}
