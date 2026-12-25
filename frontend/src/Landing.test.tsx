import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import Landing from "./Landing";

test("introduces Nexora and leads to sign in", () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  const signIn = vi.fn();
  render(<Landing signIn={signIn} />);
  expect(screen.getByText("About Nexora")).toBeTruthy();
  fireEvent.click(screen.getByText("Sign in"));
  expect(signIn).toHaveBeenCalled();
});
