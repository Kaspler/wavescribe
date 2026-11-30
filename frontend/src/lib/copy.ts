// Copying a thing's own text from its menu: to the clipboard, then the page's brief "Copied".
import { toast } from "../components/ui";

export function copyText(text: string): void {
  const failed = () => toast("Couldn't copy: select it and copy by hand", true);
  if (!navigator.clipboard) return failed();
  navigator.clipboard.writeText(text).then(() => toast("Copied"), failed);
}
