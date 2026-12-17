/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: Apache-2.0
 */

import { act, renderHook } from "@testing-library/react";
import { rest } from "msw";
import { server } from "../setupTests";
import { useUserEntityAccess } from "./UserEntityAccessHook";

const ACCESS = {
  application: {
    create: false,
    read: true,
    update: true,
    delete: false,
    attributes: [{ attr_name: "app_name", attr_type: "application" }],
  },
};

describe("useUserEntityAccess", () => {
  test("loads nothing until update is called", () => {
    const { result } = renderHook(() => useUserEntityAccess());
    expect(result.current[0]).toEqual({ isLoading: false, data: {}, error: null });
  });

  test("update loads the user's own access from /login/permissions", async () => {
    // GIVEN
    let calls = 0;
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        calls++;
        return response(context.status(200), context.json(ACCESS));
      })
    );
    const { result } = renderHook(() => useUserEntityAccess());

    // WHEN
    let returned;
    await act(async () => {
      returned = await result.current[1].update();
    });

    // THEN
    expect(calls).toBe(1);
    expect(returned).toEqual(ACCESS);
    expect(result.current[0]).toEqual({ isLoading: false, data: ACCESS, error: null });
  });

  test("a failed request leaves the user with no access and reports the error", async () => {
    // GIVEN
    jest.spyOn(console, "error").mockImplementation(jest.fn());
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        return response(context.status(403));
      })
    );
    const { result } = renderHook(() => useUserEntityAccess());

    // WHEN
    await act(async () => {
      await result.current[1].update();
    });

    // THEN
    expect(result.current[0].isLoading).toBe(false);
    expect(result.current[0].data).toEqual({});
    expect(result.current[0].error).toBeTruthy();
  });

  test("a failed reload keeps the access already loaded", async () => {
    // GIVEN the first load succeeds
    jest.spyOn(console, "error").mockImplementation(jest.fn());
    let call = 0;
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        call++;
        return call === 1 ? response(context.status(200), context.json(ACCESS)) : response(context.status(500));
      })
    );
    const { result } = renderHook(() => useUserEntityAccess());
    await act(async () => {
      await result.current[1].update();
    });

    // WHEN a reload fails
    await act(async () => {
      await result.current[1].update();
    });

    // THEN the earlier access is kept and the error is reported
    expect(call).toBe(2);
    expect(result.current[0].data).toEqual(ACCESS);
    expect(result.current[0].error).toBeTruthy();
  });

  test("reset clears the kept access so the next user never inherits it", async () => {
    // GIVEN user A's access is loaded, and the next fetch fails
    jest.spyOn(console, "error").mockImplementation(jest.fn());
    let call = 0;
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        call++;
        return call === 1 ? response(context.status(200), context.json(ACCESS)) : response(context.status(500));
      })
    );
    const { result } = renderHook(() => useUserEntityAccess());
    await act(async () => {
      await result.current[1].update();
    });

    // WHEN the session changes and user B's first fetch fails
    act(() => {
      result.current[1].reset();
    });
    await act(async () => {
      await result.current[1].update();
    });

    // THEN user B has no access, not user A's
    expect(result.current[0].data).toEqual({});
    expect(result.current[0].error).toBeTruthy();
  });

  test("a slow earlier response does not overwrite a newer one", async () => {
    // GIVEN the first request is slow and the second is fast
    let call = 0;
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        call++;
        return call === 1
          ? response(context.delay(300), context.status(200), context.json(ACCESS))
          : response(context.status(200), context.json({}));
      })
    );
    const { result } = renderHook(() => useUserEntityAccess());

    // WHEN both are in flight and the first returns last
    await act(async () => {
      const slow = result.current[1].update();
      await result.current[1].update();
      await slow;
    });

    // THEN the newer (second) response wins
    expect(call).toBe(2);
    expect(result.current[0]).toEqual({ isLoading: false, data: {}, error: null });
  });

  test("a second update replaces the previous access", async () => {
    // GIVEN
    const { result } = renderHook(() => useUserEntityAccess());
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        return response(context.status(200), context.json(ACCESS));
      })
    );
    await act(async () => {
      await result.current[1].update();
    });

    // WHEN the user's roles changed and access is reloaded
    server.use(
      rest.get("/login/permissions", (request, response, context) => {
        return response(context.status(200), context.json({}));
      })
    );
    await act(async () => {
      await result.current[1].update();
    });

    // THEN
    expect(result.current[0].data).toEqual({});
  });
});
