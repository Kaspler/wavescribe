// What "stop every sound" says once done (lib/stopSound.ts): what stopped, by the name the Now
// playing bar gave it, or that nothing was playing. Pure, so the tests read it as it is.

export function stoppedWords(playing: boolean, label: string): string {
  if (!playing) return "Nothing is playing in this window.";
  return label.trim()
    ? `Stopped ${label.trim()}. Writing goes on.`
    : "Stopped the sound. Writing goes on.";
}
