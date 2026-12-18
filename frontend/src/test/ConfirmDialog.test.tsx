import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import ConfirmDialog from "../components/ConfirmDialog";

function Harness({ onConfirm = vi.fn() }: { onConfirm?: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      <button type="button">Behind</button>
      {open && (
        <ConfirmDialog
          title="Delete project"
          body={<p>Sure?</p>}
          confirmText="Acme"
          actionLabel="Delete project"
          onConfirm={onConfirm}
          onCancel={() => setOpen(false)}
        />
      )}
    </>
  );
}

describe("ConfirmDialog", () => {
  it("focuses the input on open, closes on Escape and returns focus to the trigger", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "Open" });
    await user.click(trigger);
    expect(screen.getByRole("textbox", { name: /type/i })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("returns focus to the trigger after Cancel", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "Open" });
    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("keeps Tab and Shift+Tab inside the dialog", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    const dialog = screen.getByRole("dialog");
    const input = screen.getByRole("textbox", { name: /type/i });
    await user.type(input, "Acme"); // enables the action button
    const action = screen.getByRole("button", { name: "Delete project" });
    for (let i = 0; i < 6; i++) {
      await user.tab();
      expect(dialog).toContainElement(document.activeElement as HTMLElement);
    }
    input.focus();
    await user.tab({ shift: true });
    expect(action).toHaveFocus(); // wraps from first to last
    await user.tab();
    expect(input).toHaveFocus(); // wraps from last to first
    expect(screen.getByRole("button", { name: "Behind" })).not.toHaveFocus();
  });

  it("keeps the action disabled until the phrase matches, then confirms", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(<Harness onConfirm={onConfirm} />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    const action = screen.getByRole("button", { name: "Delete project" });
    await user.type(screen.getByRole("textbox", { name: /type/i }), "Acm");
    expect(action).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: /type/i }), "e");
    await user.click(action);
    expect(onConfirm).toHaveBeenCalledOnce();
  });
});
