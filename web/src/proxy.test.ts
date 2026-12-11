import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { unstable_doesMiddlewareMatch } from "next/experimental/testing/server";
import { config, proxy } from "./proxy";

/** Świeży moduł proxy: `NEXT_PUBLIC_API_ORIGIN` jest czytane przy imporcie `@/lib/env`. */
async function freshProxy() {
  vi.resetModules();
  return (await import("./proxy")).proxy;
}

describe("proxy: sprawdzenie sesji w API", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => {
    // stały adres API: wynik nie zależy od zmiennych powłoki, w której biegną testy
    vi.stubEnv("API_INTERNAL_ORIGIN", "http://api.example.test");
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("woła GET /api/v1/me z ciasteczkiem oraz x-forwarded-for i x-forwarded-proto klienta", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("https://app.example.test/upload", {
      headers: {
        cookie: "daas_session=abc",
        "x-forwarded-for": "198.51.100.4, 172.18.0.3",
        "x-forwarded-proto": "https",
      },
    });
    await proxy(request);
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toMatch(/\/api\/v1\/me$/);
    const headers = init?.headers as Record<string, string>;
    expect(headers["x-forwarded-for"]).toBe("198.51.100.4");
    expect(headers["x-forwarded-proto"]).toBe("https");
    expect(headers.cookie).toBe("daas_session=abc");
  });

  it("przekierowuje na /login przy 401 (zachowanie bez zmian)", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    const response = await proxy(new NextRequest("https://app.example.test/upload"));
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe("https://app.example.test/login");
  });

  it("ze strony zgody OAuth przekierowuje na /login z parametrem next (ścieżka i zapytanie)", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    const response = await proxy(
      new NextRequest("https://app.example.test/oauth/consent?request=01ARZ3NDEKTSV4RRFFQ69G5FAV"),
    );
    expect(response.status).toBe(307);
    const location = new URL(response.headers.get("location") ?? "");
    expect(location.origin + location.pathname).toBe("https://app.example.test/login");
    expect(location.searchParams.get("next")).toBe(
      "/oauth/consent?request=01ARZ3NDEKTSV4RRFFQ69G5FAV",
    );
  });

  it("pyta API pod API_INTERNAL_ORIGIN (bez końcowego ukośnika)", async () => {
    vi.stubEnv("API_INTERNAL_ORIGIN", "http://api:8000/");
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await proxy(new NextRequest("https://app.example.test/upload"));
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe("http://api:8000/api/v1/me");
  });

  it("bez API_INTERNAL_ORIGIN pyta API pod absolutnym NEXT_PUBLIC_API_ORIGIN", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "http://127.0.0.1:8000");
    vi.stubEnv("API_INTERNAL_ORIGIN", "");
    const isolated = await freshProxy();
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await isolated(new NextRequest("https://app.example.test/upload"));
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe("http://127.0.0.1:8000/api/v1/me");
  });

  it.each([
    ["pusty adres API", ""],
    ["adres bez schematu http(s)", "api:8000"],
    ["adres względny", "/api"],
  ])("%s: nie sprawdza sesji i raz zapisuje błąd konfiguracji", async (_case, internalOrigin) => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "");
    vi.stubEnv("API_INTERNAL_ORIGIN", internalOrigin);
    const isolated = await freshProxy();
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal("fetch", fetchMock);
    const first = await isolated(new NextRequest("http://app.example.test/upload"));
    await isolated(new NextRequest("http://app.example.test/settings"));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(first.status).toBe(200);
    expect(error).toHaveBeenCalledTimes(1);
    expect(String(error.mock.calls[0]?.[0])).toContain("API_INTERNAL_ORIGIN");
  });

  it("przerywa sprawdzenie sesji razem z żądaniem przeglądarki", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const browser = new AbortController();
    await proxy(new NextRequest("https://app.example.test/upload", { signal: browser.signal }));
    const signal = fetchMock.mock.calls[0]?.[1]?.signal;
    expect(signal?.aborted).toBe(false);
    browser.abort();
    expect(signal?.aborted).toBe(true);
  });
});

describe("proxy: zakres ścieżek (matcher)", () => {
  type MatcherConfig = Parameters<typeof unstable_doesMiddlewareMatch>[0]["config"];

  it.each([
    ["/upload", true],
    ["/settings", true],
    ["/api-keys", true],
    ["/api/v1/me", false],
    ["/api/v1/orgs/01ARZ3NDEKTSV4RRFFQ69G5FAV/runs", false],
    ["/_next/static/chunks/main.js", false],
  ])("%s -> %s", (url, expected) => {
    expect(unstable_doesMiddlewareMatch({ config: config as MatcherConfig, url })).toBe(expected);
  });
});
