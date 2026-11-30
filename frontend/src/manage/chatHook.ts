// A webhook address that belongs to a chat service, so its form can choose the Chat format by
// itself (outputs.py, format = "chat"). Only the services whose webhook addresses can't be
// mistaken: Mattermost and Rocket.Chat run on your own server, under addresses of your own.

const SERVICES: [RegExp, string][] = [
  [/^https:\/\/hooks\.slack\.com\/services\//i, "Slack"],
  [/^https:\/\/(?:ptb\.|canary\.)?discord(?:app)?\.com\/api\/(?:v\d+\/)?webhooks\//i, "Discord"],
  [/^https:\/\/chat\.googleapis\.com\/v1\/spaces\/[^/]+\/messages/i, "Google Chat"],
];

/** "Slack", "Discord" or "Google Chat" for that service's incoming webhook address, else null. */
export function chatService(url: unknown): string | null {
  if (typeof url !== "string") return null;
  const u = url.trim();
  return SERVICES.find(([re]) => re.test(u))?.[1] ?? null;
}
