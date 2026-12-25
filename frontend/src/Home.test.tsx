import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Dashboard from "./Dashboard";
import { Banner } from "./Home";

test("banner shows the signed-in person", () => {
  render(<Banner me={{ id: "1", full_name: "Neha Verma", department: "engineering", roles: ["employee"] }} />);
  expect(screen.getByText("Neha Verma")).toBeTruthy();
  expect(screen.getByText("NV")).toBeTruthy();
});

const me = { id: "1", full_name: "Neha Verma", department: "engineering", roles: ["employee"] };
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("overview shows only your own items and starts a quick action", async () => {
  const rows: Record<string, object[]> = {
    tickets: [{ id: "a", user_id: "1", title: "VPN drops", status: "open" }, { id: "b", user_id: "2", title: "Not mine", status: "open" }],
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ({ ok: true, json: async () => rows[url.includes("tickets") ? "tickets" : ""] ?? [] })));
  const ask = vi.fn();
  render(<Dashboard me={me} ask={ask} viewRequests={() => {}} />);
  expect(await screen.findByText("Open IT tickets (1)")).toBeTruthy();
  expect(screen.queryByText("Not mine")).toBeNull();
  fireEvent.click(screen.getByText("Apply for leave"));
  expect(ask).toHaveBeenCalledWith("I want to apply for leave from ");
});
