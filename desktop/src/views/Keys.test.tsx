// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { KeysStatus } from "../types";
import { confirmAsk } from "../ui/ask";
import Keys from "./Keys";
import { BRAND } from "../branding";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));

const initialStatus: KeysStatus = {
  keys: [
    { name: "anthropic", label: "Claude", stored: true },
    { name: "groq", label: "Groq", stored: false },
    { name: "google", label: "Google", stored: false },
  ],
  claude_endpoint: "",
};

async function renderKeys() {
  const client = {
    keys: vi.fn<JarvisClient["keys"]>().mockResolvedValue(initialStatus),
    changeKeys: vi.fn<JarvisClient["changeKeys"]>(),
  };
  const { container } = render(<Keys client={client as unknown as JarvisClient} />);
  const claude = within(await screen.findByRole("group", { name: "Claude" }));
  const groq = within(screen.getByRole("group", { name: "Groq" }));
  const google = within(screen.getByRole("group", { name: "Google" }));
  return { client, container, claude, groq, google };
}

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("Keys", () => {
  it("shows stored and unset keys with the appropriate actions", async () => {
    const { claude, groq, google } = await renderKeys();
    expect(claude.getByText("Stored")).toBeTruthy();
    expect(claude.getByRole("button", { name: "Replace" })).toBeTruthy();
    expect(claude.getByRole("button", { name: "Remove" })).toBeTruthy();
    expect(groq.getByText("Not set")).toBeTruthy();
    expect(groq.getByRole("button", { name: "Save" })).toBeTruthy();
    expect(groq.queryByRole("button", { name: "Remove" })).toBeNull();
    expect(google.getByText("Not set")).toBeTruthy();
    expect(screen.getByText("Anthropic (direct)")).toBeTruthy();
  });

  it("saves the key, clears the input and leaves the value out of the rendered output", async () => {
    const { client, container, groq } = await renderKeys();
    client.changeKeys.mockResolvedValue({
      ...initialStatus,
      keys: initialStatus.keys.map((key) => key.name === "groq" ? { ...key, stored: true } : key),
    });
    const input = groq.getByLabelText<HTMLInputElement>("Groq API key");
    const value = "fake-groq-key-for-test";
    expect(input.type).toBe("password");
    fireEvent.change(input, { target: { value } });
    fireEvent.click(groq.getByRole("button", { name: "Save" }));

    expect(client.changeKeys).toHaveBeenCalledExactlyOnceWith({ action: "set", name: "groq", value });
    expect(input.value).toBe("");
    expect(await groq.findByText("Stored")).toBeTruthy();
    expect(groq.getByLabelText<HTMLInputElement>("Groq API key").value).toBe("");
    expect(container.innerHTML).not.toContain(value);
  });

  it("asks before removing a key and honors cancellation", async () => {
    const { client, claude } = await renderKeys();
    vi.mocked(confirmAsk).mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    client.changeKeys.mockResolvedValue({
      ...initialStatus,
      keys: initialStatus.keys.map((key) => key.name === "anthropic" ? { ...key, stored: false } : key),
    });
    const remove = claude.getByRole("button", { name: "Remove" });

    await act(async () => { fireEvent.click(remove); });
    expect(confirmAsk).toHaveBeenCalledExactlyOnceWith("Remove the stored Claude key?", {
      title: "Remove API key",
      action: "Remove",
    });
    expect(client.changeKeys).not.toHaveBeenCalled();

    await act(async () => { fireEvent.click(remove); });
    expect(confirmAsk).toHaveBeenCalledTimes(2);
    expect(client.changeKeys).toHaveBeenCalledExactlyOnceWith({ action: "remove", name: "anthropic" });
    expect(claude.getByText("Not set")).toBeTruthy();
  });

  it("shows a save error in the affected key row", async () => {
    const { client, groq } = await renderKeys();
    client.changeKeys.mockRejectedValue(new Error(`${BRAND.assistant} is paused.`));
    fireEvent.change(groq.getByLabelText("Groq API key"), { target: { value: "fake-key" } });
    fireEvent.click(groq.getByRole("button", { name: "Save" }));
    expect((await groq.findByText(`${BRAND.assistant} is paused.`)).className).toBe("error");
  });

  it("lists every provider the server sends, with its note, so new ones need no app change", async () => {
    const client = {
      keys: vi.fn<JarvisClient["keys"]>().mockResolvedValue({
        keys: [
          ...initialStatus.keys,
          { name: "openrouter", label: "OpenRouter", stored: false, note: "Models ending in :free cost nothing." },
          { name: "mistral", label: "Mistral", stored: true, note: "" },
          { name: "custom", label: "Custom OpenAI-compatible endpoint", stored: false },
        ],
        claude_endpoint: "",
        custom_endpoint: { base_url: "", model: "", tools: false },
      }),
      changeKeys: vi.fn<JarvisClient["changeKeys"]>(),
    };
    render(<Keys client={client as unknown as JarvisClient} />);
    const openrouter = within(await screen.findByRole("group", { name: "OpenRouter" }));
    expect(openrouter.getByText("Models ending in :free cost nothing.")).toBeTruthy();
    expect(openrouter.getByText("Not set")).toBeTruthy();
    expect(openrouter.getByRole("button", { name: "Save" })).toBeTruthy();
    const mistral = within(screen.getByRole("group", { name: "Mistral" }));
    expect(mistral.getByText("Stored")).toBeTruthy();
    expect(mistral.getByRole("button", { name: "Remove" })).toBeTruthy();
    expect(screen.getByRole("group", { name: "Custom OpenAI-compatible endpoint" })).toBeTruthy();
    expect(screen.getByText(/does not turn a cloud brain on/)).toBeTruthy();
  });

  it("confirms the custom endpoint before sending it, and shows a refusal", async () => {
    const client = {
      keys: vi.fn<JarvisClient["keys"]>().mockResolvedValue({
        ...initialStatus, custom_endpoint: { base_url: "", model: "", tools: false },
      }),
      changeKeys: vi.fn<JarvisClient["changeKeys"]>().mockRejectedValue(new Error("That host name isn't a public internet address")),
    };
    vi.mocked(confirmAsk).mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    render(<Keys client={client as unknown as JarvisClient} />);
    const custom = within(await screen.findByRole("group", { name: "Custom endpoint" }));
    fireEvent.change(custom.getByLabelText("Custom endpoint URL"), { target: { value: "https://llm.example.org/v1" } });
    fireEvent.change(custom.getByLabelText("Custom endpoint model"), { target: { value: "my-model" } });
    await act(async () => { fireEvent.click(custom.getByRole("button", { name: "Save" })); });
    expect(client.changeKeys).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(custom.getByRole("button", { name: "Save" })); });
    expect(client.changeKeys).toHaveBeenCalledExactlyOnceWith({
      action: "custom_endpoint", url: "https://llm.example.org/v1", model: "my-model", tools: false, confirmed: true,
    });
    expect((await custom.findByText("That host name isn't a public internet address")).className).toBe("error");
  });
});
