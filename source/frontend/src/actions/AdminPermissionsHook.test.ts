/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: Apache-2.0
 */

import { renderHook, waitFor } from "@testing-library/react";
import { server } from "../setupTests";
import { useAdminPermissions } from "./AdminPermissionsHook";

const ADMIN_PATHS = ["/admin/role", "/admin/policy", "/admin/users", "/login/groups"];

function recordRequestedPaths() {
  const paths: string[] = [];
  server.events.on("request:start", (request) => {
    paths.push(request.url.pathname);
  });
  return paths;
}

afterEach(() => {
  server.events.removeAllListeners();
});

test("loads roles, policies, users and groups on mount by default", async () => {
  const paths = recordRequestedPaths();
  const { result } = renderHook(() => useAdminPermissions());

  await waitFor(() => expect(result.current[0].isLoading).toBe(false));
  for (const path of ADMIN_PATHS) {
    expect(paths).toContain(path);
  }
});

test("makes no admin API calls on mount when disabled", async () => {
  const paths = recordRequestedPaths();
  const { result } = renderHook(() => useAdminPermissions(false));

  // give any effect a chance to fire
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(result.current[0].isLoading).toBe(false);
  expect(paths.filter((path) => ADMIN_PATHS.includes(path))).toEqual([]);
});
