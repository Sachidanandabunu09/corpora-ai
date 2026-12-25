import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Access from "./Access";
import Leave from "./Leave";

const me = { id: "v", full_name: "Vikram Shah", department: "engineering", roles: ["manager"] };
function stub(rows: object[]) {
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<object>>();
  fetch.mockImplementation(async () => ({ ok: true, json: async () => rows }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("a manager can approve pending leave after confirming", async () => {
  const fetch = stub([{ id: "l1", user_id: "n", requester: "Neha Verma", leave_type: "sick", start_date: "2027-01-05", end_date: "2027-01-05", days: 1, reason: null, status: "pending", decider: null, decided_at: null }]);
  vi.stubGlobal("confirm", () => true);
  render(<Leave me={me} approver />);
  fireEvent.click(await screen.findByText(/Neha Verma · sick/));
  fireEvent.click(screen.getByText("Approve"));
  await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => url.endsWith("/l1/decision"))).toBe(true));
});

test("an access request is sent with a request key", async () => {
  const fetch = stub([]);
  render(<Access me={me} />);
  fireEvent.change(screen.getByLabelText("System or resource"), { target: { value: "GitHub" } });
  fireEvent.change(screen.getByLabelText("Why do you need it?"), { target: { value: "Code review" } });
  fireEvent.click(screen.getByText("Request access"));
  await vi.waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "POST" && JSON.stringify(init.headers).includes("Idempotency-Key"))).toBe(true));
});
