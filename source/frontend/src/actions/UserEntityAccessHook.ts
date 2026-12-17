/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: Apache-2.0
 */

import { useCallback, useRef, useState } from "react";
import LoginApiClient from "../api_clients/loginApiClient";
import { UserAccess } from "../models/UserAccess";

const apiLogin = new LoginApiClient();

export type UserEntityAccessState = {
  isLoading: boolean;
  data: UserAccess;
  error: unknown;
};

/**
 * Loads the signed-in user's own entity access from the Login API.
 *
 * This works for every user with a CMF role, not only admins, because it does
 * not read the roles and policies through the admin-only Admin API. The admin
 * Permissions page keeps using useAdminPermissions for that.
 *
 * Nothing is loaded until update() is called. If update() is called again
 * before an earlier request returns, only the latest response is applied.
 * A failed reload keeps the access already loaded and reports the error, so a
 * transient failure doesn't strip the signed-in user's access in the UI.
 * Call reset() when the signed-in user changes, so one user's access is never
 * kept for the next.
 */
export const useUserEntityAccess: () => [
  UserEntityAccessState,
  { update: () => Promise<UserAccess>; reset: () => void },
] = () => {
  const [state, setState] = useState<UserEntityAccessState>({
    isLoading: false,
    data: {},
    error: null,
  });

  const latestRequest = useRef(0);
  const loadedAccess = useRef<UserAccess>({});

  const update = useCallback(async () => {
    const request = ++latestRequest.current;
    setState((previous) => ({ ...previous, isLoading: true, error: null }));
    try {
      const data: UserAccess = (await apiLogin.getMyPermissions()) ?? {};
      if (request === latestRequest.current) {
        loadedAccess.current = data;
        setState({ isLoading: false, data, error: null });
      }
      return data;
    } catch (e) {
      if (e instanceof Error && e.message !== "Request aborted") {
        console.error("User Entity Access Hook", e);
      }
      if (request === latestRequest.current) {
        setState({ isLoading: false, data: loadedAccess.current, error: e });
      }
      return loadedAccess.current;
    }
  }, []);

  const reset = useCallback(() => {
    // Drop any in-flight response and the access kept for failed reloads.
    latestRequest.current++;
    loadedAccess.current = {};
    setState({ isLoading: false, data: {}, error: null });
  }, []);

  return [state, { update, reset }];
};
