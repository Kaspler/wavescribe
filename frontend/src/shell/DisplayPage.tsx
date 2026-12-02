// Settings → Display: how the page looks on this device, its theme, look and waterfall colours,
// taken out of Aa (which keeps the reading choices). Kept in this browser, as before; every device
// has this page, the Wavescribe machine and those reading along.
import { Section } from "../components/ui";
import { LookChoices } from "../reading/Settings";
import "./shell.css";

export function DisplayPage() {
  return (
    <Section
      id="display-h"
      title="How the page looks here"
      description="How the page looks on this device: light or dark, its look, and the colours of the waterfall. Kept in this browser; other devices choose their own."
    >
      <div className="settings-body display-body">
        <LookChoices />
      </div>
    </Section>
  );
}
