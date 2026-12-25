import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Knowledge from "./Knowledge";
import Thread from "./Thread";
import Tickets from "./Tickets";

const me = { id: "r", full_name: "Rahul Sen", department: "it", roles: ["it_support"] };
const stub = (answer: (url: string) => unknown) => {
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<object>>();
  fetch.mockImplementation(async (url) => ({ ok: true, json: async () => answer(url) }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
};
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("IT staff can assign a ticket to themselves", async () => {
  const fetch = stub((url) => url.endsWith("/events") ? [] : [{ id: "t1", title: "VPN drops", description: "Every hour", priority: "high", status: "open", requester: "Neha Verma", assignee: null, assignee_id: null, created_at: "2026-12-25", updated_at: "2026-12-25" }]);
  render(<Tickets me={me} agent />);
  fireEvent.click(await screen.findByText("VPN drops"));
  fireEvent.click(screen.getByText("Assign to me"));
  await vi.waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "PATCH" && init.body === '{"assignee_id":"r"}')).toBe(true));
});

test("a document preview is shown as plain text", async () => {
  const doc = { id: "d1", title: "VPN guide", source_path: "vpn.md", department: "it", visibility: "general", version: 1, is_current: true };
  stub((url) => (url.endsWith("/d1") ? { ...doc, content: "<b>restart</b>" } : [doc]));
  const { container } = render(<Knowledge ask={() => {}} />);
  fireEvent.click(await screen.findByText("VPN guide"));
  expect(await screen.findByText("<b>restart</b>")).toBeTruthy();
  expect(container.querySelector("b")).toBeNull();
});

test("a comment is sent with a request key", async () => {
  const fetch = stub((url) => (url.endsWith("/events") ? [] : {}));
  render(<Thread id="t1" closed={false} agent={false} changed={async () => {}} />);
  fireEvent.change(screen.getByLabelText("Add a comment"), { target: { value: "Still failing" } });
  fireEvent.click(screen.getByText("Post"));
  await vi.waitFor(() => expect(fetch.mock.calls.some(([url, init]) => url.endsWith("/comments") && JSON.stringify(init?.headers).includes("Idempotency-Key"))).toBe(true));
});
