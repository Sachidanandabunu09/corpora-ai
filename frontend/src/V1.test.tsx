import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Access from "./Access";
import Admin from "./Admin";
import Knowledge from "./Knowledge";
import Leave from "./Leave";

const me = { id: "viewer", full_name: "Neha Verma", department: "engineering", roles: ["employee"] };
const admin = { id: "m", full_name: "Meera Iyer", department: "administration", roles: ["employee", "system_admin"] };

function response(body: unknown, ok = true, status = 200) {
  return { ok, status, json: async () => body };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("an employee can apply for leave directly with balances and an idempotency key", async () => {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/leave/balances")) {
      return response([{ leave_type: "annual", year: 2027, total_days: 20, used_days: 2, pending_days: 0, available_days: 18 }]);
    }
    if (url.includes("/leave/requests") && init?.method === "POST") {
      return response({ id: "l1", duplicate: false, warnings: [] }, true, 201);
    }
    return response([]);
  });
  vi.stubGlobal("fetch", fetch);
  render(<Leave me={me} approver={false} />);
  await screen.findByText(/18/);
  fireEvent.change(screen.getByLabelText("Leave type"), { target: { value: "sick" } });
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-02-01" } });
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2027-02-02" } });
  fireEvent.change(screen.getByLabelText("Reason (optional)"), { target: { value: "Flu" } });
  fireEvent.click(screen.getByText("Submit request"));
  await waitFor(() => {
    const call = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(call).toBeTruthy();
    const headers = call![1]?.headers as Record<string, string>;
    expect(headers["Idempotency-Key"]).toBeTruthy();
    expect(JSON.parse(String(call![1]?.body))).toEqual({
      leave_type: "sick",
      start_date: "2027-02-01",
      end_date: "2027-02-02",
      reason: "Flu",
    });
  });
  expect(await screen.findByText("Leave request submitted.")).toBeTruthy();
});

test("access request controls appear only for approving and fulfilling roles", async () => {
  const rows = [
    { id: "a1", user_id: "n", requester: "Neha Verma", resource: "Analytics", justification: "Reports", status: "pending_manager", approver: null, fulfiller: null, created_at: "2027-01-01", updated_at: "2027-01-01" },
    { id: "a2", user_id: "n", requester: "Neha Verma", resource: "VPN", justification: "Remote work", status: "pending_it", approver: "Vikram Shah", fulfiller: null, created_at: "2027-01-01", updated_at: "2027-01-01" },
  ];
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") return response({});
    expect(String(input)).toContain("/access-requests?limit=200");
    return response(rows);
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("confirm", () => true);
  const { unmount } = render(<Access me={me} canApprove canFulfil />);
  fireEvent.click(await screen.findByText("Approve"));
  fireEvent.click(screen.getByText("Grant access"));
  await waitFor(() => {
    const paths = fetch.mock.calls.filter(([, init]) => init?.method === "POST").map(([url]) => String(url));
    expect(paths).toContain("/api/v1/access-requests/a1/decision");
    expect(paths).toContain("/api/v1/access-requests/a2/fulfil");
  });
  unmount();
  render(<Access me={me} />);
  await screen.findByText(/Analytics/);
  expect(screen.queryByText("Approve")).toBeNull();
  expect(screen.queryByText("Grant access")).toBeNull();
});

test("document managers can upload documents from knowledge", async () => {
  const fetch = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") return response({ title: "VPN upload", result: "added" }, true, 201);
    return response([]);
  });
  vi.stubGlobal("fetch", fetch);
  const { unmount } = render(<Knowledge ask={vi.fn()} />);
  expect(screen.queryByText("Upload or update a document")).toBeNull();
  unmount();
  render(<Knowledge ask={vi.fn()} perms={{ "it_doc:manage": "all" }} />);
  fireEvent.change(screen.getByLabelText("File name"), { target: { value: "vpn-upload.md" } });
  fireEvent.change(screen.getByLabelText(/Markdown with front matter/), {
    target: { value: "---\ntitle: VPN upload\ndepartment: it\nvisibility: general\n---\n\nRestart the VPN." },
  });
  fireEvent.click(screen.getByText("Upload document"));
  await waitFor(() => {
    const call = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(call).toBeTruthy();
    expect(JSON.parse(String(call![1]?.body)).filename).toBe("vpn-upload.md");
  });
  expect(await screen.findByText("VPN upload: added.")).toBeTruthy();
});

test("admin can add a department and see service readiness", async () => {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/admin/departments") && init?.method === "POST") {
      return response({ id: "d2", name: "finance", user_count: 0, document_count: 0 }, true, 201);
    }
    if (url.includes("/admin/departments")) {
      return response([{ id: "d1", name: "engineering", user_count: 2, document_count: 1 }]);
    }
    if (url.includes("/api/v1/health")) return response({ status: "ok", environment: "production" });
    if (url.includes("/api/v1/ready")) return response({ status: "ready" });
    return response([]);
  });
  vi.stubGlobal("fetch", fetch);
  render(<Admin me={admin} />);
  fireEvent.click(screen.getByRole("button", { name: "Departments" }));
  await screen.findByText("engineering");
  fireEvent.change(screen.getByLabelText("New department name"), { target: { value: "finance" } });
  fireEvent.click(screen.getByText("Add department"));
  await waitFor(() => {
    const call = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(call).toBeTruthy();
    expect(JSON.parse(String(call![1]?.body))).toEqual({ name: "finance" });
  });
  fireEvent.click(screen.getByRole("button", { name: "Health" }));
  expect(await screen.findByText("Service health")).toBeTruthy();
  expect(screen.getByText("Readiness")).toBeTruthy();
  expect(screen.getAllByText("ok")).toHaveLength(2);
  expect(document.body.textContent).toContain('"status": "ready"');
});
