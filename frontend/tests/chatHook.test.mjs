// A chat service's webhook address chooses the Chat format by itself; any other address doesn't.
import assert from "node:assert/strict";
import { test } from "node:test";
import { chatService } from "../src/manage/chatHook.ts";

test("Slack, Discord and Google Chat webhook addresses are known", () => {
  assert.equal(chatService("https://hooks.slack.com/services/T0000000/B0000000/XXXXXXXX"), "Slack");
  assert.equal(
    chatService(" https://discord.com/api/webhooks/000000000000000000/XXXX "),
    "Discord",
  );
  assert.equal(chatService("https://discordapp.com/api/v10/webhooks/1/x"), "Discord");
  assert.equal(
    chatService("https://chat.googleapis.com/v1/spaces/AAAAxxxx/messages?key=K&token=T"),
    "Google Chat",
  );
});

test("anything else is left to the person setting it up", () => {
  for (const u of [
    "https://mattermost.example.org/hooks/xxxx",
    "http://homeassistant.local:8123/api/webhook/x",
    "http://hooks.slack.com/services/x",
    "https://example.org/?u=https://hooks.slack.com/services/x",
    "",
    null,
    3,
  ])
    assert.equal(chatService(u), null, String(u));
});
