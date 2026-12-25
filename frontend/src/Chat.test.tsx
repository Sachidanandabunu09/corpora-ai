import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Chat from "./Chat";

const base = { conversation_id: "c1", citations: [], summary: null, context: {} };
function reply(...bodies: object[]) {
  const fetch = vi.fn();
  bodies.forEach((b) => fetch.mockResolvedValueOnce({ ok: true, json: async () => ({ ...base, ...b }) }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
function send(text: string) {
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: text } });
  fireEvent.click(screen.getByText("Send"));
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows markup in a reply as plain text", async () => {
  reply({ status: "answered", reply: "<img src=x onerror=alert(1)>" });
  const { container } = render(<Chat />);
  send("hi");
  await screen.findByText("<img src=x onerror=alert(1)>");
  expect(container.querySelector("img")).toBeNull();
});

test("confirm button calls the waiting action", async () => {
  const fetch = reply(
    { status: "needs_confirmation", reply: "Please check", summary: "2 days annual leave", context: { action_id: "a1" } },
    { status: "done", reply: "Submitted", context: undefined },
  );
  render(<Chat />);
  send("leave");
  fireEvent.click(await screen.findByText("Confirm", { selector: ".slip button" }));
  await screen.findByText("Submitted");
  expect(fetch.mock.calls[1][0]).toBe("/api/v1/actions/a1/confirm");
});

test("opens a cited source", async () => {
  reply({ status: "answered", reply: "See policy", citations: [{ number: 1, title: "Leave policy", source_path: "p.md", excerpt: "Excerpt text" }] });
  render(<Chat />);
  send("policy");
  fireEvent.click(await screen.findByText("[1] Leave policy"));
  expect(screen.getByText("Excerpt text")).toBeTruthy();
});
