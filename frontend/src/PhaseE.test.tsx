import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import People from "./People";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("the directory filters by department", async () => {
  const person = (id: string, full_name: string, department: string) => ({ id, full_name, department, email: `${id}@x`, designation: null, manager: null });
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => [person("a", "Neha Verma", "engineering"), person("b", "Priya Nair", "hr")] })));
  render(<People />);
  await screen.findByText("Neha Verma");
  fireEvent.change(screen.getByLabelText("Department"), { target: { value: "hr" } });
  expect(screen.queryByText("Neha Verma")).toBeNull();
  expect(screen.getByText("Priya Nair")).toBeTruthy();
});
