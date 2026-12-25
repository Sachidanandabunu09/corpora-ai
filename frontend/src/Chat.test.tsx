import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Chat from "./Chat";

const base = { conversation_id: "c1", citations: [], summary: null, context: {} };
function mockApi(...bodies: object[]) {
  const queue = [...bodies];
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/conversations")) return { ok: true, json: async () => [] };
    if (url.includes("/conversations/") && url.endsWith("/messages")) return { ok: true, json: async () => [] };
    const body = queue.shift() ?? {};
    return { ok: true, json: async () => ({ ...base, ...body }) };
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
function send(text: string) {
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: text } });
  fireEvent.click(screen.getByText("Send"));
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows markup in a reply as plain text", async () => {
  mockApi({ status: "answered", reply: "<img src=x onerror=alert(1)>" });
  const { container } = render(<Chat />);
  send("hi");
  await screen.findByText("<img src=x onerror=alert(1)>");
  expect(container.querySelector("img")).toBeNull();
});

test("confirm button calls the waiting action", async () => {
  const fetch = mockApi(
    { status: "needs_confirmation", reply: "Please check", summary: "2 days annual leave", context: { action_id: "a1" } },
    { status: "done", reply: "Submitted", context: undefined },
  );
  render(<Chat />);
  send("leave");
  fireEvent.click(await screen.findByText("Confirm", { selector: ".slip button" }));
  await screen.findByText("Submitted");
  expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/actions/a1/confirm"))).toBe(true);
});

test("opens a cited source", async () => {
  mockApi({ status: "answered", reply: "See policy", citations: [{ number: 1, title: "Leave policy", source_path: "p.md", excerpt: "Excerpt text" }] });
  render(<Chat />);
  send("policy");
  fireEvent.click(await screen.findByText("[1] Leave policy"));
  expect(screen.getByText("Excerpt text")).toBeTruthy();
});

test("offers a new conversation and saved-history area", async () => {
  mockApi();
  render(<Chat />);
  expect(await screen.findByText("Your conversations")).toBeTruthy();
  expect(screen.getByText("＋ New")).toBeTruthy();
});
